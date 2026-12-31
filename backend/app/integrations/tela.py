"""Tela's asynchronous multipart API for MiniMax H3 video generation."""

from __future__ import annotations

import asyncio
import mimetypes
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from ..config import settings
from ..core.h3.frames import MAX_FRAMES, MOD, RESIDUE, validate_frame_count
from ..core.h3.prompt import validate_required_picture_bindings

TELA_MOTION_CONTEXT = "tela_motion_context"
TELA_HISTORY_FRAMES = 22
TELA_MAX_REFERENCES = 9


def tela_endpoint(*, motion: bool = False) -> str:
    value = settings.h3_tela_motion_base_url if motion else settings.h3_tela_base_url
    endpoint = value.strip().rstrip("/")
    parsed = urlsplit(endpoint)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.query or parsed.fragment:
        label = "Tela Motion Context" if motion else "Tela"
        raise ValueError(f"{label} endpoint is not configured")
    return endpoint


def tela_generation_frames(delivered_frames: int, *, motion: bool) -> int:
    frames = validate_frame_count(delivered_frames)
    if motion:
        frames += TELA_HISTORY_FRAMES
        frames += (RESIDUE - frames) % MOD
        if frames > MAX_FRAMES:
            raise ValueError("Tela Motion Context exceeds the maximum generation length. Shorten the shot.")
    return frames


def validate_tela_params(params: dict[str, Any]) -> None:
    if not str(params.get("prompt") or "").strip():
        raise ValueError("Tela requires a prompt")
    if params.get("native_latent_context") or params.get("native_source_job_id"):
        raise ValueError("Tela Motion Context requires a video file instead of a ComfyUI latent cache")
    if params.get("native_audio_key"):
        raise ValueError("Tela does not support locked source audio.")
    voices = params.get("audio_keys", [])
    if not isinstance(voices, list) or len(voices) > 3:
        raise ValueError("Tela supports up to three Voice references.")
    images = params.get("image_keys") or []
    if not isinstance(images, list) or not 1 <= len(images) <= TELA_MAX_REFERENCES:
        raise ValueError(f"Tela requires 1–{TELA_MAX_REFERENCES} ordered Picture references")
    keys = images + voices
    if any(not isinstance(key, str) or not key for key in keys):
        raise ValueError("Tela reference keys must be nonempty strings")
    if len(set(keys)) != len(keys) or "context_video" in keys:
        raise ValueError("Tela reference keys must be distinct")
    context = params.get("video_context_source") or {}
    motion = context.get("reference_kind") == TELA_MOTION_CONTEXT
    video_key = params.get("context_video_key")
    if motion:
        if video_key != "context_video" or context.get("context_frames") != TELA_HISTORY_FRAMES:
            raise ValueError("Tela Motion Context requires a 22-frame video reference")
    elif context or video_key:
        raise ValueError("Tela continuation requires native Motion Context")
    tela_generation_frames(int(params.get("frames") or 0), motion=motion)
    for field, default in (("width", 864), ("height", 480)):
        value = int(params.get(field, default))
        if value < 64 or value % 16:
            raise ValueError("Tela width and height must be multiples of 16 and at least 64")


def _voice_wav(filename: str, data: bytes) -> tuple[str, bytes, str]:
    from ..core.library.audio import convert_reference_audio

    path = Path(filename)
    suffix = path.suffix.lower()
    if not data or suffix not in {".wav", ".mp3", ".m4a", ".flac"}:
        raise ValueError(f"Invalid Tela audio reference: {filename}")
    if suffix != ".wav":
        with TemporaryDirectory() as directory:
            source = Path(directory) / ("input" + suffix)
            target = Path(directory) / "voice.wav"
            source.write_bytes(data)
            convert_reference_audio(source, target)
            data = target.read_bytes()
    return path.stem + ".wav", data, "audio/wav"


class TelaClient:
    def __init__(self, base_url: str):
        self.base_url = base_url

    async def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        async with httpx.AsyncClient(
            base_url=self.base_url,
            trust_env=False,
            timeout=httpx.Timeout(60.0, connect=10.0, write=30.0),
        ) as client:
            response = await client.request(method, path, **kwargs)
        if response.is_error:
            try:
                error = response.json().get("error", {})
                message = error.get("message") if isinstance(error, dict) else str(error)
            except (ValueError, AttributeError):
                message = response.text[:500]
            raise ValueError(f"Tela HTTP {response.status_code}: {message or response.reason_phrase}")
        return response

    async def prepare_request(self, params, inputs):
        upstream = False
        if params.get("audio_keys") or params.get("context_video_key"):
            health = (await self.request("GET", "/health")).json()
            version = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?", str(health.get("version")))
            upstream = bool(version and tuple(map(int, version.groups())) >= (0, 6, 3))
        return await asyncio.to_thread(self.video_request, params, inputs, upstream=upstream)

    @staticmethod
    def video_request(
        params: dict[str, Any], inputs: dict[str, tuple[str, bytes]], *, upstream: bool = False,
    ) -> dict[str, Any]:
        validate_tela_params(params)
        keys = list(params["image_keys"])
        validate_required_picture_bindings(
            params["prompt"],
            (int(index) for index in params.get("layout_picture_indices") or []),
            submitted_picture_indices=range(1, len(keys) + 1),
            binding_label="selected Layout",
        )
        voices = params.get("audio_keys", [])
        if voices and not upstream and (len(voices) > 1 or not settings.h3_tela_legacy_voice):
            raise ValueError("Voice references require Tela 0.6.3+ or a configured single-voice patch.")
        keys.extend(voices)
        motion = params.get("context_video_key") == "context_video"
        if motion:
            keys.append("context_video")
        if set(inputs) != set(keys):
            raise ValueError("Tela input files must match the declared Picture, Voice and video references")
        files = []
        for key in keys:
            filename, data = inputs[key]
            if key in voices:
                files.append(("ref", _voice_wav(filename, data)))
                continue
            # Some Windows MIME registries do not have a WebP entry.
            mime = "image/webp" if filename.lower().endswith(".webp") else mimetypes.guess_type(filename)[0]
            expected = "video/" if key == "context_video" else "image/"
            if not data or not (mime or "").startswith(expected):
                raise ValueError(f"Tela reference is empty or has the wrong media type: {filename}")
            field = "extend" if upstream and key == "context_video" else "ref"
            files.append((field, (filename, data, mime)))
        # Reserve one MiB for multipart headers under Tela's 64 MiB body limit.
        if sum(len(data) for _, (_, data, _) in files) > 63 * 1024 * 1024:
            raise ValueError("Tela reference files exceed the 63 MiB upload budget")
        fields = {
            "prompt": params["prompt"],
            "size": f"{params.get('width', 864)}x{params.get('height', 480)}",
            "frames": str(tela_generation_frames(int(params["frames"]), motion=motion)),
            "sampler": "lcm",
            "steps": "6",
            "cfg": "1",
        }
        if upstream and (voices or motion):
            # A top-level multipart "audio" part is a file on upstream Tela.
            fields["options"] = "audio=generate"
        elif motion or voices:
            fields["audio"] = "generate"
        if motion and not upstream:
            fields["motion_context_frames"] = str(TELA_HISTORY_FRAMES)
        if params.get("seed") is not None:
            fields["seed"] = str(params["seed"])
        return {"data": fields, "files": files}

    async def create_video(self, request: dict[str, Any]) -> str:
        try:
            response = await self.request("POST", "/v1/videos", **request)
        except httpx.TransportError as exc:
            raise ValueError("Tela submission outcome is uncertain. Check the server before resubmitting.") from exc
        try:
            task_id = response.json().get("id")
        except (ValueError, AttributeError) as exc:
            raise ValueError("Tela submission returned an invalid task. Check the server before resubmitting.") from exc
        if not isinstance(task_id, str) or not task_id:
            raise ValueError("Tela returned no task ID. Check the server before resubmitting.")
        return task_id

    async def free_if_idle(self) -> bool:
        """Only release the exact server that completed this job, never a queued one."""
        health = (await self.request("GET", "/health", timeout=5)).json()
        counts = [health.get(k) for k in ("jobs_in_progress", "jobs_queued")]
        if any(type(n) is not int or n != 0 for n in counts):
            return False
        reply = await self.request("POST", "/free", timeout=15)
        if reply.json().get("ok") is not True:
            raise ValueError("Tela did not confirm VRAM release")
        return True

    async def get_video(self, task_id: str) -> dict[str, Any]:
        return (await self.request("GET", f"/v1/videos/{quote(task_id, safe='')}")).json()

    async def download_video(self, task_id: str) -> bytes:
        response = await self.request("GET", f"/v1/videos/{quote(task_id, safe='')}/content")
        if b"ftyp" not in response.content[:64]:
            raise ValueError("Tela returned an invalid MP4")
        return response.content

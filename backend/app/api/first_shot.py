"""The two guided shots share the normal production document, assets and job runner."""

from __future__ import annotations

import asyncio
import hashlib
import io
import re
from dataclasses import asdict
from pathlib import Path

from fastapi import HTTPException
from PIL import Image
from pydantic import BaseModel, Field

from ..config import settings
from ..core.h3.frames import FPS
from ..core.jobs import build_output_slots, load_job, resume_pipeline_job, save_job
from ..core.jobs.store import job_dir
from ..core.projects import (
    JsonProductionDocument,
    JsonProductionPicture,
    JsonProductionShot,
    PromptSections,
    create_project,
    load_json_production_asset,
    load_json_production_document,
    save_json_production_asset,
    save_json_production_document,
    video_context,
)
from ..core.projects.models import ProjectMode
from ..core.schemas import JobRecord, JobStatus
from ..integrations.tela import TELA_HISTORY_FRAMES, TELA_MOTION_CONTEXT, tela_endpoint
from .json_production import ALLOWED_IMAGE_EXT, _submit_json_shot

_ROOT = Path(__file__).resolve().parents[1] / "first_run"
CAST = {"Tao": _ROOT / "tao.jpg", "Mia": _ROOT / "mia.jpg"}
_MOVES = {
    "push": "Dolly slowly forward toward the main subject.",
    "pan": "Pan slowly to the right, keeping the horizon level.",
    "orbit": "Arc gently to the right around the main subject, keeping it in focus.",
}
_SHOTS = ("opening", "continuation")
_SUBMIT = asyncio.Lock()


class _Session(BaseModel):
    project_id: str = Field(pattern=r"^prj_[0-9a-f]{12}$")
    custom: bool
    movement: str
    digests: list[str] = Field(min_length=1, max_length=2)
    revision: int
    job_ids: list[str] = Field(default_factory=list, max_length=2)

    def save(self) -> None:
        path = settings.data_dir / "first-shot.json"
        temp = path.with_suffix(".tmp")
        temp.write_text(self.model_dump_json(), encoding="utf-8")
        temp.replace(path)

    def jobs(self) -> list[JobRecord]:
        jobs = []
        for index, jid in enumerate(self.job_ids):
            job = load_job(jid) if re.fullmatch(r"job_[a-f0-9]{12}", jid) else None
            if (
                not job
                or job.id != jid
                or job.project_id != self.project_id
                or job.pipeline_id != "h3_ref2va"
                or job.params.get("h3_provider") != "tela"
                or job.params.get("json_shot_id") != _SHOTS[index]
                or job.params.get("json_storyboard_revision") != self.revision
                or (job.params.get("video_context_source") or {}).get("source_job_id")
                != (self.job_ids[0] if index else None)
            ):
                raise HTTPException(409, "Could not verify the previous shot. Check the project files.")
            _recover_saved_video(job)
            jobs.append(job)
        return jobs


def _recover_saved_video(job: JobRecord, *, interrupted=False) -> None:
    """A crash can leave a complete download on disk before job.json was updated."""
    if not interrupted and job.status not in {JobStatus.failed, JobStatus.cancelled}:
        return
    folder = job_dir(job.id, project_id=job.project_id) / "outputs"
    path = folder / "video.mp4"
    if not path.is_file() or path.is_symlink():
        return
    try:
        media = video_context.probe_video(path)
    except video_context.VideoContextError:
        return
    if (
        (media.width, media.height) != (864, 480)
        or abs(media.fps - FPS) > 0.01
        or abs(media.duration_s * FPS - job.params["frames"]) > 1
    ):
        return
    job.status, job.error = JobStatus.succeeded, None
    job.outputs = build_output_slots(job.id, {"video": path})
    save_job(job)


def _session() -> _Session | None:
    path = settings.data_dir / "first-shot.json"
    if not path.exists():
        return None
    session = _Session.model_validate_json(path.read_bytes())
    if not (settings.projects_dir / session.project_id / "project.json").exists():
        return None
    return session


def _shot(index: int, custom: bool, movement: str) -> JsonProductionShot:
    if not custom:
        line = "We've been rolling for ten seconds." if index else "Mia, are we rolling?"
        description = (
            "0-1 seconds. Continue seamlessly from the previous moving two-shot. Tao <Picture 1> "
            "on the left is looking at Mia <Picture 2> on the right. Keep the warm studio light, "
            "their clothes, the wood desk and their positions. Mia meets his gaze. "
            "1-3.7 seconds. Mia (S2) replies with a dry smile, <d>[English] " + line + "</d> "
            "Tao silently raises his eyebrows behind his sunglasses. Maintain the gentle push in."
            if index else
            "0-2 seconds. Eye-level medium two-shot in a sunlit recording studio. Tao <Picture 1> "
            "on the left wears a dark denim shirt over a white tee. Mia <Picture 2> on the right "
            "wears a high-neck ivory blouse. Seated behind a wood desk with a softly lit wood wall "
            "behind them, they face the camera. A slow push in. "
            "2-4 seconds. Tao (S1) turns to Mia and asks quietly, <d>[English] " + line + "</d> "
            "4-5 seconds. Mia turns to him, lips closed, amused. Both stay in frame."
        )
        return JsonProductionShot(
            id=_SHOTS[index], title="Already rolling" if index else "Sound check",
            duration_s=4 if index else 5, dialogue=[line],
            pictures=[JsonProductionPicture(index=i, role="actor", label=name)
                      for i, name in enumerate(CAST, 1)],
            prompt=PromptSections(
                subject_definitions=(
                    "Tao (S1) is the adult man in <Picture 1>, with wavy black hair, a short goatee "
                    "and round dark sunglasses. His three views depict one person. Mia (S2) is the "
                    "adult woman in <Picture 2> with long wavy dark hair and dangling gold earrings. Each sheet shows one person from several angles."
                ),
                summary="Mia gives Tao a knowing answer." if index else "Tao checks with Mia before a take.",
                retention_analysis=(
                    "Keep the face, hair and glasses from <Picture 1> on Tao only and the face, hair "
                    "and earrings from <Picture 2> on Mia only. Exactly two adults in one shared studio."
                ),
                detailed_description=description + " One continuous take. No captions or split screen.",
                overall_soundscape=(
                    "Clear close-miked English. Mia has a warm female voice. Tao listens silently."
                    if index else "Clear close-miked English. Tao has a warm male voice. Mia listens silently."
                ) + " Soft studio room tone.",
                non_diegetic_music="No music.",
            ),
        )
    title = "Next shot" if index else "My first shot"
    subject = "<Picture 1> defines the subject, setting, textures and lighting."
    beat = _MOVES[movement]
    detail = "Preserve subject identity. Let natural parallax reveal a little more of the scene."
    sound = "Quiet location ambience consistent with the scene. No voices."
    opening = (
        "Continue from the exact closing composition and motion of the preceding footage."
        if index else "Begin with the composition of <Picture 1>."
    )
    return JsonProductionShot(
        id=_SHOTS[index],
        title=title,
        duration_s=4 if index else 5,
        pictures=[JsonProductionPicture(index=1, role="scene", label="Starting image")],
        prompt=PromptSections(
            subject_definitions=subject,
            summary=beat,
            retention_analysis="Keep attention on the subtle movement within one steady take.",
            detailed_description=f"{opening} {beat} {detail} No cuts.",
            overall_soundscape=sound,
            non_diegetic_music="No music.",
        ),
    )


def _picture(name: str, data: bytes) -> tuple[str, str, bytes]:
    if not data or len(data) > min(settings.max_upload_mb, 63) * 1024 * 1024:
        raise HTTPException(400, "The image is empty or too large. Choose another image.")
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
            suffix = Path(name).suffix.lower()
            if suffix not in ALLOWED_IMAGE_EXT or Image.registered_extensions()[suffix] != image.format:
                raise ValueError
            mime = Image.MIME[image.format]
            image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(400, "Please choose a valid JPG, PNG or WebP image.") from exc

    return name, mime, data


def _new_session(picture: tuple[str, bytes] | None, movement: str) -> _Session:
    custom = picture is not None
    images = [_picture(*picture)] if picture else [_picture(p.name, p.read_bytes()) for p in CAST.values()]
    document = JsonProductionDocument(revision=1, shots=[_shot(i, custom, movement) for i in range(2)])
    project = create_project(
        "My film" if custom else "Tao & Mia", "", mode=ProjectMode.json_production
    )
    save_json_production_document(project.id, document)
    for shot in document.shots:
        for i, (name, mime, data) in enumerate(images, 1):
            save_json_production_asset(
                project.id, shot, "picture", i, filename=name, content_type=mime, data=data,
            )
    active = _Session(
        project_id=project.id,
        custom=custom,
        movement=movement,
        digests=[hashlib.sha256(data).hexdigest() for _, _, data in images],
        revision=document.revision,
    )
    active.save()
    return active


def _describe(job: JobRecord) -> dict:
    url, error, status = None, job.error, job.status
    progress = (job.params.get("tela_task") or {}).get("progress")
    if status == JobStatus.succeeded:
        try:
            path = video_context._output_file(job, "video")
            url = f"/api/files/jobs/{job.id}/outputs/{path.name}"
            progress = 100
        except video_context.VideoContextError:
            status, error = JobStatus.failed, "Saved video missing. Check the project files."
    return {
        "id": job.id,
        "status": status.value,
        "progress": progress,
        "url": url,
        "error": "Rendering failed. Check the studio log and retry." if error and re.search(r"[\u4e00-\u9fff]", error) else error,
        "source_id": (job.params.get("video_context_source") or {}).get("source_job_id"),
    }


def first_project_status() -> dict:
    active = _session()
    return {
        "project_id": active.project_id if active else None,
        "custom": active.custom if active else False,
        "shots": [_describe(job) for job in active.jobs()] if active else [],
    }


def _context(source: JobRecord) -> video_context.ResolvedVideoContext:
    try:
        path = video_context._output_file(source, "video")
        media = video_context.probe_video(path)
        if (media.width, media.height) != (864, 480):
            raise video_context.VideoContextError("The first shot has the wrong dimensions for this project.")
        data = video_context._tela_tail(path, media, width=media.width, height=media.height)
    except video_context.VideoContextError as exc:
        raise HTTPException(409, f"Could not continue the shot. {exc}") from exc
    return video_context.ResolvedVideoContext(
        "context-tail.mp4",
        data,
        {
            "mode": "previous_shot",
            "source_job_id": source.id,
            "source_shot_id": _SHOTS[0],
            "source_output_key": "video",
            "media": asdict(media),
            "context_frames": TELA_HISTORY_FRAMES,
            "carry_audio": False,
            "workflow_owns_context": True,
            "reference_kind": TELA_MOTION_CONTEXT,
        },
    )


def _local_endpoint(motion: bool) -> str:
    try:
        endpoint = tela_endpoint()
        if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]+", endpoint):
            raise ValueError
        if motion and tela_endpoint(motion=True) != endpoint:
            raise ValueError
        return endpoint
    except ValueError as exc:
        raise HTTPException(503, "The local engine is not ready yet.") from exc


async def shoot(
    *,
    source_id: str | None = None,
    picture: tuple[str, bytes] | None = None,
    movement: str = "push",
    retry: bool = False,
) -> dict:
    if movement not in _MOVES or (source_id is not None and picture is not None):
        raise HTTPException(400, "Choose a camera move or continue the current shot.")
    async with _SUBMIT:
        active = _session()
        jobs = active.jobs() if active else []
        index = int(source_id is not None)
        if index and (not jobs or jobs[0].id != source_id or jobs[0].status != JobStatus.succeeded):
            raise HTTPException(409, "Finish the first shot of this project first.")

        if not active or (
            picture
            and (
                not active.custom
                or active.movement != movement
                or active.digests != [hashlib.sha256(picture[1]).hexdigest()]
            )
        ):
            if jobs and jobs[-1].status in {JobStatus.queued, JobStatus.uploading, JobStatus.running}:
                raise HTTPException(409, "Wait for the current shot to finish.")
            _local_endpoint(False)
            active = _new_session(picture, movement)
            jobs = []

        if len(jobs) > index:
            previous = jobs[index]
            if retry and previous.status == JobStatus.succeeded and not _describe(previous)["url"]:
                raise HTTPException(409, "Video missing. Restore the project file or create a new shot.")
            if not retry or previous.status not in {JobStatus.failed, JobStatus.cancelled}:
                return first_project_status()
            # Monitoring may have failed while Tela was still rendering.
            if (
                not previous.params.get("managed_tela")
                and previous.external_task_id
                and (previous.params.get("tela_task") or {}).get("status") != "failed"
            ):
                if previous.params.get("tela_base_url") != _local_endpoint(bool(index)):
                    raise HTTPException(409, "The original engine disconnected. Check the saved result.")
                previous.status, previous.error = JobStatus.running, None
                save_job(previous)
                try:
                    await resume_pipeline_job(previous)
                except Exception as exc:
                    previous.status, previous.error = JobStatus.failed, str(exc)
                    save_job(previous)
                    raise HTTPException(503, "Cannot check shot progress right now.") from exc
                return first_project_status()

        document = load_json_production_document(active.project_id)
        if document.revision != active.revision or [s.id for s in document.shots] != list(_SHOTS):
            raise HTTPException(409, "The storyboard changed. Check the original project.")
        shot = document.shots[index]
        if shot.pictures != _shot(index, active.custom, active.movement).pictures or len(shot.pictures) != len(active.digests):
            raise HTTPException(409, "The list of reference images changed. Check the project.")
        for i, digest in enumerate(active.digests, 1):
            asset = load_json_production_asset(active.project_id, shot, "picture", i)
            if not asset or hashlib.sha256(asset[1].read_bytes()).hexdigest() != digest:
                raise HTTPException(409, "A reference image changed or is missing.")

        endpoint = _local_endpoint(bool(index))
        context = await asyncio.to_thread(_context, jobs[0]) if index else None

        def track(job: JobRecord) -> None:
            # Persist the ID before background execution can submit a provider task.
            job.params["tela_base_url"] = endpoint
            save_job(job)
            active.job_ids[index:] = [job.id]
            active.save()

        await _submit_json_shot(
            active.project_id,
            _SHOTS[index],
            active.revision,
            "tela",
            [],
            [],
            context=context,
            on_created=track,
        )
        return first_project_status()

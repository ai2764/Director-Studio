"""Submit Tela jobs once and collect their output by durable remote task ID."""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from ....config import settings
from ....integrations.tela import TELA_HISTORY_FRAMES, TELA_MOTION_CONTEXT, TelaClient
from ...h3.frames import FPS
from ...schemas import JobRecord, JobStatus
from .. import store
from .h3_api import H3ApiExecutionAdapter

logger = logging.getLogger(__name__)


def trim_tela_continuation(video: bytes, output_frames: int) -> bytes:
    """Cut the history and any frame-grid padding from the video and its audio."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("ffmpeg is required to trim Tela Motion Context output")
    start = TELA_HISTORY_FRAMES
    end = start + output_frames
    with tempfile.TemporaryDirectory(prefix="ds-tela-trim-") as folder:
        source = Path(folder) / "raw.mp4"
        output = Path(folder) / "video.mp4"
        source.write_bytes(video)
        try:
            subprocess.run(
                [
                    ffmpeg, "-nostdin", "-v", "error", "-i", str(source),
                    "-map", "0:v:0", "-map", "0:a:0?",
                    "-vf", f"trim=start_frame={start}:end_frame={end},setpts=PTS-STARTPTS",
                    "-af", f"atrim=start={start / FPS:.9f}:end={end / FPS:.9f},asetpts=PTS-STARTPTS",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(output),
                ],
                check=True, capture_output=True, timeout=120,
            )
            return output.read_bytes()
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("Unable to trim Tela Motion Context video and audio") from exc


class TelaExecutionAdapter(H3ApiExecutionAdapter):
    id = "tela"

    async def run(self, job, pipeline, inputs, cancel_event, runtime):
        try:
            job.status = JobStatus.uploading
            store.save_job(job)
            from ....first_run.runtime import worker
            async with worker(job):
                client = TelaClient(job.params["tela_base_url"])
                request = client.video_request(job.params, inputs)
                if cancel_event.is_set():
                    raise asyncio.CancelledError
                # A restart from this state must never replay create_video.
                job.status = JobStatus.running
                store.save_job(job)
                task_id = await client.create_video(request)
                job = store.load_job(job.id) or job
                job.external_task_id = task_id
                store.save_job(job)
                await self._collect(job, pipeline, client, cancel_event)
        except asyncio.CancelledError:
            self._mark_cancelled(job.id)
        except Exception as exc:
            self._mark_failed(job.id, exc, cancel_event)
        finally:
            self._finalize(job.id)

    async def resume(self, job, pipeline, cancel_event, runtime):
        try:
            if job.params.get("managed_tela"):
                raise ValueError("Previous local session ended. Check saved results before starting again.")
            client = TelaClient(job.params["tela_base_url"])
            await self._collect(job, pipeline, client, cancel_event)
        except asyncio.CancelledError:
            self._mark_cancelled(job.id)
        except Exception as exc:
            self._mark_failed(job.id, exc, cancel_event)
        finally:
            self._finalize(job.id)

    async def _collect(self, job, pipeline, client, cancel_event):
        task_id = str(job.external_task_id)
        deadline = time.monotonic() + settings.job_timeout_sec
        while not cancel_event.is_set():
            task = await client.get_video(task_id)
            job = store.load_job(job.id) or job
            if task != job.params.get("tela_task"):
                job.params = {**job.params, "tela_task": task}
                store.save_job(job)
            state = task.get("status")
            if state in {"completed", "failed"}:
                try:
                    if state == "failed":
                        raise ValueError(f"Tela generation failed: {task.get('error')}")
                    if cancel_event.is_set():
                        raise asyncio.CancelledError
                    video = await client.download_video(task_id)
                finally:
                    if settings.h3_tela_auto_free and not job.params.get("managed_tela"):
                        try:
                            if not await client.free_if_idle():
                                logger.info("Skipped Tela release for job %s (busy or unknown queue)", job.id)
                        except Exception:
                            logger.warning("Could not release Tela VRAM for job %s", job.id, exc_info=True)
                break
            if state not in {"queued", "in_progress"}:
                raise ValueError(f"Unknown Tela task status: {state}")
            if time.monotonic() >= deadline:
                raise TimeoutError("Tela monitoring timed out. Resume the existing task to check the result.")
            try:
                await asyncio.wait_for(cancel_event.wait(), timeout=settings.poll_interval_sec)
            except TimeoutError:
                pass
        if cancel_event.is_set():
            raise asyncio.CancelledError
        context = job.params.get("video_context_source") or {}
        if context.get("reference_kind") == TELA_MOTION_CONTEXT:
            video = await asyncio.to_thread(trim_tela_continuation, video, int(job.params["frames"]))
        if cancel_event.is_set():
            raise asyncio.CancelledError
        saved = {"video": store.save_output_file(job.id, "video", "video.mp4", video, project_id=job.project_id)}
        pipeline.postprocess_job_outputs(job, saved)
        job.status = JobStatus.succeeded
        job.error = None
        job.outputs = store.build_output_slots(job.id, saved, labels=pipeline.output_labels)
        job.input_previews = store.input_preview_urls(job.id)
        store.save_job(job)

    @staticmethod
    def _mark_failed(job_id: str, exc: Exception, cancel_event: asyncio.Event) -> None:
        if cancel_event.is_set():
            TelaExecutionAdapter._mark_cancelled(job_id)
            return
        logger.exception("Tela job %s failed", job_id)
        job = store.load_job(job_id)
        if job is not None:
            job.status = JobStatus.failed
            job.error = str(exc)[:1000]
            store.save_job(job)

    @staticmethod
    def cancellation_message(job: JobRecord) -> str:
        if job.external_task_id:
            return "Monitoring stopped locally. Tela may still finish the remote generation."
        if job.status == JobStatus.running:
            return "Tela submission was in flight. Check the server before resubmitting."
        return "Tela job cancelled before submission."

    @staticmethod
    def _mark_cancelled(job_id: str) -> None:
        job = store.load_job(job_id)
        if job is None or job.status == JobStatus.cancelled:
            return
        job.error = TelaExecutionAdapter.cancellation_message(job)
        job.status = JobStatus.cancelled
        store.save_job(job)

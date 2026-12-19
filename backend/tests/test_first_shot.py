"""Guided shots through the real runner and Tela adapter, with local HTTP mocked."""

import asyncio
import io
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException
from PIL import Image

from app.api import first_shot
from app.config import settings
from app.core.jobs import load_job, runner, save_job
from app.core.projects import (
    load_json_production_asset,
    load_json_production_document,
    load_project,
    save_json_production_document,
    video_context,
)
from app.core.schemas import JobStatus
from app.integrations.tela import TelaClient


@pytest.fixture
def tela(monkeypatch):
    url = "http://127.0.0.1:17990"
    monkeypatch.setattr(settings, "h3_tela_base_url", url)
    monkeypatch.setattr(settings, "h3_tela_motion_base_url", url)
    calls = []
    results = {"mp4": b"\x00\x00\x00\x18ftypmp42video", "status": "completed"}

    async def request(self, method, path, **kwargs):
        assert self.base_url == url
        if method == "POST":
            calls.append(kwargs)
            return httpx.Response(202, json={"id": f"vid_{len(calls)}"})
        if path.endswith("/content"):
            return httpx.Response(200, content=results["mp4"])
        if results["status"] == "offline":
            raise ConnectionError("offline")
        return httpx.Response(200, json={"status": results["status"], "progress": 100})

    monkeypatch.setattr(TelaClient, "request", request)
    return calls, results


async def finish(**options):
    status = await first_shot.shoot(**options)
    job = await runner.await_pipeline_job(status["shots"][-1]["id"])
    assert job.status == JobStatus.succeeded, job.error
    return job


@pytest.mark.asyncio
async def test_opening_is_idempotent_and_uses_stored_photo(tela):
    calls, _ = tela
    assert first_shot.first_project_status()["project_id"] is None
    a, b = await asyncio.gather(first_shot.shoot(), first_shot.shoot())
    assert a == b
    job = await runner.await_pipeline_job(a["shots"][0]["id"])
    assert job.status == JobStatus.succeeded
    assert len(calls) == 1
    fields = calls[0]["data"]
    assert fields["frames"] == "124" and fields["size"] == "864x480"
    assert "audio" not in fields and "motion_context_frames" not in fields
    assert job.params["dialogue"] == ["Mia, are we rolling?"]
    assert job.params["audio_keys"] == []
    assert load_project(job.project_id).mode == "json_production"
    doc = load_json_production_document(job.project_id)
    assert len(doc.shots) == 2
    assert job.params["ref_roles"] == ["actor", "actor"]
    assert job.params["image_keys"] == ["ref_0", "ref_1"]
    for shot in doc.shots:
        assert [p.label for p in shot.pictures] == ["Tao", "Mia"]
        for i, ref in enumerate(first_shot.CAST.values(), 1):
            asset, file = load_json_production_asset(job.project_id, shot, "picture", i)
            assert asset.content_type == "image/jpeg"
            assert file.read_bytes() == ref.read_bytes() == calls[0]["files"][i - 1][1][1]
            assert f"<Picture {i}>" in shot.prompt.subject_definitions
    status = await first_shot.shoot(retry=True)
    assert status["shots"] == [
        {
            "id": job.id,
            "status": "succeeded",
            "progress": 100,
            "source_id": None,
            "url": job.outputs["video"].url,
            "error": None,
        }
    ]


@pytest.mark.asyncio
@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="requires FFmpeg")
async def test_continuation_passes_tail_and_trims_both_tracks(tela, tmp_path):
    calls, results = tela
    video = tmp_path / "fixture.mp4"
    await asyncio.to_thread(
        subprocess.run,
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=864x480:r=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-t",
            str(124 / 24),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            str(video),
        ],
        check=True,
        timeout=30,
    )
    results["mp4"] = video.read_bytes()
    source = await finish()
    second = await finish(source_id=source.id)
    assert second.params["frames"] == 90
    assert second.params["video_context_source"]["source_job_id"] == source.id
    assert calls[1]["data"]["frames"] == "124"
    assert calls[1]["data"]["motion_context_frames"] == "22"
    assert calls[1]["data"]["audio"] == "generate"
    assert [file[1][2] for file in calls[1]["files"]] == ["image/jpeg", "image/jpeg", "video/mp4"]
    assert calls[0]["files"] == calls[1]["files"][:2]
    tail = tmp_path / "tail.mp4"
    tail.write_bytes(calls[1]["files"][2][1][1])
    media = video_context.probe_video(tail)
    assert not media.has_audio and media.duration_s == pytest.approx(22 / 24, abs=0.002)
    output = video_context.probe_video(Path(second.outputs["video"].path))
    assert output.has_audio and output.duration_s == pytest.approx(90 / 24, abs=0.01)
    assert Path(source.outputs["video"].path).read_bytes() == results["mp4"]
    again = await first_shot.shoot(source_id=source.id)
    assert again["shots"][1]["id"] == second.id
    assert len(calls) == 2
    second.status = JobStatus.failed
    second.outputs.clear()
    save_job(second)
    recovered = await first_shot.shoot(source_id=source.id, retry=True)
    assert recovered["shots"][1]["status"] == "succeeded"
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_custom_project_rejects_stale_source_and_edited_board(tela):
    calls, _ = tela
    demo = await finish()
    image = io.BytesIO()
    Image.new("RGB", (32, 32)).save(image, format="PNG")
    photo = ("my.png", image.getvalue())
    custom = await finish(picture=photo, movement="orbit")
    assert demo.project_id != custom.project_id
    assert Path(demo.outputs["video"].path).is_file()
    assert first_shot.first_project_status()["custom"]
    assert (await finish(picture=photo, movement="orbit")).id == custom.id
    assert "Arc gently" in custom.params["prompt"]
    doc = load_json_production_document(custom.project_id)
    assert "Mia" not in doc.model_dump_json()
    with pytest.raises(HTTPException, match="first shot"):
        await first_shot.shoot(source_id=demo.id)
    doc.revision += 1
    save_json_production_document(custom.project_id, doc)
    with pytest.raises(HTTPException, match="storyboard"):
        await first_shot.shoot(source_id=custom.id)
    assert len(calls) == 2
    assert first_shot.first_project_status()["shots"][0]["url"]


@pytest.mark.asyncio
async def test_lost_monitor_resumes_existing_task_and_known_failure_needs_explicit_retry(tela):
    calls, results = tela
    results["status"] = "offline"
    failed = (await first_shot.shoot())["shots"][0]["id"]
    assert (await runner.await_pipeline_job(failed)).status == JobStatus.failed
    assert (await first_shot.shoot())["shots"][0]["id"] == failed
    results["status"] = "failed"
    await first_shot.shoot(retry=True)
    assert (await runner.await_pipeline_job(failed)).status == JobStatus.failed
    assert len(calls) == 1
    results["status"] = "completed"
    assert (await finish(retry=True)).id != failed
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_reject_bad_source_missing_file_and_cloud(tela, monkeypatch):
    calls, _ = tela
    with pytest.raises(HTTPException):
        await first_shot.shoot(picture=("corrupt.jpg", b"bad"))
    with pytest.raises(HTTPException):
        await first_shot.shoot(source_id="job_bogus")
    monkeypatch.setattr(settings, "h3_tela_base_url", "https://example.org")
    with pytest.raises(HTTPException):
        await first_shot.shoot()
    monkeypatch.setattr(settings, "h3_tela_base_url", settings.h3_tela_motion_base_url)
    source = await finish()
    Path(source.outputs["video"].path).unlink()
    with pytest.raises(HTTPException):
        await first_shot.shoot(source_id=source.id)
    assert len(calls) == 1
    job = load_job(source.id)
    job.params["json_storyboard_revision"] += 1
    save_job(job)
    with pytest.raises(HTTPException):
        await first_shot.shoot(source_id=source.id)


@pytest.mark.asyncio
async def test_failed_continuation_keeps_first_video_and_never_falls_back(tela, monkeypatch):
    calls, results = tela
    source = await finish()
    media = video_context.MediaInfo(864, 480, 24, 5, True, True)
    monkeypatch.setattr(video_context, "probe_video", lambda path: media)
    monkeypatch.setattr(video_context, "_tela_tail", lambda *args, **kwargs: b"tail")
    monkeypatch.setattr(settings, "h3_tela_motion_base_url", "")
    with pytest.raises(HTTPException):
        await first_shot.shoot(source_id=source.id)
    assert len(calls) == 1
    monkeypatch.setattr(settings, "h3_tela_motion_base_url", settings.h3_tela_base_url)
    results["status"] = "failed"
    first, second = (await first_shot.shoot(source_id=source.id))["shots"]
    assert (await runner.await_pipeline_job(second["id"])).status == JobStatus.failed
    status = await first_shot.shoot(source_id=source.id)
    assert status["shots"][0] == first
    assert first["url"] == source.outputs["video"].url
    assert status["shots"][1]["status"] == "failed"
    assert len(calls) == 2
    assert calls[1]["data"]["motion_context_frames"] == "22"

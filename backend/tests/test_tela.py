import httpx
import pytest

from app.config import settings
from app.core.jobs import runner, store
from app.core.schemas import JobStatus
from app.integrations.tela import TelaClient, tela_generation_frames


@pytest.mark.asyncio
@pytest.mark.parametrize("motion", [False, True])
@pytest.mark.parametrize("count", [1, 2, 3])
async def test_upstream_voice_request_preserves_order(monkeypatch, motion, count):
    async def health(self, method, path, **kwargs):
        assert (method, path) == ("GET", "/health")
        return httpx.Response(200, json={"version": "0.6.3"})

    monkeypatch.setattr(TelaClient, "request", health)
    voices = ["lead", "guest", "narrator"][:count]
    params = {
        "prompt": " ".join(f"<Audio {i+1}>" for i in range(count)),
        "frames": 22, "image_keys": ["first"], "audio_keys": voices,
    }
    inputs = {key: (key + ".wav", key.encode()) for key in reversed(voices)}
    inputs["first"] = ("one.png", b"image")
    if motion:
        params.update(context_video_key="context_video",
                      video_context_source={"reference_kind": "tela_motion_context", "context_frames": 22})
        inputs["context_video"] = ("tail.mp4", b"video")
    request = await TelaClient("http://tela.test").prepare_request(params, inputs)
    assert request["data"]["options"] == "audio=generate"
    assert "audio" not in request["data"]
    assert "motion_context_frames" not in request["data"]
    expected = [("ref", "one.png")] + [("ref", name + ".wav") for name in voices]
    if motion:
        expected.append(("extend", "tail.mp4"))
    assert [(field, part[0]) for field, part in request["files"]] == expected


def test_legacy_voice_requires_patch_and_rejects_multiple(monkeypatch):
    params = {"prompt": "Guide <Audio 1>", "frames": 22, "image_keys": ["pic"], "audio_keys": ["guide"]}
    inputs = {"pic": ("pic.png", b"pic"), "guide": ("guide.wav", b"voice")}
    monkeypatch.setattr(settings, "h3_tela_legacy_voice", False)
    with pytest.raises(ValueError, match="Voice references"):
        TelaClient.video_request(params, inputs)
    monkeypatch.setattr(settings, "h3_tela_legacy_voice", True)
    assert TelaClient.video_request(params, inputs)["data"]["audio"] == "generate"
    with pytest.raises(ValueError, match="Voice references"):
        TelaClient.video_request({**params, "audio_keys": ["guide", "other"]}, inputs)
    with pytest.raises(ValueError, match="distinct"):
        TelaClient.video_request({**params, "audio_keys": ["pic"]}, inputs)
    with pytest.raises(ValueError, match="three"):
        TelaClient.video_request({**params, "audio_keys": ["a", "b", "c", "d"]}, inputs, upstream=True)


def test_motion_request_keeps_picture_order_and_pads_total_frames():
    request = TelaClient.video_request(
        {
            "prompt": "Continue the shot.",
            "frames": 22,
            "image_keys": ["first", "second"],
            "context_video_key": "context_video",
            "video_context_source": {"reference_kind": "tela_motion_context", "context_frames": 22},
        },
        {
            "second": ("two.png", b"image"),
            "context_video": ("tail.mp4", b"video"),
            "first": ("one.webp", b"image"),
        },
    )
    assert request["data"]["frames"] == "56"
    assert request["data"]["motion_context_frames"] == "22"
    assert [file[1][0] for file in request["files"]] == ["one.webp", "two.png", "tail.mp4"]
    with pytest.raises(ValueError, match="Shorten the shot"):
        tela_generation_frames(345, motion=True)


@pytest.mark.asyncio
async def test_existing_tela_task_can_resume_without_recreating_it(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "jobs_dir", tmp_path / "jobs")
    monkeypatch.setattr(settings, "h3_tela_base_url", "http://tela.test")
    monkeypatch.setattr(settings, "h3_tela_auto_free", True)
    calls = []

    async def request(self, method, path, **kwargs):
        calls.append((self.base_url, method, path))
        if path == "/health":
            return httpx.Response(200, json={"jobs_in_progress": 0, "jobs_queued": 0})
        if path == "/free":
            return httpx.Response(200, json={"ok": True})
        if method == "POST":
            assert "audio" not in kwargs["data"]
            return httpx.Response(202, json={"id": "vid_test"})
        if path.endswith("/content"):
            return httpx.Response(200, content=b"\x00\x00\x00\x18ftypmp42video")
        return httpx.Response(200, json={"status": "completed", "progress": 100})

    monkeypatch.setattr(TelaClient, "request", request)
    job = store.create_job(
        pipeline_id="h3_ref2va", asset_kind="productions", name="Tela",
        params={"h3_provider": "tela", "prompt": "A wave.", "frames": 22, "image_keys": ["ref"]},
    )
    await runner.start_pipeline_job(job, images={"ref": ("pic.png", b"image")})
    finished = await runner.await_pipeline_job(job.id)
    assert finished.status == JobStatus.succeeded
    assert finished.external_task_id == "vid_test"
    assert finished.outputs["video"].filename

    # Simulate a restart after the POST and before collection, with a new default URL.
    monkeypatch.setattr(settings, "h3_tela_base_url", "http://other.test")
    calls.clear()
    finished.status = JobStatus.running
    store.save_job(finished)
    assert await runner.recover_interrupted_jobs() == [job.id]
    recovered = await runner.await_pipeline_job(job.id)
    assert recovered.status == JobStatus.succeeded
    assert calls == [
        ("http://tela.test", "GET", "/v1/videos/vid_test"),
        ("http://tela.test", "GET", "/v1/videos/vid_test/content"),
        ("http://tela.test", "GET", "/health"),
        ("http://tela.test", "POST", "/free"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("health", [
    {}, {"jobs_in_progress": 1, "jobs_queued": 0},
    {"jobs_in_progress": 0, "jobs_queued": 1}, {"jobs_in_progress": 0},
])
async def test_tela_release_requires_known_idle_queue(monkeypatch, health):
    async def request(method, path, **kwargs):
        assert (method, path) == ("GET", "/health")
        return httpx.Response(200, json=health)

    client = TelaClient("http://tela.test")
    monkeypatch.setattr(client, "request", request)
    assert not await client.free_if_idle()


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled,failed", [(False, False), (True, False), (True, True)])
async def test_tela_cleanup_does_not_change_job_outcome(monkeypatch, tmp_path, enabled, failed):
    monkeypatch.setattr(settings, "jobs_dir", tmp_path / "jobs")
    monkeypatch.setattr(settings, "h3_tela_base_url", "http://tela.test")
    monkeypatch.setattr(settings, "h3_tela_auto_free", enabled)
    calls = []

    async def request(self, method, path, **kwargs):
        calls.append((method, path))
        if path == "/free":
            raise ValueError("unsupported")
        if path == "/health":
            return httpx.Response(200, json={"jobs_in_progress": 0, "jobs_queued": 0})
        if method == "POST":
            return httpx.Response(202, json={"id": "vid_1"})
        if path.endswith("/content"):
            return httpx.Response(200, content=b"1234ftypmp42video")
        return httpx.Response(200, json={"status": "failed" if failed else "completed", "error": "render failure"})

    monkeypatch.setattr(TelaClient, "request", request)
    job = store.create_job(pipeline_id="h3_ref2va", asset_kind="productions", name="Tela",
                           params={"h3_provider": "tela", "prompt": "A wave.", "frames": 22, "image_keys": ["ref"]})
    await runner.start_pipeline_job(job, images={"ref": ("pic.png", b"image")})
    finished = await runner.await_pipeline_job(job.id)
    assert finished.status == (JobStatus.failed if failed else JobStatus.succeeded)
    assert calls.count(("POST", "/free")) == int(enabled)
    if failed:
        assert "render failure" in finished.error
    if not enabled:
        assert ("GET", "/health") not in calls

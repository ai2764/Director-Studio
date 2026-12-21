from hashlib import sha256

import httpx
import pytest

from app.first_run import models


def test_installed_ref2va_minimum(monkeypatch, tmp_path):
    monkeypatch.setattr(models.settings, "first_shot_llm_root", tmp_path)
    files = models.required_files()
    assert len(files) == 7
    assert sum(f["bytes"] for f in files) == 73_084_599_440
    assert [f["path"] for f in files if "video_vae" in f["path"]] == [
        "vae/minimax_h3_video_vae_int8_convrot.safetensors"
    ]
    assert any("pika_h3_flex" in f["path"] for f in files)
    assert models.director_file() in files


def test_resume_and_verify(tmp_path):
    data = b'abcdefgh'
    dest = tmp_path / 'a.bin'
    dest.with_suffix('.part').write_bytes(data[:4])
    def reply(req):
        assert req.headers['range'] == 'bytes=4-'
        return httpx.Response(206, headers={'Content-Range':'bytes 4-7/8'}, content=data[4:])
    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        models.fetch(client, dest, dict(url='https://test/model', bytes=8, sha256=sha256(data).hexdigest()), lambda n: None)
    assert dest.read_bytes() == data


def test_invalid_download_never_installed(tmp_path):
    dest = tmp_path / 'a.bin'
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200,content=b'bad'))) as client:
        with pytest.raises(ValueError, match="checksum"):
            models.fetch(client, dest, dict(url='https://test/model', bytes=3, sha256='bad'), lambda n: None)
    assert not dest.exists()
    assert not dest.with_suffix('.part').exists()


@pytest.mark.parametrize("gpu,cap,mib", [
    ("RTX 3050", "8.6", 8192), ("RTX 3060", "8.6", 12288), ("RTX 3090", "8.6", 24576),
    ("RTX 4060 Laptop GPU", "8.9", 8188), ("RTX 4070", "8.9", 12282), ("RTX 4090", "8.9", 24564),
    ("RTX 5050", "12.0", 8188), ("RTX 5060 Ti", "12.0", 16384), ("RTX 5090", "12.0", 32607),
])
def test_detect_installed_gpu(gpu, cap, mib, monkeypatch, tmp_path):
    from app.first_run.director import configuration
    monkeypatch.setattr(models, "_device", None)
    monkeypatch.setattr(models.subprocess, "check_output",
                        lambda *a, **k: f"GPU-abc, NVIDIA GeForce {gpu}, {mib}, 7120, 570.12, {cap}")
    assert models.selected_uuid() == "GPU-abc"
    assert models.gpu().name == "NVIDIA GeForce " + gpu
    assert models.gpu().total == mib
    cmd = configuration(tmp_path / "server", tmp_path / "file", "27b", 8888, "test")["models"]["27b"]["cmd"]
    assert ("-ngl 14 " if mib < 12000 else "-ngl auto ") in cmd


@pytest.mark.parametrize("cap,mib,driver,reason", [
    ("7.5", 11000, 590, "RTX 30"), ("8.6", 6144, 590, "8 GB"), ("8.9", 6144, 610, "8 GB"),
    ("12.0", 7999, 610, "8 GB"), ("8.9", 8188, 531, "driver"),
])
def test_reject_unsuitable_device(cap, mib, driver, reason):
    assert reason in models.select_device(f"GPU-1, RTX, {mib}, 5900, {driver}, {cap}").error


def test_selects_compatible_available_card_and_pins_memory_query(monkeypatch):
    from app.first_run import runtime
    monkeypatch.setattr(models, "_device", None)
    def query(command, **kwargs):
        if "-i" in command:
            assert command[command.index("-i") + 1] == "GPU-next"
            return "7510"
        return """[N/A], [N/A]
GPU-old, RTX 2080 Ti, 11264, 11000, 610.88, 7.5
GPU-busy, RTX 5090, 32607, 800, 610.88, 12.0
GPU-next, RTX 3060, 12288, 9754, 610.88, 8.6
GPU-other, RTX 4060, 8188, 7012, 610.88, 8.9"""
    monkeypatch.setattr(models.subprocess, "check_output", query)
    assert models.selected_uuid() == "GPU-next"
    assert runtime._available() == 7510


def test_detection_retries_after_driver_failure(monkeypatch):
    from unittest.mock import Mock
    monkeypatch.setattr(models, "_device", None)
    monkeypatch.setattr(models.subprocess, "check_output", Mock(side_effect=[
        FileNotFoundError(), "invalid", "GPU-good, RTX 3080, 10240, 8012, 600.1, 8.6"]))
    assert models.gpu() is None
    assert models.gpu() is None
    assert models.selected_uuid() == "GPU-good"


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    files = [
        dict(path="diffusion_models/core.bin", bytes=4, sha256=sha256(b"core").hexdigest(),
             url="https://huggingface.co/core"),
        dict(path="loras/pika.bin", bytes=4, sha256=sha256(b"pika").hexdigest(),
             url="https://huggingface.co/pika"),
    ]
    root = tmp_path / "models"
    root.mkdir()
    monkeypatch.setattr(models, "CATALOG", files)
    monkeypatch.setattr(models, "_device", models.Device("GPU-test", "RTX 4090", 24564, 21000, 610, "8.9"))
    monkeypatch.setattr(models, "state", {})
    models.choose(str(root))
    models.STOP.clear()
    yield root
    models.STOP.clear()


@pytest.mark.parametrize("mib, layers", [(8188, "14"), (12282, "auto"), (24564, "auto")])
def test_installed_gpu_profile(catalog, monkeypatch, mib, layers):
    from app.first_run.director import configuration
    from app.first_run.runtime import memory_budget
    monkeypatch.setattr(models, "_device", models.Device("GPU-test", "RTX", mib, 6900, 610, "8.9"))
    assert models.status()["low_vram"] is (mib < 12000)
    cmd = configuration(catalog / "server", catalog / "file", "27b", 8888, "test")["models"]["27b"]["cmd"]
    assert f"-ngl {layers} " in cmd
    assert models.MIN_FREE_MIB == 6800
    for profile in ("shared", "auto"):
        assert memory_budget(models.MIN_FREE_MIB, profile) == 6144
        assert memory_budget(7900, profile) == 6144


def test_custom_options_and_budget(catalog):
    from app.first_run.runtime import memory_budget
    assert models.preferences() == {"memory": "auto", "source": "huggingface"}
    models.configure("shared", "mirror")
    data = models.status()
    assert data["memory"] == "shared" and data["source"] == "mirror"
    assert memory_budget(20000, "shared") == 12288
    assert memory_budget(20000, "auto") == 16384
    assert memory_budget(10400, "shared") == 6900


def test_single_plan_cannot_escape_catalog_or_skip_device_check(catalog):
    data = models.status()
    data["free"] = models.RESERVE + 4
    with pytest.raises(ValueError, match="free space"):
        models.plan(data, "prepare", None)
    with pytest.raises(ValueError, match="matching"):
        models.plan(data, "single", "../bad.bin")
    assert len(models.plan(data, "single", "loras/pika.bin")) == 1
    data.update(supported=False, error="unsupported")
    with pytest.raises(ValueError, match="unsupported"):
        models.plan(data, "single", "loras/pika.bin")


def test_conflicting_files_are_preserved(catalog):
    path = catalog / "loras/pika.bin"
    path.parent.mkdir()
    path.write_bytes(b"wrong")
    data = models.status()
    assert data["phase"] == "blocked"
    with pytest.raises(ValueError, match="never replaced"):
        models.plan(data, "create", None)
    path.write_bytes(b"fake")
    data = models.status()
    assert data["files"][1]["condition"] == "found"
    with pytest.raises(ValueError, match="checksum"):
        models.prepare(models.plan(data, "verify", None), "verify", "huggingface")
    assert path.read_bytes() == b"fake"
    assert models.status()["files"][1]["condition"] == "conflict"


@pytest.mark.asyncio
async def test_prepare_and_single_are_isolated_from_generation(catalog, monkeypatch):
    from app.first_run import api
    from app.config import settings
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(api.router)
    monkeypatch.setattr(api, "_task", None)
    monkeypatch.setattr(api, "_started", None)
    requests = []

    def download(client, path, item, progress):
        requests.append(item["url"])
        path.parent.mkdir()
        path.write_bytes(b"pika")
        models.verify(path, item, progress)

    monkeypatch.setattr(models, "fetch", download)
    monkeypatch.setattr(api, "shoot", lambda **kw: pytest.fail("unexpected render"))
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1234))
    async with httpx.AsyncClient(transport=transport, base_url=f"http://127.0.0.1:{settings.port}",
                                 headers={"X-DS-Setup": "1"}) as client:
        start = "/api/first-shot/start"
        assert (await client.post(start, data={"intent": "prepare"})).status_code == 400
        assert (await client.post(start, data={"intent": "other", "consent": "true"})).status_code == 422
        options = "/api/first-shot/options"
        assert (await client.post(options, data={"source": "huggingface", "memory": "auto",
                                                 "director": "qwen3-4b"})).status_code == 422
        assert (await client.post(options, data={"source": "huggingface", "memory": "auto",
                                                 "director": "off"})).status_code == 422
        assert (await client.post(options, data={"source": "bad", "memory": "auto"})).status_code == 422
        assert (await client.post(options, data={"source": "mirror", "memory": "shared"})).is_success
        for intent in ("single", "verify", "prepare"):
            payload = {"intent": intent, "consent": "true"}
            if intent == "single":
                payload["target"] = "loras/pika.bin"
            if intent == "prepare":
                core = catalog / "diffusion_models/core.bin"
                core.parent.mkdir()
                core.write_bytes(b"core")
            assert (await client.post(start, data=payload)).is_success
            await api._task
            data = models.status()
            assert data["result"] == intent and data["phase"] == "ready"
            assert data["done"] == data["work_bytes"] == (8 if intent == "prepare" else 4)
            assert data["files"][1]["condition"] == "verified"
            assert not (settings.data_dir / "first-shot-consent").exists()
    assert requests == ["https://hf-mirror.com/pika"]


def test_installed_director_selects_just_one_gguf(catalog, monkeypatch):
    from app.core.vram.director_model import get_director_model
    monkeypatch.setattr(models.settings, "first_shot_llm_root", catalog)
    data = models.status()
    assert data["director"] == get_director_model("llama-swap") == "qwen3.8-27b"
    assert data["total"] == data["missing"] == 8 + 18973870528 + models.PROJECTOR["bytes"]
    assert data["quantization"] == models.DEFAULT_QUANT
    with pytest.raises(ValueError, match="matching"):
        models.plan(data, "single", "llm/Qwen3-4B-Q4_K_M.gguf")
    with pytest.raises(ValueError, match="Unknown"):
        models.configure("auto", "huggingface", "qwen3-4b")
    options = models.settings.data_dir / "first-shot-options.json"
    options.write_text('{"director":"qwen3-4b"}', encoding="utf8")
    assert models.director_model() == "qwen3.8-27b"
    with pytest.raises(ValueError, match="Unknown"):
        models.configure("shared", "mirror", "off")
    options.write_text('{"director":"off"}', encoding="utf8")
    assert models.status()["total"] == 8 + 18973870528 + models.PROJECTOR["bytes"]
    models.configure("auto", "huggingface")
    assert get_director_model("llama-swap") == "qwen3.8-27b"
    models.configure("auto", "huggingface", "qwen3.8-27b")
    assert models.status()["total"] == 8 + 18973870528 + models.PROJECTOR["bytes"]


@pytest.mark.asyncio
async def test_required_director_preflight_retries_and_releases(catalog, monkeypatch):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from app.first_run import api
    monkeypatch.setattr(models.settings, "first_shot_llm_root", catalog)
    item = dict(path="llm/test.gguf", bytes=4, sha256=sha256(b"gguf").hexdigest(), url="https://test/model")
    monkeypatch.setitem(models.QUANTS, models.DEFAULT_QUANT, item)
    monkeypatch.setattr(api, "_checked_director", None)
    monkeypatch.setattr(api, "shoot", AsyncMock())
    (models.settings.data_dir / "first-shot-consent").touch()
    for f, content in zip(models.CATALOG, [b"core", b"pika"]):
        (catalog / f["path"]).parent.mkdir()
        (catalog / f["path"]).write_bytes(content)
    assert not models.authorized()
    (catalog / "llm").mkdir()
    (catalog / item["path"]).write_bytes(b"gguf")
    monkeypatch.setattr(models.settings, "director_vision_base_url", "http://vision.test/v1")
    assert models.authorized()
    events = []

    @asynccontextmanager
    async def session(*, release_on_exit):
        assert release_on_exit
        assert models.state["phase"] == "director"
        try:
            yield
        finally:
            events.append("released")

    probe = AsyncMock(side_effect=[RuntimeError("unavailable"), None])
    monkeypatch.setattr(api, "get_orchestrator", lambda: SimpleNamespace(llm_session=session, ensure_llm_ready=probe))
    files = models.status()["files"]
    await api.prepare_and_shoot(files, "verify", "huggingface")
    probe.assert_not_awaited()
    await api.prepare_and_shoot(files, "create", "huggingface")
    assert models.state["phase"] == "failed"
    api.shoot.assert_not_awaited()
    await api.prepare_and_shoot(files, "prepare", "huggingface")
    assert models.state["phase"] == "ready"
    assert events == ["released", "released"]
    await api.prepare_and_shoot(files, "create", "huggingface")
    assert probe.await_count == 2
    api.shoot.assert_awaited_once()


@pytest.mark.asyncio
async def test_installed_director_rejects_corrupt_file_before_launch(catalog, monkeypatch):
    from app.first_run.director import InstalledDirector
    monkeypatch.setattr(models.settings, "first_shot_llm_root", catalog)
    item = dict(path="llm/example.gguf", bytes=4, sha256=sha256(b"good").hexdigest())
    monkeypatch.setitem(models.QUANTS, models.DEFAULT_QUANT, item)
    lifecycle = InstalledDirector("http://127.0.0.1:11763/v1", api_key="private")
    assert await lifecycle.list_models() == []
    (catalog / "llm").mkdir()
    (catalog / item["path"]).write_bytes(b"oops")
    with pytest.raises(ValueError, match="checksum"):
        await lifecycle.prepare("qwen3.8-27b")
    assert not lifecycle.alive()
    assert await lifecycle.list_models() == []
    await lifecycle.release([])
    await lifecycle.close()


@pytest.mark.asyncio
async def test_installed_handoff_checks_even_after_lost_ready_flag(catalog, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from app.core.vram.orchestrator import VramOrchestrator
    monkeypatch.setattr(models.settings, "first_shot_llm_root", catalog)
    runtime = SimpleNamespace(uses_local_gpu=True, release=AsyncMock(side_effect=RuntimeError("unconfirmed")))
    orch = VramOrchestrator(provider=SimpleNamespace(provider_id="llama-swap", lifecycle=runtime, client=None))
    with pytest.raises(RuntimeError, match="unconfirmed"):
        async with orch.tela_session():
            pytest.fail("must not start Tela")
    assert orch.owner is None
    runtime.release.side_effect = None
    async with orch.tela_session():
        assert orch.owner == "tela"
    assert orch.owner is None
    assert runtime.release.await_count == 2


@pytest.mark.asyncio
async def test_director_waits_for_completed_tela_cleanup(catalog, monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from app.first_run import api
    from app.core.vram.orchestrator import VramOrchestrator
    monkeypatch.setattr(models.settings, "first_shot_llm_root", catalog)
    runtime = SimpleNamespace(uses_local_gpu=True, release=AsyncMock(), prepare=AsyncMock())
    client = SimpleNamespace(generate=AsyncMock(return_value="A slow pan."))
    orch = VramOrchestrator(provider=SimpleNamespace(provider_id="llama-swap", lifecycle=runtime, client=client))
    monkeypatch.setattr(api, "get_orchestrator", lambda: orch)
    monkeypatch.setattr(api, "first_project_status", lambda: {"shots": [{"status": "succeeded"}]})
    monkeypatch.setattr(api, "_task", None)
    async with orch.tela_session():
        task = asyncio.create_task(api.director_test())
        await asyncio.sleep(0)
        assert not task.done()
        runtime.prepare.assert_not_awaited()
    result = await asyncio.wait_for(task, timeout=2)
    assert result == {"model": "qwen3.8-27b", "reply": "A slow pan."}

@pytest.mark.parametrize("external_llm,external_vision,tela,count", [
    (True, True, False, 0), (True, False, False, 0), (True, True, True, 5), (False, True, False, 1),
    (False, False, False, 2), (False, True, True, 6), (False, False, True, 7)])
def test_service_ownership(monkeypatch, tmp_path, external_llm, external_vision, tela, count):
    monkeypatch.setattr(models.settings, "first_shot_llm_root", tmp_path)
    monkeypatch.setattr(models.settings, "first_shot_external_model", "external" if external_llm else "")
    monkeypatch.setattr(models.settings, "first_shot_tela", tela)
    monkeypatch.setattr(models.settings, "director_vision_base_url", "http://test/v1" if external_vision else "")
    assert len(models.required_files()) == count
    if not count:
        monkeypatch.setattr(models, "folder", lambda: pytest.fail("read model folder"))
        monkeypatch.setattr(models, "gpu", lambda: pytest.fail("queried GPU"))
        data = models.status()
        assert data["missing"] == data["total"] == 0
        assert models.plan(data, "setup", None) == []


def test_connection_keys_are_private_and_bound_to_origin():
    from app.first_run.connections import Connections, candidate
    a = Connections("http://localhost:1234/v1", "director", "secret", "http://localhost:8188")
    assert "secret" not in str(a.public())
    with pytest.raises(ValueError):
        candidate(a, "http://another.test/v1", "director", "", True, a.comfy)
    with pytest.raises(ValueError):
        candidate(a, "", "", "", False, "file:///unsafe")


@pytest.mark.asyncio
async def test_setup_checks_without_creating_any_shot(monkeypatch, catalog):
    from app.first_run import api
    from unittest.mock import AsyncMock
    monkeypatch.setattr(api, "check_setup", AsyncMock())
    monkeypatch.setattr(api, "shoot", AsyncMock())
    monkeypatch.setattr(models, "prepare", lambda *a: pytest.fail("unexpected scan"))
    await api.prepare_and_shoot([], "setup", "huggingface")
    api.check_setup.assert_awaited_once()
    api.shoot.assert_not_called()
    assert models.state["result"] == "setup"


def test_optional_model_sets(catalog):
    def paths(kind):
        return {f["path"] for f in models.image_status(kind)["files"]}
    actors, scenes = paths("actors"), paths("scenes")
    assert scenes == paths("props")
    assert len(actors) == 6 and len(scenes) == 5 and len(actors & scenes) == 4
    assert not (actors | scenes) & {f["path"] for f in models.required_files()}
    assert sum(f["bytes"] for f in models.IMAGE_CATALOG) == 53_446_618_975
    for f in models.IMAGE_CATALOG:
        assert len(f["sha256"]) == 64 and "/resolve/main/" not in f["url"]


@pytest.mark.asyncio
async def test_asset_consent_resume_and_reuse(catalog, monkeypatch):
    from fastapi import FastAPI
    from app.first_run import api
    app = FastAPI()
    app.include_router(api.router)
    monkeypatch.setattr(api, "_task", None)
    monkeypatch.setattr(api, "_asset_state", {"phase": "idle"})
    monkeypatch.setattr(models.settings, "first_shot_external_comfy", False)
    monkeypatch.setattr(models, "IMAGE_CATALOG", [
        dict(models.CATALOG[0], kinds=["actors", "props"]),
        dict(models.CATALOG[1], kinds=["actors"]),
    ])
    core = catalog / "diffusion_models/core.bin"
    core.parent.mkdir()
    core.write_bytes(b"core")
    partial = catalog / "loras/pika.part"
    partial.parent.mkdir()
    partial.write_bytes(b"pi")
    models.configure("auto", "mirror")
    original = models.state.copy()
    calls = []
    def reply(req):
        calls.append((str(req.url), req.headers["range"]))
        return httpx.Response(206, headers={"Content-Range": "bytes 2-3/4"}, content=b"ka")
    client_type = httpx.Client
    monkeypatch.setattr(models.httpx, "Client", lambda **kw: client_type(transport=httpx.MockTransport(reply), **kw))
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1234))
    async with httpx.AsyncClient(transport=transport, base_url=f"http://127.0.0.1:{models.settings.port}",
                                 headers={"X-DS-Setup": "1"}) as client:
        url = "/api/first-shot/assets/actors"
        assert (await client.get(url)).json()["missing"] == 2
        assert (await client.post(url)).status_code == 400
        assert (await client.post(url, data={"verify_only": True})).status_code == 409
        assert not calls
        assert (await client.post(url, data={"consent": True})).status_code == 200
        await api._task
        assert calls == [("https://hf-mirror.com/pika", "bytes=2-")]
        assert models.state == original and not partial.exists()
        assert (await client.get(url)).json()["ready"]
        monkeypatch.setattr(models, "_verified", {})
        assert (await client.get("/api/first-shot/assets/props")).json()["ready"]
        core.write_bytes(b"bad!")
        import os
        os.utime(core, (100, 100))
        assert not (await client.get(url)).json()["ready"]
        assert (await client.post(url, data={"verify_only": True})).status_code == 200
        await api._task
        assert api._asset_state["phase"] == "failed"
        assert "core.bin" in (await client.get(url)).json()["blocked"]
        assert core.read_bytes() == b"bad!"
        monkeypatch.setattr(models.settings, "first_shot_external_comfy", True)
        monkeypatch.setattr(models, "folder", lambda: pytest.fail("external service inspected local files"))
        assert (await client.get(url)).json() == {"external": True}
        assert (await client.post(url, data={"consent": True})).status_code == 409


@pytest.mark.parametrize("quant", models.QUANTS)
def test_director_quantization_controls_files_and_command(catalog, monkeypatch, quant):
    from app.first_run.director import configuration
    monkeypatch.setattr(models.settings, "first_shot_llm_root", catalog)
    monkeypatch.setattr(models, "_device", models.Device("GPU-test", "RTX", 8188, 7100, 610, "8.9"))
    models.configure("auto", "huggingface", quantization=quant)
    models.configure("shared", "mirror")
    item = models.QUANTS[quant]
    status = models.status()
    assert status["quantization"] == quant
    choice = next(v for v in status["quantizations"] if v["id"] == quant)
    assert choice["experimental"] == item.get("experimental", False)
    assert choice["default"] == (quant == models.DEFAULT_QUANT)
    assert status["director"] == models.DIRECTOR
    assert status["total"] == 8 + item["bytes"] + models.PROJECTOR["bytes"]
    assert [f["path"] for f in status["files"] if f["path"].startswith("llm/")] == [
        item["path"], models.PROJECTOR["path"]]
    assert len({v["path"] for v in models.QUANTS.values()}) == len(models.QUANTS)
    assert item["url"].endswith("/" + item["path"].split("/")[-1])
    assert len(item["sha256"]) == 64
    status["free"] = item["bytes"] + models.RESERVE
    assert models.plan(status, "single", item["path"])[0]["sha256"] == item["sha256"]
    monkeypatch.setitem(item, "low_vram_layers", 11)
    cmd = configuration(catalog / "server", catalog / item["path"], models.DIRECTOR,
                        8081, "key")["models"][models.DIRECTOR]["cmd"]
    assert item["path"] in cmd and "-ngl 11 " in cmd and "--no-mmproj-offload" in cmd


def test_switch_existing_ggufs_without_downloading(catalog, monkeypatch):
    monkeypatch.setattr(models.settings, "first_shot_llm_root", catalog)
    monkeypatch.setattr(models.settings, "first_shot_tela", False)
    monkeypatch.setattr(models.settings, "director_vision_base_url", "http://127.0.0.1:8080/v1")
    (catalog / "llm").mkdir()
    for quant, item in models.QUANTS.items():
        data = quant.encode()
        monkeypatch.setitem(item, "bytes", len(data))
        monkeypatch.setitem(item, "sha256", sha256(data).hexdigest())
        (catalog / item["path"]).write_bytes(data)
    for quant in [*models.QUANTS, models.DEFAULT_QUANT]:
        models.configure("auto", "huggingface", quantization=quant)
        status = models.status()
        assert len(status["files"]) == 1 and status["missing"] == 0
        assert status["files"][0]["path"] == models.QUANTS[quant]["path"]
        models.prepare(models.plan(status, "verify", None), "verify", "huggingface")
        assert models.status()["files"][0]["condition"] == "verified"
    for quant, item in models.QUANTS.items():
        assert (catalog / item["path"]).read_bytes() == quant.encode()


def test_ignore_invalid_or_external_director_quantization(catalog, monkeypatch):
    monkeypatch.setattr(models.settings, "first_shot_llm_root", catalog)
    options = models.settings.data_dir / "first-shot-options.json"
    for raw in ('{"quantization":"../bad"}', '{"quantization":[]}', 'invalid'):
        options.write_text(raw)
        assert models.status()["quantization"] == models.DEFAULT_QUANT
    models.configure("auto", "mirror", quantization="Q3_K_M")
    monkeypatch.setattr(models.settings, "first_shot_external_model", "external")
    assert "quantization" not in models.status()
    assert "quantizations" not in models.status()
    assert models.required_files() == models.CATALOG
    with pytest.raises(ValueError):
        models.configure("shared", "mirror", quantization="Q4_K_M")
    models.configure("shared", "huggingface")
    monkeypatch.setattr(models.settings, "first_shot_external_model", "")
    assert models.status()["quantization"] == "Q3_K_M"


@pytest.mark.asyncio
async def test_options_quantization_unloads_before_switching(catalog, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from fastapi import FastAPI
    from app.first_run import api
    from app.core.vram.orchestrator import VramOrchestrator
    monkeypatch.setattr(models.settings, "first_shot_llm_root", catalog)
    lifecycle = SimpleNamespace(uses_local_gpu=True, release=AsyncMock())
    orch = VramOrchestrator(provider=SimpleNamespace(provider_id="llama-swap", lifecycle=lifecycle, client=None))
    monkeypatch.setattr(api, "get_orchestrator", lambda: orch)
    monkeypatch.setattr(api, "first_project_status", lambda: {"shots":[]})
    monkeypatch.setattr(api, "_task", None)
    app = FastAPI()
    app.include_router(api.router)
    models.state.update(result="setup", checks=["llm"])
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1234))
    async with httpx.AsyncClient(transport=transport, base_url=f"http://127.0.0.1:{models.settings.port}",
                                 headers={"X-DS-Setup":"1"}) as client:
        async def change(quant):
            return await client.post("/api/first-shot/options", data={
                "source":"mirror", "memory":"auto", "quantization":quant})
        assert (await change("invalid")).status_code == 422
        orch.owner = "llm"
        assert (await change("Q3_K_M")).status_code == 409
        orch.owner = None
        lifecycle.release.assert_not_awaited()
        lifecycle.release.side_effect = RuntimeError("busy")
        assert (await change("Q3_K_M")).status_code == 503
        assert models.status()["quantization"] == models.DEFAULT_QUANT
        lifecycle.release.side_effect = None
        assert (await change("Q3_K_M")).is_success
        assert lifecycle.release.await_count == 2
        data = (await client.get("/api/first-shot/status")).json()
        assert data["quantization"] == "Q3_K_M"
        assert data["result"] is None and not data["checks"]
        assert (await change("Q3_K_M")).is_success
        assert lifecycle.release.await_count == 2


@pytest.mark.parametrize("external_director", ["", "external-llm"])
def test_bundled_comfy_voice_graph_uses_only_installed_models(tmp_path, monkeypatch, external_director):
    from app.config import Settings
    from app.pipelines.h3_ref2va.workflow import build_ref2va_prompt
    from app.workflow_profiles.h3.store import H3ProfileStore

    monkeypatch.delenv("DS_H3_BUILTIN_WORKFLOW", raising=False)
    config = Settings(_env_file=None, first_shot_llm_root=tmp_path,
                      first_shot_external_comfy=False, first_shot_external_model=external_director)
    monkeypatch.setattr(models.settings, "h3_builtin_workflow", config.h3_builtin_workflow)
    profile = H3ProfileStore().resolve_builtin()
    graph, _ = build_ref2va_prompt(
        profile=profile, image_names=["actor.jpg"], audio_names=["one.wav", "two.wav"],
        prompt=("subject_definitions:\n<Picture 1> speaks with <Audio 1> and <Audio 2>.\n"
                "summary:\nB\nretention_analysis:\nC\ndetailed_description:\nD\n"
                "overall_soundscape:\nE\nnon_diegetic_music:\nF"),
        frames=90, seed=1,
    )
    folders = {"vae_name": "vae", "clip_name": "text_encoders",
               "unet_name": "diffusion_models", "lora_name": "loras"}
    names = {
        f"{folders[key]}/{value}"
        for node in graph.values() for key, value in node["inputs"].items() if key in folders
    }
    assert names == {item["path"] for item in models.CATALOG}
    assert "Pika" in profile.display_name
    assert graph["124"]["inputs"]["steps"] == 6
    assert graph["124"]["inputs"]["model"] == graph["126"]["inputs"]["model"] == ["132", 0]
    assert graph["132"]["inputs"]["model"] == ["131", 0]
    for index, name in enumerate(["one.wav", "two.wav"]):
        loader, slot = graph["136"]["inputs"][f"ref_audios.ref_audio_{index}"]
        assert slot == 0 and graph[loader]["inputs"]["audio"] == name


def test_installer_keeps_external_and_explicit_workflow_choices(tmp_path, monkeypatch):
    from app.config import Settings

    monkeypatch.delenv("DS_H3_BUILTIN_WORKFLOW", raising=False)
    assert Settings(_env_file=None, first_shot_llm_root=None).h3_builtin_workflow == "h3_ref2va.api.json"
    external = Settings(_env_file=None, first_shot_llm_root=tmp_path, first_shot_external_comfy=True)
    assert external.h3_builtin_workflow == "h3_ref2va.api.json"
    for name in ("h3_ref2va.api.json", "h3_ref2va_fast4.api.json"):
        monkeypatch.setenv("DS_H3_BUILTIN_WORKFLOW", name)
        assert Settings(_env_file=None, first_shot_llm_root=tmp_path).h3_builtin_workflow == name

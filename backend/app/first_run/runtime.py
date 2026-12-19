"""A single local, motion-capable Tela child. Never attach to another listener."""
import asyncio
import hashlib
import logging
import os
import subprocess
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from ..config import settings
from ..core.vram import get_orchestrator
from . import models

LOG = logging.getLogger(__name__)
BINARY = "e18be5801b587fd9dc654442a5987ae6eb4ac8b261a2ffb30187f168d8785a21"


def root():
    return Path(os.environ["DS_TELA_RUNTIME"])


def managed(endpoint):
    return bool(os.getenv("DS_TELA_RUNTIME")) and endpoint == os.environ.get("DS_MANAGED_TELA_URL")


def _available():
    return int(subprocess.check_output([
        "nvidia-smi", "-i", models.selected_uuid(), "--query-gpu=memory.free", "--format=csv,noheader,nounits"
    ], text=True, timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).strip())


def _start(endpoint, budget):
    folder = root()
    exe = folder / ("bin/tela.exe" if os.name == "nt" else "bin/tela")
    expected = BINARY if os.name == "nt" else (folder / "tela.sha256").read_text().strip()
    if hashlib.sha256(exe.read_bytes()).hexdigest() != expected:
        raise ValueError("The installed Tela engine did not pass verification.")
    cache = settings.data_dir / "tela"
    cache.mkdir(exist_ok=True)
    env = dict(os.environ, CUDA_VISIBLE_DEVICES=models.selected_uuid(),
               H3_HOST_PIN_LIMIT_MB="8192", TELA_MODELS=str(models.folder()), TELA_CACHE=str(cache / "cache"),
               TELA_OUTPUT_DIR=str(cache / "renders"), PATH=str(exe.parent) + os.pathsep + os.environ["PATH"])
    if os.name == "posix":
        env["LD_LIBRARY_PATH"] = str(folder.parent / "lib")
    args = [str(exe), "serve", "--listen", urlsplit(endpoint).netloc,
            "--preset", str(folder / "presets/default.txt"), "--preload-codecs", "off",
            "--vram-budget", f"{budget}mb", "--lora", "none", "--lora",
            "pika_h3_flex_ref2va_v1_bf16.safetensors:1.0:branch"]
    with (cache / "runtime.log").open("ab") as log:
        return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=folder,
                                env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def memory_budget(free, memory):
    cap = 12288 if memory == "shared" else 16384
    # Stream more INT8 blocks when available memory is tight.
    return min(cap, max(6144, free - 3500))


async def _ready(client, proc):
    for _ in range(300):
        if proc.poll() is not None:
            raise RuntimeError("The local engine stopped during startup. Check tela/runtime.log.")
        try:
            health = (await client.get("/health")).json()
            if health.get("ready") and (await client.get("/v1/models")).json().get("data"):
                if proc.poll() is None:
                    return
        except (httpx.HTTPError, ValueError):
            pass
        await asyncio.sleep(.5)
    raise TimeoutError("Local engine did not become ready.")


def _stop(proc):
    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=15)
    LOG.info("Stopped owned Tela worker pid=%s", proc.pid)


@asynccontextmanager
async def worker(job, *, setup_probe=False):
    endpoint = job.params["tela_base_url"]
    if not managed(endpoint):
        if job.params.get("managed_tela"):
            raise ValueError("Previous local engine is no longer available. Check saved outputs.")
        yield
        return
    if not settings.first_shot_tela:
        raise ValueError("Choose Local ComfyUI in Production, or switch to managed video setup for Tela.")
    if not setup_probe and not models.authorized():
        raise ValueError("Prepare the models from First Shot before generating.")
    async with get_orchestrator().tela_session():
        port = urlsplit(endpoint).port
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", port)
        except OSError:
            pass
        else:
            writer.close()
            raise RuntimeError("Local engine port is busy. Restart Director Studio.")
        try:
            for _ in range(360):
                free = await asyncio.to_thread(_available)
                if free >= models.MIN_FREE_MIB:
                    break
                models.state["waiting"] = True
                await asyncio.sleep(5)
            else:
                raise TimeoutError("The GPU is busy. Close other rendering tasks and retry.")
        finally:
            models.state["waiting"] = False
        budget = memory_budget(free, models.preferences()["memory"])
        LOG.info("VRAM available=%s MiB, worker budget=%s MiB", free, budget)
        proc = _start(endpoint, budget)
        LOG.info("Started owned Tela worker pid=%s", proc.pid)
        try:
            async with httpx.AsyncClient(base_url=endpoint, trust_env=False, timeout=4) as client:
                await _ready(client, proc)
                try:
                    yield
                finally:
                    # Cancelling monitoring must not terminate a render in progress.
                    deadline = time.monotonic() + settings.job_timeout_sec
                    while proc.poll() is None and time.monotonic() < deadline:
                        try:
                            info = (await client.get("/health")).json()
                        except (httpx.HTTPError, ValueError):
                            break
                        if not (info.get("jobs_in_progress") or info.get("jobs_queued")):
                            break
                        await asyncio.sleep(2)
        finally:
            await asyncio.to_thread(_stop, proc)

async def check_engine():
    from types import SimpleNamespace
    endpoint = os.environ["DS_MANAGED_TELA_URL"]
    async with worker(SimpleNamespace(params={"tela_base_url": endpoint}), setup_probe=True):
        # _ready requires both a healthy server and a non-empty model catalog.
        pass

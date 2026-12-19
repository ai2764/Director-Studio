"""Private, on-demand llama-swap for the First Shot launcher."""
import asyncio
import ctypes
import json
import logging
import os
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from ..config import settings
from ..core.llm.llama_swap import LlamaSwapLifecycle
from ..portable_harness import reserve_loopback_port
from . import models

LOG = logging.getLogger(__name__)


def _job(process):
    """Close both the proxy and its future llama-server child when Studio exits."""
    if os.name == "posix":
        import signal

        def close_group():
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        return close_group
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = ctypes.c_void_p
    kernel.CreateJobObjectW.restype = handle
    job = handle(kernel.CreateJobObjectW(None, None))
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    # Windows x64 JOBOBJECT_EXTENDED_LIMIT_INFORMATION, BasicLimitInformation.LimitFlags.
    limits = ctypes.create_string_buffer(144)
    ctypes.c_uint32.from_buffer(limits, 16).value = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (kernel.SetInformationJobObject(job, 9, limits, len(limits))
            and kernel.AssignProcessToJobObject(job, handle(int(process._handle)))):
        error = ctypes.get_last_error()
        kernel.CloseHandle(job)
        raise ctypes.WinError(error)
    return lambda: kernel.CloseHandle(job)


def configuration(server, path, model, port, key):
    for value in (server, path):
        if any(c in str(value) for c in ('"', '$', '\n', '\r')):
            raise ValueError("Choose a folder without quotes or dollar signs.")
    layers = models.director_file()["low_vram_layers"] if models.low_vram() else "auto"
    cmd = (f'"{server.as_posix()}" --host 127.0.0.1 --port ${{PORT}} '
           f'-m "{path.as_posix()}" -c 32768 -ngl {layers} -np 1 --jinja --no-webui '
           '--reasoning off --fit-target 1536')
    if models.local_vision():
        cmd += f' --mmproj "{path.with_name(Path(models.PROJECTOR["path"]).name).as_posix()}"'
        if models.low_vram():
            cmd += " --no-mmproj-offload"
    return {"healthCheckTimeout": 600, "logLevel": "info", "startPort": port,
            "apiKeys": [key], "models": {model: {"cmd": cmd, "ttl": 0}}}


class InstalledDirector(LlamaSwapLifecycle):
    def __init__(self, base_url, **kwargs):
        super().__init__(base_url, **kwargs)
        url = urlsplit(base_url)
        if url.hostname != "127.0.0.1" or not url.port or not kwargs.get("api_key"):
            raise ValueError("Invalid private Director endpoint.")
        self.address = url.netloc
        self.key = kwargs["api_key"]
        self.config = settings.data_dir / "director" / "config.yaml"
        self.process = self.close_job = self.signature = None

    def alive(self):
        return self.process is not None and self.process.poll() is None

    async def list_models(self):
        name = models.director_model()
        if models.managed_director() and models.inspect_file(models.folder(), models.director_file())[0] in ("found", "verified"):
            return [name]
        return []

    async def status(self, model):
        if self.alive():
            return await super().status(model)
        return dict(provider="llama-swap", uses_local_gpu=True, model=model, ready=False, loaded_instances=[])

    def stop(self):
        if self.close_job:
            self.close_job()
            self.close_job = None
        elif self.alive():
            self.process.kill()
        if self.process:
            self.process.wait(timeout=10)
            self.process = None
        self.signature = None
        self.config.unlink(missing_ok=True)

    async def close(self):
        try:
            self.stop()
        finally:
            await super().close()

    async def release(self, names):
        if self.alive():
            await super().release(names)
            LOG.info("AI Director unloaded. llama-swap reports no running models.")
        self.stop()

    async def _launch(self, model, path):
        root = settings.first_shot_llm_root
        suffix = ".exe" if os.name == "nt" else ""
        swap = root / ("llama-swap/llama-swap" + suffix)
        server = root / ("llama.cpp/llama-server" + suffix)
        self.config.parent.mkdir(exist_ok=True)
        config = configuration(server, path, model, reserve_loopback_port(), self.key)
        self.config.write_text(json.dumps(config, ensure_ascii=False), encoding="utf8")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("LLAMA_ARG_", "DS_"))}
        env["CUDA_VISIBLE_DEVICES"] = models.selected_uuid()
        env["PATH"] = os.pathsep.join((str(server.parent), str(root / "tela/bin"), env["PATH"]))
        if os.name == "posix":
            env["LD_LIBRARY_PATH"] = os.pathsep.join([str(server.parent), str(root / "lib")])
        with self.config.with_name("runtime.log").open("ab") as log:
            self.process = subprocess.Popen(
                [swap, "-config", self.config, "-listen", self.address],
                cwd=self.config.parent, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), start_new_session=os.name == "posix",
            )
        self.close_job = _job(self.process)
        for _ in range(100):
            if not self.alive():
                break
            try:
                async with asyncio.timeout(2):
                    if await super().list_models() == [model] and self.alive():
                        return
            except (httpx.HTTPError, TimeoutError):
                pass
            await asyncio.sleep(.1)
        raise RuntimeError("AI Director could not start. Check director/runtime.log and restart Studio.")

    async def prepare(self, model, on_status=None):
        if model not in await self.list_models():
            raise ValueError("Finish downloading Qwen3.8 27B in First Shot to use AI Director.")
        item = models.director_file()
        folder = models.folder()
        path = folder / item["path"]
        signature = model, path, models.fingerprint(path, item)
        await asyncio.to_thread(models.verify, path, item, lambda _: None)
        if models.local_vision():
            projection = folder / models.PROJECTOR["path"]
            await asyncio.to_thread(models.verify, projection, models.PROJECTOR, lambda _: None)
            signature += (models.fingerprint(projection, models.PROJECTOR),)
        if models.inspect_file(folder, item)[0] != "verified":
            raise ValueError("The AI Director file changed. Verify it again.")
        try:
            if not self.alive() or self.signature != signature:
                self.stop()
                await self._launch(model, path)
                self.signature = signature
            await super().prepare(model, on_status)
        except BaseException:
            self.stop()
            raise

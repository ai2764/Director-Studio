"""Run the packaged ComfyUI on loopback with its own interpreter and private working files."""
import logging
import os
from pathlib import Path
import subprocess
import threading
import time
from urllib.request import build_opener, ProxyHandler

from app.portable_harness import reserve_loopback_port


class BundledComfy:
    def __init__(self, runtime, home):
        self.runtime = runtime
        self.home = home
        self.record = home / "comfy-address.txt"
        self.record.unlink(missing_ok=True)
        self.process = None
        self.done = threading.Event()
        self.address = f"http://127.0.0.1:{reserve_loopback_port()}"
        os.environ["DS_COMFY_BASE_URL"] = self.address

    def start(self, model_dir):
        from app.first_run.models import selected_uuid
        root = self.home / "ComfyUI"
        for name in ("input", "output", "temp", "user"):
            (root / name).mkdir(parents=True, exist_ok=True)
        model_dir.mkdir(parents=True, exist_ok=True)
        engine = self.runtime / "ComfyUI"
        cmd = [self.runtime / ("comfy-python/python.exe" if os.name == "nt" else "bin/comfy-python"), "-s", "-B", "-X", "utf8",
               engine / "main.py", "--listen", "127.0.0.1", "--port", self.address.rsplit(":", 1)[1],
               "--disable-auto-launch", "--offline", "--models-directory", model_dir,
               "--user-directory", root / "user", "--input-directory", root / "input",
               "--output-directory", root / "output", "--temp-directory", root]
        try:
            cmd.extend(["--cuda-device", selected_uuid()])
        except ValueError:
            cmd.append("--cpu")
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(("DS_", "PYTHON", "TELA_"))}
        env.update(PYTHONNOUSERSITE="1", HF_HUB_OFFLINE="1", TORCH_HOME=str(root / "torch"))
        with (self.home / "comfy.log").open("ab") as log:
            self.process = subprocess.Popen(cmd, cwd=engine, env=env, stdout=log,
                stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        client = build_opener(ProxyHandler({}))
        while not self.done.wait(.5):
            if self.process.poll() is not None:
                logging.error("ComfyUI stopped. See Library/comfy.log.")
                break
            try:
                with client.open(self.address + "/system_stats", timeout=2) as response:
                    if response.status == 200:
                        self.record.write_text(self.address, encoding="utf8")
                        os.environ["DS_BUNDLED_COMFY_READY"] = self.address
                        self.process.wait()
                        break
            except OSError:
                continue
        self._clear()

    def _clear(self):
        os.environ.pop("DS_BUNDLED_COMFY_READY", None)
        self.record.unlink(missing_ok=True)

    def stop(self):
        self.done.set()
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=10)
        self._clear()

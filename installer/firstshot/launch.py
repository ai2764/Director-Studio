"""Per-user Director Studio. Uses only the libraries beside this launcher."""
import argparse
import logging
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))
from app.portable_harness import start_managed_harness, reserve_loopback_port
from bundled_comfy import BundledComfy
from app.first_run.connections import Connections
from dotenv import dotenv_values


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--no-open", action="store_true")
    cli.add_argument("--port", type=int, default=0)
    cli.add_argument("--stop", action="store_true")
    args = cli.parse_args()
    original_env = os.environ.copy()
    home = Path(os.environ.get("DS_FIRST_HOME") or ROOT.parent / "Library").resolve()
    home.mkdir(exist_ok=True, parents=True)
    if args.stop:
        if (home / "address.txt").exists():
            (home / "stop.request").touch()
        return
    log = (home / "studio.log").open("a", encoding="utf8", buffering=1)
    sys.stdout = sys.stderr = log
    logging.basicConfig(level=logging.INFO, stream=log)
    if os.name == "posix":
        os.umask(0o077)
    lock = (home / "instance.lock").open("a+b")
    record = home / "address.txt"
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        if record.exists() and not args.no_open:
            webbrowser.open(record.read_text("utf8"))
        return
    (home / "stop.request").unlink(missing_ok=True)
    data = home / "data"
    data.mkdir(exist_ok=True)
    configured = os.getenv("DS_COMFY_BASE_URL") or dotenv_values(ROOT / "backend/.env").get("DS_COMFY_BASE_URL")
    services = Connections.load(data, configured)
    os.chdir(home)
    sock = socket.socket()
    sock.bind(("127.0.0.1", args.port))
    port = sock.getsockname()[1]
    endpoint = f"http://127.0.0.1:{reserve_loopback_port()}"
    llm = f"http://127.0.0.1:{reserve_loopback_port()}"
    while llm == endpoint:
        llm = f"http://127.0.0.1:{reserve_loopback_port()}"
    runtime = ROOT / "runtime"
    suffix = ".cmd" if os.name == "nt" else ""
    os.environ.setdefault("DS_COMFY_MCP_COMMAND", str(runtime / ("bin/comfy-mcp" + suffix)))
    os.environ.setdefault("DS_COMFY_MCP_COMFY_BIN", str(runtime / ("bin/comfy" + suffix)))
    os.environ.update(DS_DATA_DIR=str(data), DS_PORT=str(port), DS_HOST="127.0.0.1",
                      DS_FIRST_SHOT_LLM_ROOT=str(runtime), DS_LLM_PROVIDER="llama-swap",
                      DS_LLM_BASE_URL=llm + "/v1", DS_LLM_RUNTIME="llama-swap",
                      DS_LLM_API_KEY=secrets.token_hex(32), DS_VRAM_SHARED_GPU="true",
                      DS_H3_PROVIDER="tela", DS_VIDEO_CONTEXT_ENABLED="true",
                      DS_H3_TELA_BASE_URL=endpoint, DS_H3_TELA_MOTION_BASE_URL=endpoint,
                      DS_MANAGED_TELA_URL=endpoint, DS_TELA_RUNTIME=str(runtime / "tela"),
                      PATH=str(runtime / "ffmpeg/bin") + os.pathsep + os.environ["PATH"])
    os.environ.update(DS_FIRST_SHOT_EXTERNAL_MODEL=services.model, DS_FIRST_SHOT_TELA=str(services.tela),
                      DS_DIRECTOR_VISION_BASE_URL=services.vision, DS_DIRECTOR_VISION_MODEL=services.vision_model,
                      DS_FIRST_SHOT_EXTERNAL_COMFY=str(bool(services.comfy)))
    if services.llm:
        os.environ.update(DS_LLM_PROVIDER="openai-compatible", DS_LLM_RUNTIME="auto",
                          DS_LLM_BASE_URL=services.llm, DS_LLM_API_KEY="", DS_VRAM_SHARED_GPU="false")
    if services.comfy:
        os.environ.update(DS_COMFY_BASE_URL=services.comfy, DS_H3_PROVIDER="tela" if services.tela else "local")
    if not services.tela:
        os.environ.update(DS_H3_TELA_BASE_URL="", DS_H3_TELA_MOTION_BASE_URL="")
    if not os.getenv("TELA_MODELS") and (services.tela or not services.llm):
        import shutil
        # Managed downloads plus working room.
        required = 22_000_000_000 if not services.tela else 56_000_000_000 if services.llm else 76_000_000_000
        target = data / "models"
        if os.name == "nt" and shutil.disk_usage(home).free < required:
            import ctypes
            for drive in "DEFGHIJKLMNOPQRSTUVWXYZC":
                volume = drive + ":\\"
                if ctypes.windll.kernel32.GetDriveTypeW(volume) == 3 and shutil.disk_usage(volume).free >= required:
                    target = Path(volume) / "Director Studio" / "Models"
                    break
        os.environ["TELA_MODELS"] = str(target)
    location = data / "model-location.txt"
    if not location.exists() and os.getenv("TELA_MODELS"):
        location.write_text(os.environ["TELA_MODELS"], encoding="utf8")
    harness = start_managed_harness(ROOT, data)
    comfy = None
    try:
        # BundledComfy.start imports first_run.models, which initializes app.config.settings.
        # Publish the sidecar address and token before that first settings import.
        os.environ.update(DS_HARNESS_BASE_URL=harness.base_url, DS_HARNESS_INTERNAL_TOKEN=harness.token)
        if services.comfy:
            (home / "comfy-address.txt").write_text(services.comfy, encoding="utf8")
        else:
            comfy = BundledComfy(runtime, home)
            try:
                comfy.start(Path(location.read_text("utf8").strip()))
            except Exception:
                logging.exception("Bundled ComfyUI could not start. See Library/comfy.log.")
        import uvicorn
        from app.config import settings
        settings.first_shot_vision_key = services.vision_key or None
        if services.llm:
            settings.llm_api_key = services.key or None
        from app.main import app
        restart = threading.Event()
        app.state.connections = services
        app.state.restart = restart
        url = f"http://127.0.0.1:{port}/first-shot"
        record.write_text(url, encoding="utf8")
        server = uvicorn.Server(uvicorn.Config(app, access_log=False))
        def monitor():
            opened = False
            while not server.should_exit:
                if server.started and not opened:
                    opened = True
                    if not args.no_open:
                        webbrowser.open(url)
                if restart.is_set():
                    server.should_exit = True
                    return
                if (home / "stop.request").exists():
                    from app.first_run.api import busy
                    if not busy():
                        (home / "stop.request").unlink(missing_ok=True)
                        server.should_exit = True
                time.sleep(.5)
        threading.Thread(target=monitor, daemon=True).start()
        server.run(sockets=[sock])
    finally:
        if comfy:
            comfy.stop()
        elif services.comfy:
            (home / "comfy-address.txt").unlink(missing_ok=True)
        harness.stop()
        record.unlink(missing_ok=True)
    if restart.is_set():
        sock.close()
        lock.close()
        subprocess.Popen([sys.executable, "-I", "-X", "utf8", str(ROOT / "launch.py"),
                          "--port", str(port), "--no-open"], cwd=ROOT, env=original_env,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.exception("Director Studio startup failed")
        if os.name == "nt" and "--no-open" not in sys.argv:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, "Could not start. See Library/studio.log for details.", "Director Studio", 16)
        raise

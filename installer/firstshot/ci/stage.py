"""Stage the native one-click payload from checked inputs. No model downloads."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
SETUP = HERE.parent
BASE = SETUP.parent
REPO = BASE.parent
sys.path.insert(0, str(BASE))
import fetch
import notices

WIN = os.name == "nt"
PLATFORM = "windows-x64" if WIN else "linux-x86_64"
LOCK_PREFIX = "windows-" if WIN else ""
MANIFEST = json.loads((BASE / "manifest.json").read_text())
WORK = Path(os.environ["RUNNER_TEMP"]) / "one"
CACHE = WORK / "downloads"
APP = WORK / "bundle" / "Studio"
RT = APP / "runtime"
OUT = WORK / "artifacts"
NODE = Path(shutil.which("node")).parent
EXE = ".exe" if WIN else ""
PYTHON = "python.exe" if WIN else "bin/python3"
NATIVE = REPO / "native-out"


def run(*args, **kwargs):
    print("+", *args, flush=True)
    subprocess.run(list(map(str, args)), check=True, **kwargs)


def component(key, dest, variant=None):
    spec = MANIFEST[key][PLATFORM]
    fetch.install_component(spec, dest, cache=CACHE, variant=variant)
    shutil.rmtree(CACHE)


def python_env(name, lock):
    dest = RT / name
    component("python", dest)
    python = dest / PYTHON
    for f in dest.glob("**/EXTERNALLY-MANAGED"):
        f.unlink()
    def install(pkg, *args):
        run("uv", "pip", "install", "--python", python, "--no-cache", "--no-deps",
            "--require-hashes", "--only-binary", ":all:", "--link-mode", "copy", "-r",
            BASE / "locks" / (LOCK_PREFIX + pkg + ".txt"), *args)
    install(lock, "--system", "--break-system-packages",
            *(["--torch-backend", "cu128"] if name == "comfy-python" else []))
    if name == "python":
        install("comfy-tools", "--target", RT / "comfy-tools")
        run(python, "-I", "-B", "-c", "import fastapi, mcp.client.stdio, uvicorn, httpx, pydantic_settings")
        tools = {"comfy-mcp": "comfy_mcp.server", "comfy": "comfy_cli.__main__"}
        for tool, module in tools.items():
            code = f"import sys;from {module} import main;sys.argv[0]='{tool}';sys.exit(main())"
            if WIN:
                path = RT / "bin" / (tool + ".cmd")
                path.write_text('@echo off\nsetlocal\nset "PYTHONPATH=%~dp0..\\comfy-tools"\n'
                                f'"%~dp0..\\python\\python.exe" -s -B -c "{code}" %*\nexit /b %ERRORLEVEL%\n')
            else:
                path = RT / "bin" / tool
                path.write_text('#!/bin/sh\nset -eu\nR=$(cd "$(dirname "$0")/.." && pwd)\n'
                                f'PYTHONPATH="$R/comfy-tools" exec "$R/python/bin/python3" -s -B -c "{code}" "$@"\n')
                path.chmod(0o755)
    else:
        run(python, "-I", "-B", "-c", "import torch,cv2,aiohttp;assert torch.version.cuda == '12.8'")


def checkout(project, dest):
    metadata = WORK / "git" / dest.name
    metadata.parent.mkdir(exist_ok=True)
    run("git", "init", "-q", "--separate-git-dir", metadata, dest)
    run("git", "-C", dest, "fetch", "-q", "--depth=1", project["repo"], project["commit"])
    run("git", "-C", dest, "checkout", "-q", "--detach", project["commit"])
    (dest / ".git").unlink()


def stage():
    (RT / "bin").mkdir(parents=True)
    run(sys.executable, REPO / "scripts/stage_portable_harness.py", "--repo-root", REPO,
        "--destination", APP, "--target", PLATFORM)
    for folder in ("backend/app", "backend/workflows", "frontend/dist"):
        shutil.copytree(REPO / folder, APP / folder, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env"))
    for name in ("launch.py", "bundled_comfy.py"):
        shutil.copy2(SETUP / name, APP)
    component("llama_swap", RT / "llama-swap")
    run(RT / "llama-swap" / ("llama-swap" + EXE), "-version")
    component("ffmpeg", RT / "ffmpeg")
    run(RT / "ffmpeg/bin" / ("ffmpeg" + EXE), "-version")
    if WIN:
        component("llama_cpp", RT / "llama.cpp", "cu128")
        shutil.copy2(BASE / "windows/director-studio.ico", APP)
    engine = RT / "ComfyUI"
    checkout(MANIFEST["comfyui"], engine)
    for node in MANIFEST["custom_nodes"]:
        checkout(node, engine / "custom_nodes" / node["name"])
    shutil.copytree(REPO / "comfy_nodes/ds_nodes", engine / "custom_nodes/ds_nodes")
    for name in ("input", "output", "temp", "user", "models", "tests", "tests-unit"):
        if (engine / name).exists():
            shutil.rmtree(engine / name)
    python_env("python", "backend")
    python_env("comfy-python", "comfy-cu128")
    notices.write_all(APP, MANIFEST, node_bin=NODE, platform=PLATFORM)
    print("Free after staging:", shutil.disk_usage(WORK).free, flush=True)


def package():
    tela = NATIVE / "tela"
    binary = tela / "bin" / ("tela" + EXE)
    pin = fetch.sha256_of(binary)
    assert pin == (tela / "tela.sha256").read_text().strip()
    if WIN:
        import re
        runtime = REPO / "backend/app/first_run/runtime.py"
        text, count = re.subn(r'(?m)^BINARY = "[0-9a-f]{64}"$', f'BINARY = "{pin}"', runtime.read_text())
        assert count == 1
        runtime.write_text(text)
        cuda = RT / "comfy-python/Lib/site-packages/torch/lib"
        run(sys.executable, SETUP / "build.py", "--parts-only", "--base", APP, "--ffmpeg", RT / "ffmpeg",
            "--tela", tela, "--cuda-bin", cuda, "--output", WORK)
    else:
        binary.chmod(0o755)
        shutil.copytree(tela, RT / "tela")
        lib = RT / "lib"
        shutil.copytree(NATIVE / "lib", lib)
        with tarfile.open(NATIVE / "llama-linux.tar.gz") as archive:
            archive.extractall(RT / "llama.cpp", filter="data")
        site = next((RT / "comfy-python").glob("lib/python*/site-packages"))
        for name, sub in (("libcudart", "cuda_runtime"), ("libcublas", "cublas"), ("libcublasLt", "cublas")):
            src = site / "nvidia" / sub / "lib" / (name + ".so.12")
            assert src.is_file()
            (lib / src.name).symlink_to(os.path.relpath(src, lib))
        run(RT / "tela/bin/tela", "--help", stdout=subprocess.DEVNULL)
        for path in list(APP.rglob("__pycache__")):
            if path.is_dir():
                shutil.rmtree(path)
        for path in APP.rglob("*.pyc"):
            path.unlink()
        run("bash", SETUP / "linux/package.sh", APP.parent, OUT)
        run("bash", next(OUT.glob("*.sh")), "--verify-only")
    files = sorted(OUT.glob("DirectorStudio-*"))
    assert len(files) >= 3 and all(0 < p.stat().st_size < 2**31 for p in files)
    (OUT / "SHA256SUMS.txt").write_text("".join(fetch.sha256_of(p)+"  "+p.name+"\n" for p in files), newline="\n")
    print("Verified", [f.name for f in files])


if __name__ == "__main__":
    {"stage": stage, "package": package}[sys.argv[1]]()

"""Build the single-file Windows installer from staged runtimes."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import zipfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def build():
    cli = argparse.ArgumentParser()
    for arg in ("base", "ffmpeg", "tela", "cuda-bin", "output"):
        cli.add_argument("--" + arg, type=Path, required=True)
    cli.add_argument("--parts-only", action="store_true")
    args = cli.parse_args()
    base, out = args.base.resolve(), args.output.resolve()
    out.mkdir(exist_ok=True, parents=True)
    payload = out / "components.zip"
    # First Shot uses an existing INT8 checkpoint. Omit Tela's optional quantization tensors.
    omitted = {"assets/h3-act-scales.safetensors", "assets/h3-image-act-scales.safetensors"}
    manifest = [item for item in json.loads((args.tela / "MANIFEST.json").read_text("utf8"))
                if item["path"] not in omitted]
    for item in manifest:
        file = args.tela / item["path"]
        if not file.resolve().is_relative_to(args.tela.resolve()) or digest(file) != item["sha256"]:
            raise ValueError(file)
    tela_exe = args.tela / "bin/tela.exe"
    runtime = (REPO / "backend/app/first_run/runtime.py").read_text("utf8")
    if f'BINARY = "{digest(tela_exe)}"' not in runtime:
        raise ValueError("Tela build does not match the installed runtime pin")
    cuda = {
        "cublas64_12.dll": "9513540e4ec4c51ee9e7304138c2cc255c29a8c181f9e80c38efa25738becd99",
        "cublasLt64_12.dll": "b199d1ff892a81b7fd3d57ba1781549609b41500b36008fef326038393ad46c7",
        "cudart64_12.dll": "c2c9a9c22a9bcba90e261825968836787b331038047a26770cffb7a583c28344",
    }
    for dll, expected in cuda.items():
        source = args.cuda_bin / dll if dll == "cublas64_12.dll" else args.tela / "bin" / dll
        if digest(source) != expected:
            raise ValueError(f"Expected CUDA 12.8 runtime: {dll}")
    tela_manifest = out / "tela-manifest.json"
    tela_manifest.write_text(json.dumps(manifest, indent=2), encoding="utf8")
    for name, expected in {
        "llama.cpp/llama-server.exe": "7e236243c9b670c6a49410c03186fd575c57a0efe3fd8a21d8727503d571d5b6",
        "llama.cpp/ggml-cuda.dll": "e839574a72208d598c3c7e8bd19edfa1b8ab8fb523108f8853cad0df9e25cd6c",
        "llama-swap/llama-swap.exe": "81cca4f2d31bee9e792e404cc782d2c1b55e20540aa6761cebd5e06e6a823103",
    }.items():
        if digest(base / "runtime" / name) != expected:
            raise ValueError(f"Unexpected staged runtime: {name}")
    for exe in ("ffmpeg.exe", "ffprobe.exe"):
        subprocess.run([args.ffmpeg / "bin" / exe, "-version"], check=True, stdout=subprocess.DEVNULL)
    if b"libx264 " not in subprocess.check_output([args.ffmpeg / "bin/ffmpeg.exe", "-hide_banner", "-encoders"]):
        raise ValueError("FFmpeg requires libx264")
    compiler = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    picker = out / "ChooseFolder.exe"
    control = out / "Director Studio.exe"
    subprocess.run([compiler, "/nologo", "/target:winexe", "/platform:x64",
                    "/win32icon:" + str(base / "director-studio.ico"),
                    "/out:" + str(control), str(HERE / "Launcher.cs")], check=True)
    subprocess.run([compiler, "/nologo", "/target:exe", "/platform:x64",
                    "/out:" + str(picker), str(HERE / "ChooseFolder.cs")], check=True)
    files = {
        "runtime/bin/DirectorStudioLauncher.exe": control,
        "ChooseFolder.exe": picker,
        "launch.py": HERE / "launch.py",
        "bundled_comfy.py": HERE / "bundled_comfy.py",
        "runtime/tela/MANIFEST.json": tela_manifest,
        "runtime/llama.cpp/cublas64_12.dll": args.cuda_bin / "cublas64_12.dll",
        "runtime/bin/comfy-mcp.cmd": base / "runtime/bin/comfy-mcp.cmd",
        "runtime/bin/comfy.cmd": base / "runtime/bin/comfy.cmd",
        "director-studio.ico": base / "director-studio.ico",
        "runtime/ffmpeg/bin/ffmpeg.exe": args.ffmpeg / "bin/ffmpeg.exe",
        "runtime/ffmpeg/bin/ffprobe.exe": args.ffmpeg / "bin/ffprobe.exe",
        "runtime/ffmpeg/LICENSE.txt": args.ffmpeg / ("LICENSE.txt" if args.parts_only else "LICENSE"),
        "harness/package.json": REPO / "harness/package.json",
        "harness/package-lock.json": REPO / "harness/package-lock.json",
        "licenses/llama.cpp-LICENSE": base / "licenses/llama.cpp-LICENSE",
        "licenses/llama.cpp-LICENSE-jsonhpp": base / "licenses/llama.cpp-LICENSE-jsonhpp",
        "licenses/VENDOR-RUNTIMES.txt": base / "licenses/VENDOR-RUNTIMES.txt",
        "THIRD_PARTY_NOTICES.txt": base / "THIRD_PARTY_NOTICES.txt",
        "SOURCE_OFFER.txt": base / "SOURCE_OFFER.txt",
        "FirstShot.txt": HERE / "README.md",
    }
    for name, folder in {
        "runtime/python": base / "runtime/python",
        "runtime/node": base / "runtime/node",
        "runtime/comfy-tools": base / "runtime/comfy-tools",
        "runtime/comfy-python": base / "runtime/comfy-python",
        "runtime/ComfyUI": base / "runtime/ComfyUI",
        "runtime/tela": args.tela,
        "runtime/llama.cpp": base / "runtime/llama.cpp",
        "runtime/llama-swap": base / "runtime/llama-swap",
        "backend/app": REPO / "backend/app",
        "backend/workflows": REPO / "backend/workflows",
        "frontend/dist": REPO / "frontend/dist",
        "harness/dist": base / "harness/dist" if args.parts_only else REPO / "harness/dist",
        "harness/node_modules": base / "harness/node_modules" if args.parts_only else REPO / "harness/node_modules",
    }.items():
        if not folder.is_dir():
            raise FileNotFoundError(folder)
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            relative = path.relative_to(folder).as_posix()
            if name == "runtime/ComfyUI" and relative.split("/")[0] in {
                "input", "output", "temp", "user", "models", ".git", "tests", "tests-unit",
            }:
                continue
            if name == "runtime/comfy-python" and relative.startswith(("Lib/test/", "tests/")):
                continue
            # Partner API nodes are disabled by --offline. Skip their sample media.
            if name == "runtime/comfy-python" and "/templates/api_" in relative:
                continue
            # Both children use the same 12.8 runtime. llama-swap adds Tela's bin to PATH.
            if name == "runtime/llama.cpp" and relative in cuda:
                continue
            if name == "runtime/tela" and (relative == "MANIFEST.json" or relative in omitted):
                continue
            if path.suffix.lower() in {".gguf", ".safetensors", ".ckpt", ".pt", ".onnx", ".ggml", ".part"}:
                raise ValueError(f"Model files must be downloaded separately: {path}")
            if path.name == ".env" or path.is_symlink():
                raise ValueError(path)
            files[name + "/" + relative] = path
    for required in ("runtime/ComfyUI/main.py", "runtime/ComfyUI/LICENSE",
                     "runtime/comfy-python/python.exe", "runtime/comfy-python/Lib/site-packages/torch/lib/torch_cuda.dll"):
        if required not in files:
            raise FileNotFoundError(required)
    raw = sum(f.stat().st_size for f in files.values())
    # Setup restores these byte-identical CUDA files into PyTorch's private DLL directory.
    for dll in ("cublas64_12.dll", "cublasLt64_12.dll"):
        duplicate = files.pop("runtime/comfy-python/Lib/site-packages/torch/lib/" + dll)
        if digest(duplicate) != cuda[dll]:
            raise ValueError(f"PyTorch needs a different CUDA library: {dll}")
    with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=5) as archive:
        for name, path in files.items():
            archive.write(path, name)
    if not args.parts_only and payload.stat().st_size >= 2**32 - 1024**2:
        raise ValueError("Payload too large for a single Windows executable.")
    code = (HERE / "Setup.cs").read_text("utf8").replace("PAYLOAD_SIZE", str(payload.stat().st_size)+"L")
    code = code.replace("RAW_SIZE", str(raw)+"L").replace("PAYLOAD_HASH", digest(payload))
    (out / "Setup.cs").write_text(code, encoding="utf-8-sig")
    if args.parts_only:
        from github_windows import build as split
        split(payload, out / "Setup.cs", files["director-studio.ico"], out / "artifacts")
        return
    launcher = out / "Loader.exe"
    subprocess.run([compiler, "/nologo", "/target:winexe",
                    "/platform:x64", "/r:System.IO.Compression.dll",
                    "/r:System.IO.Compression.FileSystem.dll", "/out:" + str(launcher),
                    "/win32icon:" + str(files["director-studio.ico"]), str(out/"Setup.cs")], check=True)
    setup = out / "DirectorStudio-Setup-3.8.3.exe"
    with setup.open("wb") as dest:
        for file in (launcher, payload):
            with file.open("rb") as src:
                shutil.copyfileobj(src, dest)
    (out / "SHA256SUMS.txt").write_text(digest(setup)+"  "+setup.name+"\n")
    print(len(files), raw, setup, setup.stat().st_size)


if __name__ == "__main__":
    build()

"""Compile Tela and run CPU tests on GitHub-hosted builders without a GPU."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
sys.path.insert(0, str(BASE))
import fetch

WIN = os.name == "nt"
ARCH = "windows-x86_64" if WIN else "linux-x86_64"
ROOT = Path(os.environ["RUNNER_TEMP"]) / "ds"
SDK = ROOT / "cuda"
SRC = ROOT / "tela"
OBJ = ROOT / "obj"
DEST = Path("native-out").resolve()
REVISION = "694a37177a438eb73c9f37e80482044a69e4a517"


def run(*args, **kwargs):
    subprocess.run(list(map(str, args)), check=True, **kwargs)


def build():
    ROOT.mkdir(parents=True, exist_ok=True)
    run("git", "init", "-q", SRC)
    run("git", "-C", SRC, "fetch", "-q", "--depth=1", "https://github.com/sfumato-ai/tela.git", REVISION)
    run("git", "-C", SRC, "-c", "core.autocrlf=false", "checkout", "--detach", REVISION)
    run("git", "-C", SRC, "apply", HERE / "tela-motion.patch")
    for item in json.loads((HERE / "cuda.json").read_text())[ARCH]:
        url = "https://developer.download.nvidia.com/compute/cuda/redist/" + item["relative_path"]
        archive = fetch.cached_download(url, item["sha256"], cache=ROOT / "downloads")
        fetch.extract(archive, SDK, strip_components=1, exclude=["lib/libcublas*.a"])
        archive.unlink()
    compiler = SDK / "bin" / ("nvcc.exe" if WIN else "nvcc")
    os.environ["CUDA_PATH"] = str(SDK)
    os.environ["PATH"] = str(SDK / "bin") + os.pathsep + os.environ["PATH"]
    flags = ["-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_CUDA_ARCHITECTURES=86;89;120",
             "-DCMAKE_CUDA_COMPILER=" + compiler.as_posix(), "-DCUDAToolkit_ROOT=" + SDK.as_posix()]
    if not WIN:
        (SDK / "lib64").symlink_to("lib")
        gcc = ROOT / "gcc"
        cxx = gcc / "bin/x86_64-conda-linux-gnu-g++"
        flags += [f"-DCMAKE_CXX_COMPILER={cxx}", f"-DCMAKE_CUDA_HOST_COMPILER={cxx}", "-DCMAKE_SKIP_RPATH=ON"]
        os.environ["LD_LIBRARY_PATH"] = f"{SDK}/lib:{gcc}/lib"
    run(compiler, "--version")
    run("cmake", "-G", "Ninja", "-S", SRC / "native", "-B", OBJ, *flags, "-DH3_TESTS=ON")
    run("cmake", "--build", OBJ, "--parallel", "3", "--target", "h3-cli",
        "test_engine_motion_context", "test_engine_serve", "test_engine_pack")
    run("ctest", "--test-dir", OBJ, "--output-on-failure", "--no-tests=error",
        "-R", "^engine_(motion_context|serve|pack)$")
    tela = DEST / "tela"
    binaries = tela / "bin"
    binaries.mkdir(parents=True)
    exe = "tela.exe" if WIN else "tela"
    shutil.copy2(OBJ / exe, binaries / exe)
    shutil.copytree(SRC / "native/presets", tela / "presets")
    shutil.copytree(SRC / "native/assets/qwen2-tokenizer", tela / "assets/qwen2-tokenizer")
    shutil.copy2(SRC / "LICENSE", tela)
    licenses = tela / "licenses"
    licenses.mkdir()
    for name in ("cutlass/LICENSE.txt", "nlohmann/LICENSE.MIT", "ffmpeg_gazer/LICENSE.LGPL-2.1"):
        shutil.copy2(SRC / "native/third_party" / name, licenses / name.replace("/", "-"))
    shutil.copy2(SDK / "LICENSE", licenses / "NVIDIA-CUDA-LICENSE.txt")
    (tela / "THIRD_PARTY_NOTICES.txt").write_text(
        "Tela v0.4.27 by Sfumato AI. Modified for H3 Motion Context and local server integration. "
        "See installer/firstshot/ci/tela-motion.patch for all modifications. The Sfumato Source-Available "
        "Community License in LICENSE applies, including its commercial licensing conditions. "
        "NVIDIA CUDA 12.8, CUTLASS and nlohmann notices are in licenses/. Model weights are separate.\n")
    if WIN:
        for name in ("cublasLt64_12.dll", "cudart64_12.dll"):
            shutil.copy2(SDK / "bin" / name, binaries)
        crt = Path(os.environ["VCToolsRedistDir"]) / "x64/Microsoft.VC143.CRT"
        for name in ("msvcp140.dll", "msvcp140_atomic_wait.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
            shutil.copy2(crt / name, binaries)
    else:
        lib = DEST / "lib"
        lib.mkdir()
        for name in ("libgcc_s.so.1", "libstdc++.so.6"):
            shutil.copy2(gcc / "lib" / name, lib)
        shutil.copytree(gcc / "share/licenses", lib / "licenses")
        run("patchelf", "--set-rpath", "$ORIGIN/../../lib", binaries / exe)
    run(binaries / exe, "--help", stdout=subprocess.DEVNULL)
    (tela / "tela.sha256").write_text(fetch.sha256_of(binaries / exe) + "\n")
    manifest = [{"path": p.relative_to(tela).as_posix(), "bytes": p.stat().st_size,
                 "sha256": fetch.sha256_of(p)} for p in sorted(tela.rglob("*")) if p.is_file()]
    (tela / "MANIFEST.json").write_text(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    build()


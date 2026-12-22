#!/usr/bin/env bash
set -euo pipefail
export ROOT="$RUNNER_TEMP/llama-build"
mkdir -p "$ROOT/cuda"
PYTHONPATH=installer python - <<'PY'
from pathlib import Path
import os, json, fetch
root=Path(os.environ["ROOT"])
for item in json.loads(Path("installer/firstshot/ci/cuda.json").read_text())["linux-x86_64"]:
    p=fetch.cached_download("https://developer.download.nvidia.com/compute/cuda/redist/"+item["relative_path"],item["sha256"],cache=root)
    fetch.extract(p,root/"cuda",strip_components=1,exclude=["lib/libcublas*.a"])
    p.unlink()
archive=fetch.cached_download("https://github.com/ggml-org/llama.cpp/archive/refs/tags/b11429.tar.gz",
    "0487b2e58d0f87c50def234ebda5dd8c1ab6c7afbc440ebef0080203110db6d7",cache=root)
fetch.extract(archive,root/"src",strip_components=1)
PY
ln -s lib "$ROOT/cuda/lib64"
export PATH="$ROOT/cuda/bin:$PATH"
export LD_LIBRARY_PATH="$ROOT/cuda/lib"
cmake -S "$ROOT/src" -B "$ROOT/obj" -G Ninja \
 -DCMAKE_CUDA_COMPILER="$ROOT/cuda/bin/nvcc" -DCUDAToolkit_ROOT="$ROOT/cuda" \
 -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_ARCHITECTURES='86-real;89-real;120-real' \
 -DGGML_NATIVE=OFF -DGGML_CUDA=ON -DGGML_CUDA_FA_ALL_QUANTS=OFF \
 -DGGML_CUDA_COMPRESSION_MODE=size -DGGML_CCACHE=OFF -DLLAMA_BUILD_TESTS=OFF \
 -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF \
 -DLLAMA_OPENSSL=OFF -DCMAKE_SKIP_RPATH=ON
cmake --build "$ROOT/obj" --target llama-server --parallel 3
cp "$ROOT/src/LICENSE" "$ROOT/obj/bin/"
test -x "$ROOT/obj/bin/llama-server"
test -s "$ROOT/obj/bin/libggml-cuda.so"
tar czf llama-linux.tar.gz -C "$ROOT/obj/bin" .


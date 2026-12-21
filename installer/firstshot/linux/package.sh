#!/usr/bin/env bash
# Run from a Linux filesystem with a staged model-free Studio/ tree.
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
dir=$(realpath "$1")
mkdir -p "$2"
out=$(realpath "$2")
cd "$dir"
test -x Studio/runtime/llama.cpp/llama-server
test -x Studio/runtime/tela/bin/tela
test -x Studio/runtime/python/bin/python3
cp "$src"/{launch.sh,stop.sh} .
cp "$src"/../README-Linux.md README.md
cp "$src"/bin/comfy-python Studio/runtime/bin/
chmod 700 launch.sh stop.sh Studio/runtime/bin/*
python3 - <<'PY'
import os
from pathlib import Path
root=Path.cwd()
for base, dirs, files in os.walk("Studio"):
    for name in dirs+files:
        p=Path(base)/name
        if p.is_symlink():
            if os.readlink(p).startswith('/') or not p.resolve().is_relative_to(root) or not p.exists():
                raise ValueError(p)
        if name in {".env",".git","__pycache__","services.json","address.txt","instance.lock"} or p.suffix.lower() in {".safetensors",".pt",".ckpt",".part",".gguf",".ggml",".onnx",".db",".log",".pyc"}:
            raise ValueError(p)
PY
name=DirectorStudio-3.8.7-linux-x86_64
if command -v pigz >/dev/null; then compressor=(pigz -p 6 -1);else compressor=(gzip -1);fi
tmp=$(mktemp -d "$out/.build.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
tar --owner=0 --group=0 --mode='u+rwX,go-rwx' --numeric-owner -cf - README.md launch.sh stop.sh Studio | "${compressor[@]}" | split --numeric-suffixes=1 -a 2 -b 1900M - "$tmp/$name.part"
cd "$tmp"
sha256sum "$name".part* > manifest
script=DirectorStudio-Setup-3.8.7-linux-x86_64.sh
sed -e '/^PART_HASHES$/r manifest' -e '/^PART_HASHES$/d' "$src/setup.sh.in" > "$script"
chmod 755 "$script"
bash -n "$script"
mv "$script" "$name".part* "$out/"

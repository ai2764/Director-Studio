"""Verified, resumable model installation. Never overwrite an existing user model."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

import httpx

from ..config import settings

CATALOG = json.loads(Path(__file__).with_name("models.json").read_text("utf8"))
IMAGE_CATALOG = json.loads(Path(__file__).with_name("qwen-image.json").read_text("utf8"))
DIRECTOR = "qwen3.8-27b"
_catalog = json.loads(Path(__file__).with_name("director-quants.json").read_text("utf8"))
QUANTS = _catalog["variants"]
DEFAULT_QUANT = _catalog["default"]

PROJECTOR = {
    "path": "llm/mmproj-Qwen3.8-27B-Q8_0.gguf",
    "bytes": 629247008,
    "sha256": "2e968a6af97ce35d8971890b257b9b7edabf20ad91450501fa53162a19ee33eb",
    "url": "https://huggingface.co/ggml-org/Qwen3.8-27B-GGUF/resolve/71bc7b627595dc8a91039addd9c791ae548d6747/mmproj-Qwen3.8-27B-Q8_0.gguf",
}


def local_vision():
    return managed_director() and not settings.director_vision_base_url


def managed_director():
    return bool(settings.first_shot_llm_root and not settings.first_shot_external_model)


def director_file():
    return QUANTS[preferences().get("quantization", DEFAULT_QUANT)]


def required_files(quantization=None):
    files = list(CATALOG) if settings.first_shot_tela else []
    if managed_director():
        files.append(QUANTS[quantization] if quantization else director_file())
        if local_vision():
            files.append(PROJECTOR)
    return files


STOP = threading.Event()
state = dict(phase="ready", error=None, done=0)
_verified = {}
_invalid = {}
RESERVE = 2_000_000_000


def reset():
    state.update(phase="ready", error=None, done=0, checks=[], intent="setup", target=None,
                 active=None, work_bytes=sum(f["bytes"] for f in required_files()), result=None)


def _options():
    path = settings.data_dir / "first-shot-options.json"
    try:
        data = json.loads(path.read_text("utf8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    return data


def preferences():
    data = _options()
    result = dict(memory="shared" if data.get("memory") == "shared" else "auto",
                  source="mirror" if data.get("source") == "mirror" else "huggingface")
    if settings.first_shot_llm_root:
        result["director"] = director_model()
    if managed_director():
        quant = data.get("quantization")
        result["quantization"] = quant if isinstance(quant, str) and quant in QUANTS else DEFAULT_QUANT
    return result


def director_model():
    return settings.first_shot_external_model or (DIRECTOR if settings.first_shot_llm_root else "")


def configure(memory, source, director=None, quantization=None):
    if director is not None and director != DIRECTOR:
        raise ValueError("Unknown AI Director model. Qwen3.8 27B is required.")
    if quantization is not None and (not managed_director() or quantization not in QUANTS):
        raise ValueError("Select a supported local Qwen3.8 27B quantization.")
    options = dict(memory=memory, source=source)
    # Keep the local choice when changing download settings or using an external LLM.
    quant = quantization if quantization is not None else _options().get("quantization")
    if isinstance(quant, str) and quant in QUANTS:
        options["quantization"] = quant
    path = settings.data_dir / "first-shot-options.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(options), encoding="utf8")
    temp.replace(path)
    reset()


class Paused(Exception):
    pass


# Allow for small driver reservations on 8 GiB boards (e.g. 8188 MiB).
MIN_TOTAL_MIB = 8000
MIN_FREE_MIB = 6800
ARCHITECTURES = {"8.6", "8.9", "12.0"}
MIN_DRIVER = 570


@dataclass(frozen=True)
class Device:
    uuid: str
    name: str
    total: int
    free: int
    driver: int
    capability: str

    @property
    def error(self):
        if self.capability not in ARCHITECTURES:
            return "Use an NVIDIA RTX 30, 40 or 50 series GPU with at least 8 GB of VRAM."
        if self.total < MIN_TOTAL_MIB:
            return "At least 8 GB of dedicated GPU memory is required."
        if self.driver < MIN_DRIVER:
            return "Update your NVIDIA driver to version 570 or newer, then check again."
        return None

    @property
    def low_vram(self):
        return self.total < 12000


_device: Device | None = None
_device_lock = threading.Lock()


def select_device(output):
    devices = []
    for row in csv.reader(output.splitlines(), skipinitialspace=True):
        try:
            uuid, name, total, free, driver, cap = (field.strip() for field in row)
            if uuid.startswith("GPU-"):
                devices.append(Device(uuid, name, int(total), int(free), int(driver.split(".")[0]), cap))
        except ValueError:
            continue
    # Prefer a ready card over a larger one already occupied by another workload.
    return max(devices, key=lambda d: (not d.error, d.capability in ARCHITECTURES,
                                       d.free >= MIN_FREE_MIB, d.free, d.total), default=None)


def gpu():
    global _device
    with _device_lock:
        if _device is not None:
            return _device
        try:
            output = subprocess.check_output([
                "nvidia-smi", "--query-gpu=uuid,name,memory.total,memory.free,driver_version,compute_cap",
                "--format=csv,noheader,nounits",
            ], text=True, timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return None
        device = select_device(output)
        # Pin both services to one physical GPU for the lifetime of this Studio.
        if device and not device.error:
            _device = device
        return device


def selected_uuid():
    device = gpu()
    if not device or device.error:
        raise ValueError("No compatible NVIDIA GPU. Check First Shot setup.")
    return device.uuid


def low_vram():
    device = gpu()
    return bool(device and device.low_vram)


def folder():
    config = settings.data_dir / "model-location.txt"
    if config.exists():
        return Path(config.read_text("utf8"))
    return Path(os.getenv("TELA_MODELS") or settings.data_dir / "models")


def choose(value):
    path = Path(value).expanduser()
    if not path.is_absolute() or path.anchor.startswith("\\\\") or not path.is_dir():
        raise ValueError("Select an existing local folder.")
    path = path.resolve()
    config = settings.data_dir / "model-location.txt"
    config.write_text(str(path), encoding="utf8")
    reset()


def fingerprint(path, item):
    info = path.stat()
    return info.st_size, info.st_mtime_ns, info.st_ino, item["sha256"]


def inspect_file(root, item):
    dest = root / item["path"]
    part = dest.with_suffix(".part")
    size = item["bytes"]
    try:
        if not dest.resolve().is_relative_to(root.resolve()) or dest.is_symlink() or part.is_symlink():
            return "conflict", size
        if dest.exists():
            key = fingerprint(dest, item)
            if not dest.is_file() or key[0] != size or _invalid.get(dest) == key:
                return "conflict", size
            return ("verified" if _verified.get(dest) == key else "found"), 0
        if part.exists():
            if not part.is_file() or part.stat().st_nlink != 1 or part.stat().st_size > size:
                return "conflict", size
            return "partial", size - part.stat().st_size
    except (OSError, RuntimeError):
        return "conflict", size
    return "missing", size


def status():
    if not settings.first_shot_tela and settings.first_shot_external_model:
        return dict(state, gpu="", supported=True, low_vram=False, vram_mib=None, folder="",
                    files=[], total=0, missing=0, free=0, **preferences())
    root = folder()
    options = preferences()
    files, remaining, free = inventory(root, required_files(options.get("quantization")))
    device = gpu()
    name = device.name if device else "GPU not detected"
    error = device.error if device else "Check your NVIDIA driver and restart Studio. Setup could not detect a GPU."
    ok = not error
    result = dict(state, gpu=name, supported=ok, low_vram=ok and device.low_vram,
                  vram_mib=device.total if device else None, folder=str(root),
                  files=files, total=sum(f["bytes"] for f in files),
                  missing=remaining, free=free, **options)
    if managed_director():
        result["quantizations"] = [
            {"id": k, "bytes": v["bytes"], "default": k == DEFAULT_QUANT,
             "experimental": v.get("experimental", False)}
            for k, v in QUANTS.items()
        ]
    conflict = next((f for f in files if f["condition"] == "conflict"), None)
    if not ok:
        result.update(phase="blocked", error=error)
    elif result["phase"] == "ready":
        if conflict:
            result.update(phase="blocked", error=f"Check {conflict['path']} and its .part file. Move the conflicting file or choose another folder. Your files were kept.")
        elif free < remaining + RESERVE:
            result.update(phase="blocked", error="Choose a drive with enough space for the download and 2 GB of working room.")
    return result


def plan(data, intent, target):
    if not data["supported"]:
        raise ValueError(data["error"])
    files = data["files"]
    if intent == "single":
        files = [f for f in files if f["path"] == target]
    elif target:
        raise ValueError("Choose a single file or the entire set.")
    if intent == "verify":
        files = [f for f in files if f["present"]]
    if not files and intent == "setup" and not required_files():
        return []
    if not files:
        raise ValueError("No matching files in this folder.")
    for item in files:
        if item["condition"] == "conflict":
            raise ValueError(f"Check {item['path']} or choose another folder. Existing files are never replaced.")
    if intent != "verify" and sum(f["left"] for f in files) + RESERVE > data["free"]:
        raise ValueError("Choose a drive with more free space.")
    return files


def check_stop():
    if STOP.is_set():
        raise Paused


def verify(path, item, progress):
    key = fingerprint(path, item)
    if _verified.get(path) == key:
        progress(key[0])
        return
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(4 * 1024 * 1024):
            check_stop()
            digest.update(block)
            progress(stream.tell())
    if key != fingerprint(path, item):
        raise ValueError("The file changed during verification. Check your model folder and try again.")
    if key[0] != item["bytes"] or digest.hexdigest() != item["sha256"]:
        _invalid[path] = key
        raise ValueError(f"Incorrect checksum for {path.name}. Select a fresh folder or replace the file.")
    _invalid.pop(path, None)
    _verified[path] = key


def fetch(client, dest, item, progress):
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(".part")
    size = item["bytes"]
    if part.is_symlink() or (part.exists() and (not part.is_file() or part.stat().st_nlink != 1)):
        raise ValueError("Select a folder without linked partial downloads.")
    offset = part.stat().st_size if part.is_file() else 0
    if offset < size:
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        with client.stream("GET", item["url"], headers=headers) as res:
            res.raise_for_status()
            if res.status_code == 206:
                if not res.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                    raise ValueError("Download range mismatch. Retry the download.")
            elif res.status_code == 200:
                offset = 0
            else:
                raise ValueError("Unexpected download response.")
            with part.open("ab" if offset else "wb") as out:
                for chunk in res.iter_bytes(1024 * 1024):
                    check_stop()
                    if out.tell() + len(chunk) > size:
                        raise ValueError("Download exceeds the expected file size.")
                    out.write(chunk)
                    progress(out.tell())
    if part.stat().st_size < size:
        raise ValueError("Incomplete download. Resume to finish.")
    progress(size)
    try:
        verify(part, item, lambda n: None)
    except ValueError:
        _invalid.pop(part, None)
        part.unlink(missing_ok=True)
        raise
    if dest.exists():
        raise ValueError("A model appeared during download. Check the folder before continuing.")
    part.rename(dest)
    _verified[dest] = _verified.pop(part)


def prepare(files, intent, source, report=None):
    if report is None:
        report = state
    base = 0
    root = folder()
    with httpx.Client(follow_redirects=True, timeout=60) as client:
        for item in files:
            check_stop()
            report["active"] = item["path"]
            report["done"] = base + item["bytes"] - item["left"] if not item["present"] else base
            path = root / item["path"]
            if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
                raise ValueError("Model file outside the selected folder.")
            def progress(n):
                report["done"] = base + n
                if n == item["bytes"]:
                    report["phase"] = "checking"
            if path.exists():
                report["phase"] = "checking"
                verify(path, item, progress)
            else:
                if intent == "verify" or item["present"]:
                    raise ValueError("A file was moved during verification. Scan the folder again.")
                if source == "mirror":
                    item = dict(item, url=item["url"].replace("https://huggingface.co/", "https://hf-mirror.com/", 1))
                report["phase"] = "downloading"
                fetch(client, path, item, progress)
            base += item["bytes"]
            report["done"] = base
    check_stop()


def authorized():
    root = folder()
    return settings.first_shot_tela and (settings.data_dir / "first-shot-consent").exists() and all(
        inspect_file(root, item)[0] in ("found", "verified") for item in required_files()
    )


def inventory(root, items):
    files = []
    for item in items:
        condition, left = inspect_file(root, item)
        files.append(dict(item, present=condition in ("found", "verified"), condition=condition, left=left))
    try:
        drive = next((p for p in (root, *root.parents) if p.exists()), None)
        free = shutil.disk_usage(drive).free if drive else 0
    except OSError:
        free = 0
    return files, sum(f["left"] for f in files), free


def image_status(kind):
    root = folder()
    files, missing, free = inventory(root, [f for f in IMAGE_CATALOG if kind in f["kinds"]])
    cache = settings.data_dir / "image-verification.json"
    try:
        saved = json.loads(cache.read_text("utf8"))
        for item in files:
            path = root / item["path"]
            if item["condition"] != "found":
                continue
            key = fingerprint(path, item)
            if saved.get(str(path)) == list(key):
                _verified[path] = key
                item["condition"] = "verified"
    except (OSError, ValueError, AttributeError):
        pass
    data = dict(files=files, folder=str(root), missing=missing, free=free, supported=True,
                ready=all(f["condition"] == "verified" for f in files), source=preferences()["source"])
    try:
        plan(data, "prepare" if any(not f["present"] for f in files) else "verify", None)
    except ValueError as exc:
        data["blocked"] = str(exc)
    return data


def save_image_checks():
    root = folder()
    cache = settings.data_dir / "image-verification.json"
    try:
        saved = json.loads(cache.read_text("utf8"))
        if not isinstance(saved, dict):
            saved = {}
    except (OSError, ValueError):
        saved = {}
    for item in IMAGE_CATALOG:
        path = root / item["path"]
        if path in _verified:
            saved[str(path)] = _verified[path]
    cache.write_text(json.dumps(saved), encoding="utf8")

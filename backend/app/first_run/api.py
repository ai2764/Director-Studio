"""Installed-only onboarding API."""
import asyncio
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from ..api.first_shot import CAST, first_project_status, shoot
from ..config import settings
from ..core.vram import get_orchestrator
from . import models, runtime
from .connections import Connections, candidate, test_chat, test_vision, test_comfy, probe


def local(request: Request):
    if request.client.host != "127.0.0.1" or request.headers.get("host") != f"127.0.0.1:{settings.port}":
        raise HTTPException(403)
    if request.method == "POST" and request.headers.get("x-ds-setup") != "1":
        raise HTTPException(403)


router = APIRouter(prefix="/api/first-shot", dependencies=[Depends(local)])
_task = None
_started = None
_checked_director = None


@router.get("/status")
def status(request: Request):
    services = getattr(request.app.state, "connections", Connections())
    data = models.status()
    return {**data, **first_project_status(), "required": data["missing"] + models.RESERVE if data["files"] else 0,
            "platform": "Windows" if os.name == "nt" else "Linux", "services": services.public(), "instance": os.getpid(),
            "comfy_url": services.comfy or os.getenv("DS_BUNDLED_COMFY_READY"),
            "elapsed": int(time.monotonic() - _started) if _started else 0}


@router.get("/image")
def image(actor: Literal["Tao", "Mia"]):
    return FileResponse(CAST[actor])


@router.get("/license")
def license_text():
    return FileResponse(runtime.root() / "LICENSE", media_type="text/plain")


def busy(*, wait_for_tela=False):
    shots = first_project_status()["shots"]
    if settings.first_shot_llm_root:
        owner = get_orchestrator().owner
        if owner in ("llm", "comfy") or (owner == "tela" and not wait_for_tela):
            return True
    return (_task and not _task.done()) or any(
        item["status"] in ("queued", "uploading", "running") for item in shots
    )


_picker_lock = asyncio.Lock()
_connecting = asyncio.Lock()


@router.post("/services")
async def save_services(request: Request, llm: str = Form(""), model: str = Form(""),
                        key: str = Form(""), keep_key: bool = Form(False), comfy: str = Form(""),
                        vision: str = Form(""), vision_model: str = Form(""), vision_key: str = Form(""),
                        keep_vision_key: bool = Form(False), tela: bool = Form(True)):
    app = request.app.state
    if not hasattr(app, "restart"):
        raise HTTPException(409, "Open Setup from the Studio launcher.")
    if _connecting.locked() or app.restart.is_set() or busy():
        raise HTTPException(409, "Finish the current task first.")
    async with _connecting:
        try:
            services = candidate(app.connections, llm, model, key, keep_key, comfy, vision,
                                 vision_model, vision_key, keep_vision_key, tela)
            if services.comfy and services.comfy == os.getenv("DS_BUNDLED_COMFY_READY"):
                raise ValueError("Choose managed video to use this installation’s ComfyUI.")
            checks = await services.validate()
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        orch = get_orchestrator()
        if busy() or orch.owner or await orch.generation_reservations():
            raise HTTPException(409, "Finish the current task before changing services.")
        if services == app.connections:
            return {"restart": False, "checks": checks}
        try:
            services.save(settings.data_dir)
        except Exception:
            raise HTTPException(500, "Unable to save service settings for this user.") from None
        app.restart.set()
        return {"restart": True, "checks": checks}



@router.post("/browse")
async def browse():
    if busy() or _picker_lock.locked():
        raise HTTPException(409, "Finish the current action first.")
    async with _picker_lock:
        try:
            picker = ([runtime.root().parents[1] / "ChooseFolder.exe"] if os.name == "nt" else
                      ["zenity", "--file-selection", "--directory", "--title=Select the models folder"])
            result = await asyncio.to_thread(
                subprocess.run, picker,
                capture_output=True, encoding="utf8", check=True, timeout=300,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(400, "Could not open the folder picker. Paste the folder path instead.") from exc
        return {"folder": result.stdout.rstrip("\r\n")}


async def release_director():
    if settings.first_shot_llm_root:
        orch = get_orchestrator()
        async with orch.llm_session(release_on_exit=True):
            pass


@router.post("/folder")
async def folder(request: Request, folder: str = Form(...)):
    if busy():
        raise HTTPException(409, "Wait for setup to finish.")
    old = models.folder()
    await release_director()
    if busy() or _connecting.locked():
        raise HTTPException(409, "Finish the current task first.")
    try:
        models.choose(folder)
    except (OSError, ValueError) as exc:
        raise HTTPException(400, "Choose an existing local model folder.") from exc
    restart = getattr(request.app.state, "restart", None)
    if old != models.folder() and not settings.first_shot_external_comfy and restart is not None:
        restart.set()
        return {"ok": True, "restart": True}
    return {"ok": True}


@router.post("/options")
async def options(memory: Literal["auto", "shared"] = Form(...),
                  source: Literal["huggingface", "mirror"] = Form(...),
                  director: Literal["qwen3.8-27b"] | None = Form(None),
                  quantization: str | None = Form(None)):
    if _connecting.locked() or busy():
        raise HTTPException(409, "Wait for setup to finish.")
    if quantization is not None:
        if not models.managed_director() or quantization not in models.QUANTS:
            raise HTTPException(422, "Select a supported local Qwen3.8 27B quantization.")
        if quantization != models.preferences()["quantization"]:
            orch = get_orchestrator()
            async with _connecting:
                if await orch.generation_reservations() or busy():
                    raise HTTPException(409, "Finish the current task before switching models.")
                # Same model ID, different weights. Release before saving so a failed
                # unload leaves the old selection intact.
                try:
                    await release_director()
                except Exception as exc:
                    raise HTTPException(503, "Could not unload AI Director. Restart Studio and retry.") from exc
    models.configure(memory, source, director, quantization)
    return {"ok": True}


@router.post("/director-test")
async def director_test():
    model = models.director_model()
    if not model or not settings.first_shot_llm_root:
        raise HTTPException(400, "The installed AI Director runtime is unavailable.")
    # The result can become playable just before Tela exits. Let llm_session
    # queue behind cleanup, while still rejecting a render in progress.
    if busy(wait_for_tela=True):
        raise HTTPException(409, "Wait for the current task to finish.")
    models.STOP.clear()
    orch = get_orchestrator()
    try:
        async with orch.llm_session(release_on_exit=False):
            await orch.ensure_llm_ready()
            text = await orch.provider.client.generate(
                model, "Describe a camera move for Tao and Mia in a cafe in one short English sentence.",
                options={"max_tokens": 80, "temperature": 0},
            )
            if not text.strip():
                raise ValueError("Empty model response.")
            return {"model": model, "reply": text.strip()}
    except Exception as exc:
        if settings.first_shot_external_model:
            raise HTTPException(503, "Check the existing Director API, key and model ID.") from None
        logging.exception("AI Director test failed")
        raise HTTPException(503, "Check the AI Director file and available GPU memory. See Library/studio.log.") from exc


@router.post("/pause")
async def pause():
    if models.state["phase"] in ("checking", "downloading"):
        models.STOP.set()
    return {"ok": True}


@router.post("/played")
async def played(id: str = Form(...)):
    if not any(s["id"] == id and s["url"] for s in first_project_status()["shots"]):
        raise HTTPException(409)
    (settings.data_dir / "first-played").write_text(id)
    return {"ok": True}


async def check_director():
    # Probe the same llama-swap lifecycle as Full Studio once per setup.
    # The sample has a fixed prompt, so a one-token warmup is enough.
    if not settings.first_shot_llm_root:
        return
    if settings.first_shot_external_model:
        models.state["phase"] = "director"
        try:
            await test_chat(get_orchestrator().provider.client, models.director_model())
        except Exception:
            raise ValueError("Cannot reach AI Director. Check Existing services.") from None
        return
    model = models.director_file()
    path = models.folder() / model["path"]
    key = (path, models.fingerprint(path, model))
    global _checked_director
    if key == _checked_director:
        return
    models.state["phase"] = "director"
    orch = get_orchestrator()
    try:
        async with orch.llm_session(release_on_exit=True):
            await orch.ensure_llm_ready()
    except Exception as exc:
        raise ValueError("AI Director could not start. Close other GPU apps and try again. See Library/studio.log.") from exc
    _checked_director = key


async def check_setup():
    from .models import state
    state.update(phase="director", checks=[], active="llm")
    orch = get_orchestrator()
    try:
        async with orch.llm_session(release_on_exit=True):
            await orch.ensure_llm_ready()
            await test_chat(orch.provider.client, models.director_model())
            state["checks"].append("llm")
            state["active"] = "vision"
            if not settings.director_vision_base_url:
                await test_vision(orch.provider.client, models.director_model())
        if settings.director_vision_base_url:
            await probe(settings.director_vision_base_url, settings.director_vision_model,
                        settings.first_shot_vision_key, vision=True)
        state["checks"].append("vision")
        state["active"] = "comfy"
        if not settings.first_shot_external_comfy:
            for _ in range(180):
                if os.getenv("DS_BUNDLED_COMFY_READY"):
                    break
                await asyncio.sleep(1)
        await test_comfy(settings.comfy_base_url.rstrip("/"))
        state["checks"].append("comfy")
        if settings.first_shot_tela:
            state["active"] = "tela"
            await runtime.check_engine()
            (settings.data_dir / "first-shot-consent").write_text("v0.4.27-motion")
            state["checks"].append("tela")
    except Exception as exc:
        messages = {
            "llm": "Director did not reply. Check the model, URL, key and free GPU memory.",
            "vision": "Vision could not read the test image. Check the vision model or connect a separate Vision API.",
            "comfy": "ComfyUI preview failed. Check the URL, queue and EmptyImage / PreviewImage nodes.",
            "tela": "Tela could not start. Check free GPU memory and Library/data/tela/runtime.log.",
        }
        raise ValueError(messages[state["active"]]) from None


async def prepare_and_shoot(files, intent, source, **kw):
    try:
        if files:
            await asyncio.to_thread(models.prepare, files, intent, source)
        if intent == "setup":
            await check_setup()
        if intent in ("create", "prepare"):
            await check_director()
        if intent != "create":
            models.state.update(phase="ready", active=None, result=intent)
            return
        models.state["phase"] = "starting"
        (settings.data_dir / "first-shot-consent").write_text("v0.4.27-motion")
        await shoot(**kw)
        models.state["phase"] = "ready"
    except models.Paused:
        models.state["phase"] = "paused"
    except Exception as exc:
        logging.exception("First shot failed")
        message = "Download interrupted. Check your connection, then resume." if isinstance(exc, httpx.HTTPError) else str(exc)
        if any("\u4e00" <= c <= "\u9fff" for c in message):
            message = "Setup failed. Check the local studio log and try again."
        models.state.update(phase="failed", error=message[:300])


@router.post("/start")
async def start(intent: Literal["create", "prepare", "single", "verify", "setup"] = Form("create"),
                target: str | None = Form(None), consent: bool = Form(False), source_id: str | None = Form(None),
                file: UploadFile | None = None, movement: str = Form("push"), retry: bool = Form(False)):
    global _task, _started
    if _connecting.locked():
        raise HTTPException(409, "Finish connecting services first.")
    if not settings.first_shot_tela and intent == "create":
        raise HTTPException(409, "Use Full studio with your ComfyUI, or enable managed video for the Tela sample.")
    if intent != "create" and (file or source_id):
        raise HTTPException(400, "Prepare models separately from a shot.")
    if not consent and intent != "verify":
        raise HTTPException(400, "Please review and accept the licenses first.")
    picture = None
    if file:
        data = await file.read(20 * 1024 * 1024 + 1)
        if len(data) > 20 * 1024 * 1024:
            raise HTTPException(413, "Please use an image under 20 MB.")
        picture = (Path(file.filename or "image.jpg").name, data)
    preflight = models.status()
    try:
        files = models.plan(preflight, intent, target)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if busy(wait_for_tela=True):
        raise HTTPException(409, "A shot is already in progress.")
    _started = time.monotonic()
    models.STOP.clear()
    models.state.update(phase="checking", checks=[], error=None, done=0, intent=intent, target=target, result=None,
                        active=None, work_bytes=sum(item["bytes"] for item in files))
    _task = asyncio.create_task(prepare_and_shoot(
        files, intent, preflight["source"], source_id=source_id, picture=picture, movement=movement, retry=retry,
    ))
    return {"ok": True}


AssetKind = Literal["actors", "scenes", "props"]
_asset_state = {"phase": "idle"}


@router.get("/assets/{kind}")
async def asset_status(kind: AssetKind):
    if settings.first_shot_external_comfy:
        return {"external": True}
    return {**models.image_status(kind), "transfer": _asset_state.copy()}


async def prepare_images(files, source, intent):
    try:
        await asyncio.to_thread(models.prepare, files, intent, source, _asset_state)
        models.save_image_checks()
        _asset_state.update(phase="idle", active=None)
    except models.Paused:
        _asset_state.update(phase="paused")
    except Exception as exc:
        message = str(exc) if isinstance(exc, ValueError) else "Check your connection and model folder, then retry."
        _asset_state.update(phase="failed", error=message)


@router.post("/assets/{kind}")
async def install_images(kind: AssetKind, request: Request, consent: bool = Form(False),
                         verify_only: bool = Form(False)):
    global _task
    if settings.first_shot_external_comfy:
        raise HTTPException(409, "Manage these models on your ComfyUI server.")
    if not consent and not verify_only:
        raise HTTPException(400, "Review the model licenses and confirm the download first.")
    restart = getattr(request.app.state, "restart", None)
    if _connecting.locked() or (restart and restart.is_set()) or busy():
        raise HTTPException(409, "Finish the current task first.")
    data = models.image_status(kind)
    if data.get("blocked"):
        raise HTTPException(409, data["blocked"])
    if verify_only and not all(f["present"] for f in data["files"]):
        raise HTTPException(409, "A file is missing. Check the folder again.")
    intent = "verify" if verify_only else "prepare"
    files = data["files"]
    models.STOP.clear()
    _asset_state.update(kind=kind, phase="checking", done=0, active=None, error=None,
                        work_bytes=sum(item["bytes"] for item in files))
    _task = asyncio.create_task(prepare_images(files, data["source"], intent))
    return {"ok": True}


@router.post("/assets/{kind}/pause")
async def pause_images(kind: AssetKind):
    if _asset_state.get("kind") == kind and _asset_state["phase"] in ("checking", "downloading"):
        models.STOP.set()
    return {"ok": True}

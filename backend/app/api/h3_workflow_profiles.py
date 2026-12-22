"""Runtime setup API for portable H3 Ref2AV workflow profiles."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from ..core.comfy.client import ComfyClient
from ..core.jobs import create_job, start_pipeline_job
from ..core.library.images import resolve_asset_image
from ..core.library.store import asset_dir, load_asset
from ..core.paths import LIBRARY_KINDS
from ..integrations.comfy_mcp import ComfyMcpClient, ComfyMcpError
from ..pipelines.h3_ref2va.workflow import fill_profile_graph
from ..workflow_profiles.h3 import (
    H3BoundaryMapping,
    H3ProfileStore,
    ProfileChangedError,
    ProfileStateError,
    ProfileStorageError,
    ResolvedH3Profile,
    contract_version_for,
)
from ..workflow_profiles.h3.inspector import MAX_WORKFLOW_BYTES, inspect_h3_workflow
from ..workflow_profiles.h3.validator import validate_h3_contract

router = APIRouter(prefix="/workflow-profiles/h3", tags=["h3-workflow-profiles"])


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SelectProfileRequest(_StrictModel):
    profile_id: StrictStr = Field(pattern=r"[a-z0-9][a-z0-9-]{0,63}")


class SelectOutputRequest(_StrictModel):
    node_id: StrictStr = Field(min_length=1)


class TestProfileRequest(_StrictModel):
    native_source_job_id: StrictStr | None = Field(default=None, pattern=r'^[A-Za-z0-9_-]{1,128}$')
    picture_asset_id: StrictStr | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
    picture_asset_ids: list[StrictStr] = Field(default_factory=list, max_length=9)
    audio_asset_ids: list[StrictStr] = Field(default_factory=list, max_length=3)
    audio_asset_id: StrictStr | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$",
    )
    context_upload_id: StrictStr | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$",
    )
    context_project_id: StrictStr | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$",
    )


class SelectTestOutputRequest(_StrictModel):
    artifact_index: int = Field(ge=0)


_TEST_PROMPT = """subject_definitions:
<Picture 1> defines the subject and visual identity for the whole clip.{audio_binding}
summary:
A neutral workflow setup test with natural, stable motion.
retention_analysis:
Preserve the subject identity, proportions, clothing, lighting, and background.
detailed_description:
The subject remains composed while the camera makes a slow camera push.
overall_soundscape:
Normal ambient audio at a natural level with no sudden or exaggerated sounds.
non_diegetic_music:
No music."""


def _resolve_picture_asset(asset_id: str) -> tuple[str, bytes] | None:
    role_for_kind = {
        "actors": "actor",
        "costumes": "costume",
        "scenes": "scene",
        "props": "prop",
        "layouts": "layout_ref_frame",
    }
    for kind in LIBRARY_KINDS:
        asset = load_asset(kind, asset_id)
        if asset is None:
            continue
        resolved = resolve_asset_image(asset, role=role_for_kind.get(kind, "other"))
        if resolved is not None:
            filename, data, _file_key = resolved
            return filename, data
    return None


def _resolve_voice_asset(asset_id: str) -> tuple[str, bytes] | None:
    asset = load_asset("voices", asset_id)
    if asset is None or not bool((asset.meta or {}).get("h3_ready")):
        return None
    filename = (asset.files or {}).get("reference")
    if not isinstance(filename, str) or Path(filename).name != filename:
        return None
    directory = asset_dir("voices", asset.id, project_id=asset.project_id)
    path = (directory / filename).resolve()
    try:
        path.relative_to(directory.resolve())
    except ValueError:
        return None
    if not path.is_file():
        return None
    return path.name, path.read_bytes()


def _error(
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"code": code, "message": message, "details": details or {}},
    )


def _store_error(exc: ProfileStorageError) -> JSONResponse:
    if isinstance(exc, ProfileStateError):
        status = 422 if exc.code == "contract_validation_failed" else 409
        return _error(status, exc.code, str(exc), exc.details)
    if isinstance(exc, ProfileChangedError):
        return _error(409, "profile_changed", str(exc))
    message = str(exc)
    code = (
        "invalid_import_id"
        if message == "Invalid workflow import ID"
        else "profile_storage_error"
    )
    return _error(400, code, message)


def _active_payload(store: H3ProfileStore) -> dict[str, Any]:
    resolved = store.resolve_active()
    return {
        "profile_id": resolved.profile_id,
        "standalone_profile_id": store.configured_standalone_profile_id() or None,
        "display_name": resolved.display_name,
        "source": resolved.source,
        "workflow_sha256": resolved.workflow_sha256,
        "contract_version": contract_version_for(resolved.mapping),
        "validated_at": resolved.validated_at,
        "warning": (
            {
                "code": resolved.warning.code,
                "message": resolved.warning.message,
                "details": resolved.warning.details,
            }
            if resolved.warning
            else None
        ),
    }


@router.get("")
def list_h3_profiles() -> dict[str, Any]:
    store = H3ProfileStore()
    active = _active_payload(store)
    builtin = store.resolve_builtin()
    profiles: list[dict[str, Any]] = [
        {
            "profile_id": "builtin-official-h3",
            "display_name": builtin.display_name,
            "source": "builtin",
            "status": (
                "active"
                if active["profile_id"] == "builtin-official-h3"
                else "available"
            ),
            "workflow_sha256": builtin.workflow_sha256,
        }
    ]
    for profile in store.list_installed_profiles():
        try:
            resolved = store.resolve_profile(profile.id)
        except ProfileStorageError:
            continue
        profiles.append(
            {
                "profile_id": profile.id,
                "display_name": resolved.display_name,
                "source": "custom",
                "status": "active" if profile.id == active["profile_id"] else "tested",
                "workflow_sha256": profile.workflow_sha256,
            }
        )
    return {"active": active, "profiles": profiles}


@router.post("/imports", status_code=201, response_model=None)
async def import_h3_workflow(
    workflow: Annotated[UploadFile, File()],
) -> dict[str, Any] | JSONResponse:
    raw = await workflow.read(MAX_WORKFLOW_BYTES + 1)
    if len(raw) > MAX_WORKFLOW_BYTES:
        return _error(
            400,
            "workflow_too_large",
            f"Workflow API JSON exceeds {MAX_WORKFLOW_BYTES // 1024 // 1024} MiB",
        )
    try:
        graph = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _error(
            400, "invalid_workflow_json", "Workflow must contain valid UTF-8 JSON"
        )
    if not isinstance(graph, dict):
        return _error(400, "invalid_workflow_json", "Workflow JSON must be an object")
    # ComfyUI /prompt requests and graphToPrompt results can wrap the API graph.
    # Discard unrelated canvas and client metadata. A node ID can itself be "prompt".
    for key in ("prompt", "output"):
        nested = graph.get(key)
        if isinstance(nested, dict) and nested and all(
            isinstance(node, dict) and isinstance(node.get("class_type"), str)
            for node in nested.values()
        ):
            graph = nested
            break
    if isinstance(graph.get("nodes"), list):
        return _error(
            400, "invalid_workflow",
            "This is a ComfyUI canvas. Open it in ComfyUI and use Export (API), "
            "then import that JSON file here.",
        )
    try:
        analysis = inspect_h3_workflow(graph)
        structural_issues = [
            issue
            for issue in analysis.issues
            if issue.code
            in {
                "invalid_structure",
                "invalid_node",
                "invalid_inputs",
                "invalid_class_type",
            }
        ]
        if not graph or structural_issues:
            return _error(
                400,
                "invalid_workflow",
                "Workflow must be a valid API graph",
                {
                    "issues": [
                        issue.model_dump(mode="json") for issue in structural_issues
                    ]
                },
            )
        store = H3ProfileStore()
        filename = Path(
            (workflow.filename or "Custom H3 workflow.json").replace("\\", "/")
        ).stem
        display_name = filename.removesuffix(".api")
        import_id = store.create_import(graph, display_name=display_name)
        workflow_sha256 = store.import_workflow_sha256(import_id)
    except (TypeError, ValueError) as exc:
        return _error(400, "invalid_workflow", str(exc))
    except ProfileStorageError as exc:
        return _store_error(exc)
    return {
        "import_id": import_id,
        "workflow_sha256": workflow_sha256,
        "filename": workflow.filename or "workflow.api.json",
    }


async def _object_info_or_none() -> dict[str, Any] | None:
    try:
        return await ComfyClient().get_object_info()
    except Exception:  # noqa: BLE001 - topology-only fallback is deliberate
        return None


def _analysis_payload(
    store: H3ProfileStore,
    import_id: str,
    analysis: Any,
) -> dict[str, Any]:
    payload = analysis.model_dump(mode="json")
    accepted_mapping = store.load_import_mapping(import_id)
    if accepted_mapping is not None:
        payload["mapping"] = accepted_mapping.model_dump(mode="json")
    payload["import_id"] = import_id
    payload["selected_output_node_id"] = store.load_import_output(import_id)
    payload["workflow_sha256"] = store.import_workflow_sha256(import_id)
    payload["lifecycle"] = store.import_lifecycle(import_id)
    return payload


@router.get("/imports/{import_id:path}/analysis", response_model=None)
async def analyze_h3_import(import_id: str) -> dict[str, Any] | JSONResponse:
    store = H3ProfileStore()
    try:
        graph = store.load_import_workflow(import_id)
        analysis = inspect_h3_workflow(
            graph,
            object_info=await _object_info_or_none(),
            output_node_id=store.load_import_output(import_id),
        )
        return _analysis_payload(store, import_id, analysis)
    except (TypeError, ValueError) as exc:
        return _error(400, "invalid_workflow", str(exc), {"import_id": import_id})
    except ProfileStorageError as exc:
        return _store_error(exc)


@router.put("/imports/{import_id:path}/output", response_model=None)
async def select_h3_import_output(
    import_id: str,
    body: SelectOutputRequest,
) -> dict[str, Any] | JSONResponse:
    store = H3ProfileStore()
    try:
        graph = store.load_import_workflow(import_id)
        object_info = await _object_info_or_none()
        unselected = inspect_h3_workflow(graph, object_info=object_info)
        if body.node_id not in {
            candidate.node_id for candidate in unselected.output_candidates
        }:
            return _error(
                422,
                "output_selection_error",
                f"Node {body.node_id} is not an eligible terminal video output",
                {"import_id": import_id, "node_id": body.node_id},
            )
        store.save_import_output(import_id, body.node_id)
        selected = inspect_h3_workflow(
            graph,
            object_info=object_info,
            output_node_id=body.node_id,
        )
        return _analysis_payload(store, import_id, selected)
    except (TypeError, ValueError) as exc:
        return _error(400, "invalid_workflow", str(exc), {"import_id": import_id})
    except ProfileStorageError as exc:
        return _store_error(exc)


@router.put("/imports/{import_id:path}/mapping", response_model=None)
def save_h3_import_mapping(
    import_id: str,
    body: H3BoundaryMapping,
) -> dict[str, Any] | JSONResponse:
    store = H3ProfileStore()
    try:
        selected_output = store.load_import_output(import_id)
        if selected_output is None or body.output.node_id != selected_output:
            return _error(
                422,
                "input_selection_error",
                "The input mapping must use the confirmed final video output",
                {"import_id": import_id, "node_id": body.output.node_id},
            )
        report = validate_h3_contract(store.load_import_workflow(import_id), body)
        if not report.valid:
            return _error(
                422,
                "input_selection_error",
                "The confirmed H3 input boundary is invalid",
                {
                    "import_id": import_id,
                    "issues": [
                        issue.model_dump(mode="json") for issue in report.issues
                    ],
                },
            )
        store.save_import_mapping(import_id, body)
    except ProfileStorageError as exc:
        return _store_error(exc)
    return {"import_id": import_id, "mapping": body.model_dump(mode="json")}


@router.post("/imports/{import_id:path}/validate", response_model=None)
async def validate_h3_import(import_id: str) -> dict[str, Any] | JSONResponse:
    store = H3ProfileStore()
    try:
        graph, workflow_sha256 = store.load_import_workflow_snapshot(import_id)
        mapping = store.load_import_mapping(import_id)
        if mapping is None:
            return _error(
                422,
                "mapping_required",
                "A compatible workflow mapping is required before validation",
                {
                    "import_id": import_id,
                    "compatibility": "needs_confirmation",
                    "issues": [],
                },
            )
        report = validate_h3_contract(graph, mapping)
        if not report.valid:
            return _error(
                422,
                "contract_validation_failed",
                "The workflow does not satisfy the H3 Ref2AV contract",
                {
                    "import_id": import_id,
                    "issues": [
                        issue.model_dump(mode="json") for issue in report.issues
                    ],
                    "fixed_dependencies": [
                        item.model_dump(mode="json")
                        for item in report.fixed_dependencies
                    ],
                },
            )
        mapping_sha256 = store.mapping_sha256(mapping)
        from ..workflow_profiles.h3.models import H3DirectInputMapping
        direct = isinstance(mapping.inputs, H3DirectInputMapping)
        filled = fill_profile_graph(
            ResolvedH3Profile(
                profile_id="validation-import",
                workflow=graph,
                mapping=mapping,
                workflow_sha256=workflow_sha256,
                source="custom",
            ),
            {
                "prompt": "Neutral H3 workflow validation",
                "images": ([f'contract-picture-{i}.png' for i in range(len(mapping.inputs.pictures))]
                           if direct else ["contract-picture.png"]),
                "audios": ([f'contract-audio-{i}.wav' for i in range(len(mapping.inputs.audios))]
                           if direct else []),
                "frames": 56,
                "width": 864,
                "height": 480,
                "seed": 42,
                **({'native_latent_context': {'save_prefix': 'contract/validation/native/clip', 'save_index': 1,
                    'load_path': 'contract/source/native', 'load_index': 1}}
                   if mapping.native_latent_context is not None else {}),
                **({"context_video": "contract-context.mp4"} if mapping.context_video is not None else {}),
                "output_prefix": "director-studio/h3/contract-validation",
            },
        )
    except (TypeError, ValueError) as exc:
        return _error(
            422, "contract_validation_failed", str(exc), {"import_id": import_id}
        )
    except ProfileStorageError as exc:
        return _store_error(exc)

    client = ComfyMcpClient()
    try:
        comfy_payload = await client.validate_workflow(filled)
    except ComfyMcpError as exc:
        return _error(
            422,
            "dependency_validation_failed",
            str(exc),
            {"import_id": import_id},
        )
    finally:
        await client.aclose()

    try:
        record = store.record_validation_success(
            import_id,
            workflow_sha256=workflow_sha256,
            mapping_sha256=mapping_sha256,
            report=report.model_dump(mode="json"),
            comfy_payload=comfy_payload,
        )
    except ProfileStorageError as exc:
        return _store_error(exc)
    return {
        **report.model_dump(mode="json"),
        "import_id": import_id,
        "workflow_sha256": record["workflow_sha256"],
        "validated_at": record["validated_at"],
        "comfy": comfy_payload,
        "lifecycle": store.import_lifecycle(import_id),
    }


@router.post("/imports/{import_id:path}/test", status_code=202, response_model=None)
async def test_h3_import(
    import_id: str,
    body: TestProfileRequest,
) -> dict[str, Any] | JSONResponse:
    """Start an isolated local test against a validated, unactivated import."""
    store = H3ProfileStore()
    try:
        workflow_sha256, mapping_sha256 = store.testable_import_identity(import_id)
        mapping = store.load_import_mapping(import_id)
    except ProfileStorageError as exc:
        return _store_error(exc)

    context_params: dict[str, Any] = {}
    context_file: tuple[str, bytes] | None = None
    test_width, test_height = 864, 480
    native = mapping.native_latent_context if mapping is not None else None
    if native is not None:
        if body.context_upload_id or body.context_project_id:
            return _error(422, 'native_source_required', 'Native context accepts a DS source job, not uploaded video')
        if native.load_path is not None:
            from ..pipelines.h3_ref2va.video_context import native_source_job
            try:
                source = native_source_job(body.native_source_job_id)
            except ValueError as exc:
                return _error(422, 'native_source_required', str(exc))
            cache = source.params['native_latent_context']
            test_width, test_height = cache['width'], cache['height']
            context_params['native_source_job_id'] = source.id
        elif body.native_source_job_id:
            return _error(422, 'native_source_unsupported', 'Native bootstrap cannot consume a source job')
    elif body.native_source_job_id:
        return _error(422, 'native_source_unsupported', 'This workflow has no native context mapping')
    if mapping is not None and mapping.context_video is not None:
        if not body.context_upload_id or not body.context_project_id:
            return _error(
                422,
                "context_video_required",
                "A context video upload is required for this workflow",
                {"import_id": import_id},
            )
        from ..core.projects.video_context import VideoContextError, load_video_context_upload

        try:
            record, video_bytes = load_video_context_upload(
                body.context_project_id,
                body.context_upload_id,
            )
        except VideoContextError as exc:
            return _error(
                422,
                "context_video_required",
                str(exc),
                {"import_id": import_id},
            )
        context_file = (str(record["filename"]), video_bytes)
        runtime = {"carry_audio": False}
        workflow = store.load_import_workflow(import_id)
        if any(node.get("class_type") == "MiniMaxH3MotionContext" for node in workflow.values()):
            from types import SimpleNamespace
            from ..core.projects.models import ShotVideoContext
            from ..pipelines.h3_ref2va.video_context import context_runtime_options
            try:
                runtime = context_runtime_options(
                    ShotVideoContext(mode="external_upload"),
                    SimpleNamespace(source="custom", workflow=workflow, mapping=mapping),
                )
            except ValueError as exc:
                return _error(422, "context_video_unsupported", str(exc), {"import_id": import_id})
        context_params = {
            "context_video_key": "context_video",
            "video_context_source": {
                "mode": "external_upload",
                "upload_id": record.get("upload_id"),
                "sha256": record.get("sha256"),
                "media": record.get("media"),
                **runtime,
            },
        }
    elif body.context_upload_id or body.context_project_id:
        return _error(
            422,
            "context_video_unsupported",
            "This custom workflow has no context video file mapping",
            {"import_id": import_id},
        )

    if body.picture_asset_id and body.picture_asset_ids or body.audio_asset_id and body.audio_asset_ids:
        return _error(422, 'ambiguous_test_assets', 'Use singular or ordered plural asset IDs, not both')
    pictures = body.picture_asset_ids or ([body.picture_asset_id] if body.picture_asset_id else [])
    audios = body.audio_asset_ids or ([body.audio_asset_id] if body.audio_asset_id else [])
    if not pictures:
        return _error(422, 'picture_asset_required', 'Supply at least one Picture asset')
    from ..workflow_profiles.h3.models import H3DirectInputMapping
    direct = mapping is not None and isinstance(mapping.inputs, H3DirectInputMapping)
    if direct and (len(pictures) != len(mapping.inputs.pictures) or len(audios) != len(mapping.inputs.audios)):
        return _error(422, 'media_slot_count', 'Test Picture/Audio counts must match the direct mapping file slots')
    inputs = {}
    for index, asset_id in enumerate(pictures, 1):
        picture = _resolve_picture_asset(asset_id)
        if picture is None:
            return _error(404, 'picture_asset_not_found', 'A readable Picture asset is required', {'picture_asset_id': asset_id})
        inputs[f'picture_{index}'] = picture
    audio_keys: list[str] = []
    audio_binding = ""
    for index, asset_id in enumerate(audios, 1):
        if mapping is None or (not direct and mapping.inputs.audio_input_pattern is None):
            return _error(
                422,
                "audio_not_supported",
                "This H3 workflow profile does not support reference Audio",
                {"import_id": import_id},
            )
        audio = _resolve_voice_asset(asset_id)
        if audio is None:
            return _error(
                404,
                "audio_asset_not_found",
                "A readable H3-ready Voice asset is required",
                {"audio_asset_id": asset_id},
            )
        inputs[f'audio_{index}'] = audio
        audio_keys.append(f'audio_{index}')
        audio_binding += f' <Audio {index}> defines a voice reference.'
    if context_file is not None:
        inputs["context_video"] = context_file

    job = create_job(
        pipeline_id="h3_ref2va",
        asset_kind="productions",
        name="H3 workflow profile test",
        notes="Isolated setup test; output is not attached to a shot or Asset Library.",
        params={
            "h3_provider": "local",
            "h3_profile_test": True,
            "h3_profile_import_id": import_id,
            "h3_profile_test_workflow_sha256": workflow_sha256,
            "h3_profile_test_mapping_sha256": mapping_sha256,
            "h3_profile_test_boundary_sha256": store.boundary_sha256(mapping),
            "prompt": _TEST_PROMPT.format(audio_binding=audio_binding) + ''.join(
                f' <Picture {index}> defines an additional reference.' for index in range(2, len(pictures) + 1)),
            "dialogue": [],
            "frames": 56,
            "width": test_width,
            "height": test_height,
            "image_keys": [f'picture_{index}' for index in range(1, len(pictures) + 1)],
            "audio_keys": audio_keys,
            **context_params,
        },
        seed=42,
        fixed_seed=True,
    )
    try:
        await start_pipeline_job(job, images=inputs)
    except ProfileStorageError as exc:
        return _store_error(exc)
    except (TypeError, ValueError) as exc:
        return _error(
            422,
            "test_job_invalid",
            str(exc),
            {"import_id": import_id},
        )
    return {
        "import_id": import_id,
        "job_id": job.id,
        "job_url": f"/api/h3-ref2va/jobs/{job.id}",
        "workflow_sha256": workflow_sha256,
        "mapping_sha256": mapping_sha256,
        "status": "queued",
    }


@router.put("/imports/{import_id:path}/test-output", response_model=None)
def select_h3_test_output(
    import_id: str,
    body: SelectTestOutputRequest,
) -> dict[str, Any] | JSONResponse:
    """Choose one already-generated setup-test video without rerunning Comfy."""
    store = H3ProfileStore()
    try:
        record = store.select_test_output(import_id, body.artifact_index)
    except ProfileStorageError as exc:
        return _store_error(exc)
    return {
        "import_id": import_id,
        "artifact_index": record["artifact_index"],
        "job_id": record["job_id"],
        "status": record["status"],
        "lifecycle": store.import_lifecycle(import_id),
    }


@router.post("/imports/{import_id:path}/activate", response_model=None)
def activate_h3_import(import_id: str) -> dict[str, Any] | JSONResponse:
    store = H3ProfileStore()
    try:
        profile = store.activate_import(import_id)
    except ProfileStorageError as exc:
        return _store_error(exc)
    return {
        "import_id": import_id,
        "profile_id": profile.id,
        "active": _active_payload(store),
    }


@router.post("/select", response_model=None)
def select_h3_profile(body: SelectProfileRequest) -> dict[str, Any] | JSONResponse:
    store = H3ProfileStore()
    try:
        store.select_profile(body.profile_id)
    except ProfileStorageError as exc:
        return _store_error(exc)
    return {"active": _active_payload(store)}


__all__ = ["router"]

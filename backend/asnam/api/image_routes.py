"""Image generation, asset library, research, and scheduler APIs."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from asnam.agent.permissions import PermissionAsk, PermissionDenied, grant_approval, require_permission
from asnam.api.deps import db_session
from asnam.assets.library import detect_renpy_project, list_assets, register_file, register_remote_link
from asnam.config import get_config
from asnam.image.inspect import inspect_image_file
from asnam.image.service import generate_image, image_status
from asnam.net.research import download_url, fetch_url, web_search
from asnam.resources.scheduler import scheduler

router = APIRouter()


class GenerateRequest(BaseModel):
    kind: Literal["txt2img", "img2img", "inpaint", "controlnet", "lora"] = "txt2img"
    prompt: str = ""
    negative_prompt: str = ""
    checkpoint: str | None = None
    lora: str | None = None
    lora_strength: float = 0.8
    controlnet: str | None = None
    control_image: str | None = None
    init_image: str | None = None
    mask_image: str | None = None
    reference_image: str | None = None
    width: int = Field(default=512, ge=64, le=1536)
    height: int = Field(default=512, ge=64, le=1536)
    steps: int = Field(default=20, ge=1, le=80)
    cfg: float = Field(default=7.0, ge=1.0, le=20.0)
    seed: int = -1
    sampler: str = "euler"
    scheduler: str = "normal"
    denoise: float = Field(default=0.65, ge=0.05, le=1.0)
    project: str = "default"
    backend: Literal["comfyui", "a1111"] | None = None
    approved: bool = False


class AssetRegisterRequest(BaseModel):
    path: str
    project: str = "default"
    kind: str = "document"
    name: str | None = None
    source_url: str = ""
    license: str = ""
    attribution: str = ""


class RemoteLinkRequest(BaseModel):
    url: str
    name: str
    project: str = "default"
    license: str = ""
    attribution: str = ""


class SearchRequest(BaseModel):
    query: str
    approved: bool = False
    limit: int = 5


class FetchRequest(BaseModel):
    url: str
    approved: bool = False


class DownloadRequest(BaseModel):
    url: str
    approved: bool = False
    expected_sha256: str | None = None
    filename: str | None = None
    project: str = "default"
    kind: str = "document"
    license: str = ""
    attribution: str = ""


def _http_permission(exc: Exception) -> HTTPException:
    if isinstance(exc, PermissionAsk):
        return HTTPException(status_code=409, detail={"ask": True, "permission": exc.permission, "detail": str(exc)})
    return HTTPException(status_code=403, detail=str(exc))


@router.get("/image/status")
def get_image_status() -> dict[str, Any]:
    return image_status()


@router.post("/image/generate")
def post_generate(payload: GenerateRequest) -> dict[str, Any]:
    from asnam.tasks.manager import task_manager

    busy_chat = [
        item
        for item in task_manager.list_tasks()
        if item.get("kind") == "chat" and item.get("status") in {"queued", "loading_model", "processing_context", "generating"}
    ]
    if busy_chat:
        raise HTTPException(
            status_code=409,
            detail="A chat generation is using the GPU. Wait for it to finish or cancel it before loading an image model.",
        )

    task = task_manager.create_task(
        kind="image",
        title=(payload.prompt or payload.kind)[:80] or "Image generation",
        payload=payload.model_dump(),
        message="Queued for local image generation.",
    )
    task_manager.update(
        task["id"],
        status="generating",
        message="Generating an image. The language model is unloaded first on this 6 GB GPU.",
        log="Image generation started.",
    )
    try:
        result = generate_image(
            payload.kind,
            payload.model_dump(),
            approved=payload.approved,
            project=payload.project,
            prefer_backend=payload.backend,
        )
        task_manager.finish(task["id"], "completed", "Image generation completed.")
        result["task_id"] = task["id"]
        return result
    except (PermissionDenied, PermissionAsk) as exc:
        task_manager.finish(task["id"], "failed", str(exc), error=str(exc))
        raise _http_permission(exc) from exc
    except (FileNotFoundError, ValueError, RuntimeError, TimeoutError) as exc:
        task_manager.finish(task["id"], "failed", str(exc), error=str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/image/cancel")
def post_cancel_image() -> dict[str, Any]:
    from asnam.image.service import cancel_generation

    return cancel_generation()


@router.get("/image/file")
def get_image_file(path: str) -> FileResponse:
    config = get_config()
    target = Path(path).expanduser().resolve()
    allowed_roots = [config.assets_dir.resolve(), config.downloads_dir.resolve(), config.data_dir.resolve()]
    if not any(target.is_relative_to(root) for root in allowed_roots):
        raise HTTPException(status_code=403, detail="Image path is outside the local data directory.")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Image file not found.")
    return FileResponse(target)


@router.post("/image/inspect")
def post_inspect(path: str) -> dict[str, Any]:
    target = Path(path).expanduser().resolve()
    try:
        return inspect_image_file(target)
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/assets")
def get_assets(project: str | None = None, session: Session = Depends(db_session)) -> list[dict[str, Any]]:
    return list_assets(session, project)


@router.post("/assets/register")
def post_register_asset(payload: AssetRegisterRequest, session: Session = Depends(db_session)) -> dict[str, Any]:
    try:
        return register_file(
            session,
            Path(payload.path),
            project=payload.project,
            kind=payload.kind,
            name=payload.name,
            source_url=payload.source_url,
            license_name=payload.license,
            attribution=payload.attribution,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/assets/link")
def post_asset_link(payload: RemoteLinkRequest, session: Session = Depends(db_session)) -> dict[str, Any]:
    return register_remote_link(
        session,
        project=payload.project,
        url=payload.url,
        name=payload.name,
        license_name=payload.license,
        attribution=payload.attribution,
    )


@router.get("/assets/renpy")
def get_renpy_detect(workspace: str) -> dict[str, Any]:
    path = Path(workspace).expanduser()
    if not path.is_dir():
        raise HTTPException(status_code=400, detail="Workspace does not exist.")
    return detect_renpy_project(path)


@router.post("/net/search")
def post_search(payload: SearchRequest) -> dict[str, Any]:
    try:
        return web_search(payload.query, approved=payload.approved, limit=payload.limit)
    except (PermissionDenied, PermissionAsk) as exc:
        raise _http_permission(exc) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/net/fetch")
def post_fetch(payload: FetchRequest) -> dict[str, Any]:
    try:
        return fetch_url(payload.url, approved=payload.approved)
    except (PermissionDenied, PermissionAsk) as exc:
        raise _http_permission(exc) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/net/download")
def post_download(payload: DownloadRequest, session: Session = Depends(db_session)) -> dict[str, Any]:
    try:
        downloaded = download_url(
            payload.url,
            approved=payload.approved,
            expected_sha256=payload.expected_sha256,
            filename=payload.filename,
        )
        asset = register_file(
            session,
            Path(downloaded["path"]),
            project=payload.project,
            kind=payload.kind,
            source_url=payload.url,
            license_name=payload.license,
            attribution=payload.attribution,
            metadata={"sha256": downloaded["sha256"], "untrusted": True},
        )
        downloaded["asset"] = asset
        return downloaded
    except (PermissionDenied, PermissionAsk) as exc:
        raise _http_permission(exc) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/resources/scheduler")
def get_scheduler() -> dict[str, Any]:
    return scheduler.status()


@router.post("/resources/scheduler/language")
def post_scheduler_language() -> dict[str, Any]:
    return scheduler.prepare_language()


@router.post("/resources/scheduler/image")
def post_scheduler_image() -> dict[str, Any]:
    try:
        require_permission("image_generate")
        return scheduler.prepare_image()
    except (PermissionDenied, PermissionAsk) as exc:
        raise _http_permission(exc) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/resources/scheduler/release-image")
def post_scheduler_release() -> dict[str, Any]:
    return scheduler.release_image()


@router.post("/agent/permissions/approve")
def approve_permission(permission: str) -> dict[str, Any]:
    try:
        grant_approval(permission)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"approved": True, "permission": permission}

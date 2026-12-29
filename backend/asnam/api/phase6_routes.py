"""Setup, preview, vision, and packaged-runtime APIs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from asnam.computer.engine import computer_engine
from asnam.computer.uia import inspect_foreground, invoke_named
from asnam.config import get_config
from asnam.preview.store import preview_store
from asnam.setup.wizard import save_paths, setup_report
from asnam.vision.engine import vision_engine

router = APIRouter()


class SetupPaths(BaseModel):
    data_dir: str | None = None
    models_dir: str | None = None


class VisionInspectRequest(BaseModel):
    path: str


class ComputerInvokeRequest(BaseModel):
    name: str
    approved: bool = False


@router.get("/setup/status")
def get_setup_status() -> dict[str, Any]:
    return setup_report()


@router.put("/setup/paths")
def put_setup_paths(payload: SetupPaths) -> dict[str, Any]:
    try:
        return save_paths(data_dir=payload.data_dir, models_dir=payload.models_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/preview/status")
def get_preview_status() -> dict[str, Any]:
    return {
        "quality": preview_store.quality(),
        "interval_s": preview_store.interval(),
        "channels": preview_store.snapshot(),
    }


@router.get("/preview/{channel}")
def get_preview_channel(channel: str) -> dict[str, Any]:
    return preview_store.snapshot(channel)


@router.get("/preview/{channel}/image")
def get_preview_image(channel: str) -> FileResponse:
    path = preview_store.image_path(channel)
    if path is None:
        fallback = {
            "computer": get_config().computer_dir / "latest.png",
            "research": get_config().research_dir / "latest.png",
        }.get(channel)
        path = fallback if fallback and fallback.is_file() else None
    if path is None:
        raise HTTPException(status_code=404, detail="No preview image is available.")
    return FileResponse(path)


@router.get("/vision/status")
def get_vision_status() -> dict[str, Any]:
    return vision_engine.status()


@router.post("/vision/inspect")
def post_vision_inspect(payload: VisionInspectRequest) -> dict[str, Any]:
    target = Path(payload.path).expanduser().resolve()
    config = get_config()
    allowed = [config.assets_dir.resolve(), config.data_dir.resolve(), config.computer_dir.resolve()]
    if not any(str(target).startswith(str(root)) for root in allowed):
        raise HTTPException(status_code=403, detail="Vision inspection can read only local studio files.")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Image file not found.")
    return vision_engine.inspect(target)


@router.get("/computer/uia")
def get_computer_uia(hwnd: int | None = None) -> dict[str, Any]:
    return inspect_foreground(hwnd=hwnd)


@router.post("/computer/invoke")
def post_computer_invoke(payload: ComputerInvokeRequest) -> dict[str, Any]:
    try:
        computer_engine._guard(control=True, approved=payload.approved)
        computer_engine._assert_scope()
        return invoke_named(payload.name)
    except (PermissionError, RuntimeError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/computer/preview")
def post_computer_preview() -> dict[str, Any]:
    if not preview_store.enabled():
        return {"available": False, "message": "Live previews are turned off."}
    try:
        path = computer_engine.screenshot(approved=False)
        image_bytes = Path(path["path"]).read_bytes()
        status = computer_engine.status()
        return preview_store.update(
            "computer",
            {
                "available": True,
                "cursor": status.get("cursor"),
                "active": status.get("active"),
                "history": (status.get("history") or [])[-8:],
            },
            image_bytes=image_bytes,
        )
    except Exception as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

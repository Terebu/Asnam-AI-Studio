"""Model catalog and explicitly approved, local Hugging Face downloads."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Any

from asnam.agent.permissions import PermissionAsk
from asnam.models.huggingface import inventory, model_manager

router = APIRouter()


class InspectModel(BaseModel):
    repo: str = Field(min_length=3, max_length=300)
    approved: bool = False


class StartModelDownload(BaseModel):
    plan_id: str = Field(min_length=1, max_length=80)
    choice_id: str = Field(min_length=1, max_length=80)
    approved: bool = False


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, PermissionAsk):
        return HTTPException(409, f"{exc}. Enable Ask in Settings → Permissions.")
    if isinstance(exc, PermissionError):
        return HTTPException(403, f"{exc} Check Settings → Permissions (Internet, Downloads, Model download).")
    if isinstance(exc, FileExistsError):
        return HTTPException(409, str(exc))
    if isinstance(exc, RuntimeError):
        return HTTPException(409, str(exc))
    return HTTPException(400, str(exc)[:500])


@router.get("/models/manager")
def model_inventory() -> dict[str, Any]:
    return inventory()


@router.post("/models/huggingface/inspect")
def inspect_repository(payload: InspectModel) -> dict[str, Any]:
    try:
        return model_manager.inspect(payload.repo, approved=payload.approved)
    except Exception as exc:
        # Never pass possibly signed HTTP URLs to the caller.
        import httpx
        if isinstance(exc, httpx.HTTPError):
            raise HTTPException(502, "Hugging Face could not be reached. Try again.") from exc
        raise _error(exc) from exc


@router.post("/models/huggingface/download")
def start_download(payload: StartModelDownload) -> dict[str, Any]:
    try:
        return model_manager.start(payload.plan_id, payload.choice_id, approved=payload.approved)
    except Exception as exc:
        raise _error(exc) from exc


@router.get("/models/huggingface/downloads")
def list_downloads() -> list[dict[str, Any]]:
    return model_manager.list()


@router.post("/models/huggingface/downloads/{download_id}/cancel")
def cancel_download(download_id: str) -> dict[str, Any]:
    try:
        return model_manager.cancel(download_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


"""Research, security, storage, auditor, plugin, and shutdown APIs."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from asnam.agent.permissions import PermissionAsk, PermissionDenied, get_permissions
from asnam.auditor.engine import run_audit
from asnam.config import get_config
from asnam.plugins.api import list_plugins, load_plugin, plugin_api_docs
from asnam.research import engine as research_engine
from asnam.security import guardian
from asnam.storage.governor import storage_governor

router = APIRouter()


class ResearchSearchRequest(BaseModel):
    query: str
    approved: bool = False
    headed: bool = False


class ResearchOpenRequest(BaseModel):
    url: str
    approved: bool = False
    headed: bool = False


class ResearchNoteRequest(BaseModel):
    query: str = ""
    source_url: str
    title: str = ""
    excerpt: str = ""
    license: str = ""


class ResearchCompareRequest(BaseModel):
    urls: list[str] = Field(default_factory=list)
    approved: bool = False


class TrustedSourcesUpdate(BaseModel):
    hosts: list[str]


class ScanRequest(BaseModel):
    path: str
    source_url: str = ""


class StoragePolicyUpdate(BaseModel):
    cache_limit_mb: int | None = Field(default=None, ge=64, le=65536)
    temp_max_age_hours: int | None = Field(default=None, ge=1, le=720)
    sequential_disk_ops: bool | None = None
    avoid_system_drive: bool | None = None
    latency_warn_ms: float | None = Field(default=None, gt=0)


class AuditRequest(BaseModel):
    kind: Literal["task", "research", "security", "performance", "code", "visual"]
    workspace: str | None = None
    acceptance: list[dict[str, Any]] = Field(default_factory=list)


def _permission_http(exc: Exception) -> HTTPException:
    if isinstance(exc, PermissionAsk):
        return HTTPException(status_code=409, detail={"ask": True, "permission": exc.permission, "detail": str(exc)})
    return HTTPException(status_code=403, detail=str(exc))


@router.get("/research/status")
def get_research_status() -> dict[str, Any]:
    return research_engine.research_status()


@router.post("/research/search")
def post_research_search(payload: ResearchSearchRequest) -> dict[str, Any]:
    from asnam.tasks.manager import task_manager

    task = task_manager.create_task(
        kind="research",
        title=(payload.query or "Research")[:80],
        payload=payload.model_dump(),
        message="Research search queued.",
    )
    task_manager.update(task["id"], status="generating", message="Running a local research search.")
    try:
        result = research_engine.search(payload.query, approved=payload.approved, headed=payload.headed)
        task_manager.finish(task["id"], "completed", "Research search completed.")
        if isinstance(result, dict):
            result["task_id"] = task["id"]
        return result
    except (PermissionDenied, PermissionAsk) as exc:
        task_manager.finish(task["id"], "failed", str(exc), error=str(exc))
        raise _permission_http(exc) from exc
    except Exception as exc:
        task_manager.finish(task["id"], "failed", str(exc), error=str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/research/open")
def post_research_open(payload: ResearchOpenRequest) -> dict[str, Any]:
    try:
        return research_engine.open_url(payload.url, approved=payload.approved, headed=payload.headed)
    except (PermissionDenied, PermissionAsk) as exc:
        raise _permission_http(exc) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/research/extract")
def post_research_extract(approved: bool = False) -> dict[str, Any]:
    try:
        return research_engine.extract_page(approved=approved)
    except (PermissionDenied, PermissionAsk) as exc:
        raise _permission_http(exc) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/research/compare")
def post_research_compare(payload: ResearchCompareRequest) -> dict[str, Any]:
    try:
        return research_engine.compare_sources(payload.urls, approved=payload.approved)
    except (PermissionDenied, PermissionAsk) as exc:
        raise _permission_http(exc) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/research/notes")
def post_research_note(payload: ResearchNoteRequest) -> dict[str, Any]:
    return research_engine.save_note(
        query=payload.query,
        source_url=payload.source_url,
        title=payload.title,
        excerpt=payload.excerpt,
        license_name=payload.license,
    )


@router.get("/research/notes")
def get_research_notes() -> list[dict[str, Any]]:
    return research_engine.list_notes()


@router.post("/research/close")
def post_research_close() -> dict[str, Any]:
    return research_engine.close_browser()


@router.get("/research/screenshot")
def get_research_screenshot() -> FileResponse:
    path = get_config().research_dir / "latest.png"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No research screenshot is available.")
    return FileResponse(path)


@router.get("/security/status")
def get_security_status() -> dict[str, Any]:
    return {
        "trusted_sources": guardian.load_trusted_sources(),
        "audit": guardian.list_audit(limit=40),
        "quarantine_dir": str(get_config().quarantine_dir),
        "execute_downloaded_default": "deny",
        "defender": guardian.defender_availability(),
    }


@router.put("/security/trusted-sources")
def put_trusted_sources(payload: TrustedSourcesUpdate) -> dict[str, Any]:
    return guardian.save_trusted_sources(payload.hosts)


def _allowed_scan_roots() -> list[Path]:
    config = get_config()
    roots = [
        config.data_dir,
        config.downloads_dir,
        config.quarantine_dir,
        config.assets_dir,
    ]
    try:
        roots.extend(Path(item) for item in get_permissions().roots)
    except Exception:
        pass
    return roots


@router.post("/security/scan")
def post_security_scan(payload: ScanRequest) -> dict[str, Any]:
    try:
        safe = guardian.assert_safe_path(Path(payload.path), _allowed_scan_roots())
        return guardian.scan_file(safe, source_url=payload.source_url)
    except (FileNotFoundError, OSError, ValueError, PermissionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/security/audit")
def get_security_audit() -> list[dict[str, Any]]:
    return guardian.list_audit()


@router.get("/storage/status")
def get_storage_status() -> dict[str, Any]:
    return storage_governor.status()


@router.put("/storage/policy")
def put_storage_policy(payload: StoragePolicyUpdate) -> dict[str, Any]:
    return storage_governor.save_policy(payload.model_dump(exclude_none=True))


@router.post("/storage/cleanup")
def post_storage_cleanup() -> dict[str, Any]:
    return {"temp": storage_governor.cleanup_temp(), "cache": storage_governor.enforce_cache_limit()}


@router.post("/audit/run")
def post_audit(payload: AuditRequest) -> dict[str, Any]:
    workspace = Path(payload.workspace).expanduser() if payload.workspace else None
    try:
        return run_audit(payload.kind, workspace=workspace, acceptance=payload.acceptance)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/plugins")
def get_plugins() -> dict[str, Any]:
    return {"api": plugin_api_docs(), "plugins": list_plugins()}


@router.post("/plugins/{plugin_id}/load")
def post_plugin_load(plugin_id: str) -> dict[str, Any]:
    try:
        return load_plugin(plugin_id)
    except (FileNotFoundError, PermissionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/shutdown")
def post_shutdown() -> dict[str, Any]:
    from asnam.agent.runtime import runtime
    from asnam.engines.llama_cpp import engine
    from asnam.resources.governor import governor
    from asnam.resources.scheduler import scheduler

    if runtime.is_busy() and runtime.active_task_id is not None:
        runtime.mark_interrupted_for_shutdown()
        guardian.audit("shutdown", "Preserved the active agent task checkpoint for resume.")
    from asnam.tasks.manager import task_manager

    task_manager.interrupt_running_for_shutdown()
    scheduler.release_image()
    engine.stop()
    research_engine.close_browser()
    governor.stop()
    guardian.audit("shutdown", "Desktop requested a graceful backend shutdown.")

    def _exit() -> None:
        time.sleep(0.4)
        os._exit(0)

    if "pytest" not in __import__("sys").modules:
        threading.Thread(target=_exit, daemon=True).start()
    return {"stopping": True, "checkpointed": True}

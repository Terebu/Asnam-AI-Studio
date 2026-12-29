"""Agent, persistence, verification, and resource APIs."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from asnam.agent.permissions import PermissionAsk, get_permissions, set_permissions
from asnam.agent.runtime import runtime
from asnam.agent.tools import ToolError, execute_tool
from asnam.api.deps import db_session
from asnam.core.paths import PathValidationError, ensure_within_roots
from asnam.persistence import store
from asnam.persistence.engine import persistence_engine
from asnam.resources.governor import governor
from asnam.resources.processes import ProcessControlError, list_processes
from asnam.verification.engine import VerificationError, verify_all
from pathlib import Path

router = APIRouter()


class PermissionUpdate(BaseModel):
    roots: list[str] | None = None
    levels: dict[str, str] | None = None
    read: bool | None = None
    write: bool | None = None
    create: bool | None = None
    delete: bool | None = None
    terminal: bool | None = None
    git: bool | None = None
    git_commit: bool | None = None
    network: bool | None = None
    filesystem: str | bool | None = None
    internet: str | bool | None = None
    downloads: str | bool | None = None
    image_generate: str | bool | None = None
    image_edit: str | bool | None = None
    model_download: str | bool | None = None
    training: str | bool | None = None
    external_apps: str | bool | None = None
    external_upload: str | bool | None = None


class TaskCreate(BaseModel):
    title: str = "Untitled task"
    goal: str = Field(min_length=1)
    workspace: str
    planner: Literal["llm", "scripted"] = "llm"
    model_id: str = ""
    backend: Literal["llama.cpp", "ollama", "lmstudio"] = "llama.cpp"
    acceptance: list[dict[str, Any]] = Field(default_factory=list)
    scripted_actions: list[dict[str, Any]] = Field(default_factory=list)
    budget: dict[str, Any] | None = None
    strategy: str = "inspect-plan-act-verify"


class ToolExecuteRequest(BaseModel):
    workspace: str
    action: dict[str, Any]


class VerifyRequest(BaseModel):
    workspace: str
    acceptance: list[dict[str, Any]]


class GovernorUpdate(BaseModel):
    mode: Literal["passive", "adaptive", "performance", "dominance", "custom"] | None = None
    ram_reserve_mb: int | None = Field(default=None, ge=512, le=16384)
    ram_critical_mb: int | None = Field(default=None, ge=256, le=8192)
    vram_reserve_mb: int | None = Field(default=None, ge=128, le=8192)
    disk_reserve_gb: float | None = Field(default=None, gt=0)
    idle_unload_seconds: int | None = Field(default=None, ge=30, le=86400)
    max_context: int | None = Field(default=None, ge=512, le=32768)
    min_context: int | None = Field(default=None, ge=512, le=8192)
    max_threads: int | None = Field(default=None, ge=1, le=64)
    close_allowlist: list[str] | None = None
    custom_ram_limit_mb: int | None = None
    custom_vram_limit_mb: int | None = None
    auto_unload_idle: bool | None = None
    refuse_unsafe_load: bool | None = None


class CloseProcessRequest(BaseModel):
    pid: int
    authorized: bool = False


def _workspace(raw: str) -> Path:
    path = Path(raw).expanduser()
    if not path.exists() or not path.is_dir():
        raise HTTPException(status_code=400, detail=f"Workspace does not exist: {path}")
    roots = get_permissions().root_paths()
    if roots:
        try:
            return ensure_within_roots(path, roots)
        except PathValidationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
    return path.resolve()


@router.get("/agent/permissions")
def read_permissions() -> dict[str, Any]:
    return get_permissions().to_dict()


@router.put("/agent/permissions")
def update_permissions(payload: PermissionUpdate) -> dict[str, Any]:
    try:
        return set_permissions(payload.model_dump(exclude_none=True)).to_dict()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/agent/tools/execute")
def execute_agent_tool(payload: ToolExecuteRequest) -> dict[str, Any]:
    workspace = Path(payload.workspace).expanduser().resolve()
    if not workspace.is_dir():
        raise HTTPException(status_code=400, detail="Workspace does not exist.")
    try:
        if not get_permissions().roots:
            set_permissions({"roots": [str(workspace)]})
        return execute_tool(workspace, payload.action)
    except PermissionAsk as exc:
        raise HTTPException(
            status_code=409,
            detail={"ask": True, "permission": exc.permission, "detail": str(exc)},
        ) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ToolError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/agent/verify")
def verify_workspace(payload: VerifyRequest) -> dict[str, Any]:
    workspace = Path(payload.workspace).expanduser().resolve()
    if not workspace.is_dir():
        raise HTTPException(status_code=400, detail="Workspace does not exist.")
    try:
        return verify_all(workspace, payload.acceptance)
    except VerificationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/agent/tasks")
def list_agent_tasks(session: Session = Depends(db_session)) -> list[dict[str, Any]]:
    return store.list_tasks(session)


@router.post("/agent/tasks")
def create_agent_task(payload: TaskCreate, session: Session = Depends(db_session)) -> dict[str, Any]:
    workspace = Path(payload.workspace).expanduser()
    if not workspace.is_dir():
        raise HTTPException(status_code=400, detail="Workspace does not exist.")
    data = payload.model_dump()
    data["workspace"] = str(workspace.resolve())
    return store.create_task(session, data)


@router.get("/agent/tasks/{task_id}")
def get_agent_task(task_id: int, session: Session = Depends(db_session)) -> dict[str, Any]:
    task = store.get_task(session, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    payload = store.task_to_dict(task)
    payload["logs"] = store.list_logs(session, task_id)
    payload["busy"] = runtime.active_task_id == task_id
    return payload


@router.post("/agent/tasks/{task_id}/run")
def run_agent_task(task_id: int, session: Session = Depends(db_session)) -> dict[str, Any]:
    task = store.get_task(session, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    try:
        runtime.start_task(task_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"started": True, "task_id": task_id}


@router.post("/agent/tasks/{task_id}/pause")
def pause_agent_task(task_id: int, session: Session = Depends(db_session)) -> dict[str, Any]:
    if store.get_task(session, task_id) is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    persistence_engine.request_pause()
    return {"paused": True, "task_id": task_id}


@router.post("/agent/tasks/{task_id}/resume")
def resume_agent_task(task_id: int, session: Session = Depends(db_session)) -> dict[str, Any]:
    task = store.get_task(session, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    persistence_engine.request_resume()
    if task.status in {"paused", "interrupted", "queued", "failed", "stopped"} and not runtime.is_busy():
        runtime.start_task(task_id)
        return {"resumed": True, "restarted": True, "task_id": task_id}
    return {"resumed": True, "restarted": False, "task_id": task_id}


@router.post("/agent/tasks/{task_id}/stop")
def stop_agent_task(task_id: int, session: Session = Depends(db_session)) -> dict[str, Any]:
    if store.get_task(session, task_id) is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    persistence_engine.request_stop()
    return {"stopped": True, "task_id": task_id}


@router.get("/resources/governor")
def governor_status() -> dict[str, Any]:
    return governor.status()


@router.put("/resources/governor")
def update_governor(payload: GovernorUpdate) -> dict[str, Any]:
    try:
        policy = governor.configure(payload.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"policy": policy, "status": governor.status()}


@router.post("/resources/governor/apply")
def apply_governor() -> dict[str, Any]:
    return {"actions": governor.apply_runtime_pressure(), "status": governor.status()}


@router.get("/resources/processes")
def resource_processes() -> dict[str, Any]:
    allowlist = list(governor.policy.get("close_allowlist") or [])
    rows = list_processes(allowlist)
    return {
        "processes": [
            {
                "pid": item.pid,
                "name": item.name,
                "rss_bytes": item.rss_bytes,
                "protected": item.protected,
                "asnam": item.asnam,
                "allowlisted": item.allowlisted,
            }
            for item in rows[:40]
        ]
    }


@router.post("/resources/close-process")
def close_external_process(payload: CloseProcessRequest) -> dict[str, Any]:
    try:
        return governor.close_application(payload.pid, authorized=payload.authorized)
    except ProcessControlError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

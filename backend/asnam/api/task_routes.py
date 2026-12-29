"""Task Center and reconnectable chat job APIs."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from asnam.tasks.chat_jobs import decide_chat_permission, start_chat_job
from asnam.tasks.manager import task_manager
from asnam.tasks.store import TERMINAL_STATUSES

router = APIRouter()

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


class ChatPermissionDecision(BaseModel):
    decision: Literal["approve", "reject"]


class ChatJobRequest(BaseModel):
    message: str = Field(min_length=1)
    model_id: str
    backend: Literal["llama.cpp", "ollama", "lmstudio"] = "llama.cpp"
    conversation_id: int | None = None
    system_prompt: str = "You are a helpful local assistant."
    temperature: float = Field(default=0.7, ge=0, le=2)
    top_p: float = Field(default=0.9, ge=0, le=1)
    max_tokens: int = Field(default=512, ge=16, le=8192)
    context_length: int = Field(default=4096, ge=512, le=32768)
    stop: list[str] = Field(default_factory=list)
    regenerate: bool = False
    tools_enabled: bool = True
    allow_project_changes: bool = False
    auto_research: bool = False


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, default=str)}\n\n"


async def task_event_stream(task_id: int):
    snapshot = task_manager.get(task_id)
    if snapshot is None:
        yield _sse({"type": "error", "error": "Task not found.", "status": "failed"})
        return
    yield _sse({"type": "snapshot", **snapshot})
    if snapshot.get("partial_text"):
        yield _sse(
            {
                "type": "snapshot_text",
                "text": snapshot["partial_text"],
                "conversation_id": snapshot.get("conversation_id"),
                "task_id": task_id,
                "status": snapshot.get("status"),
                "metrics": snapshot.get("metrics") or {},
            }
        )
    if snapshot.get("status") in TERMINAL_STATUSES:
        yield _sse({"type": "done" if snapshot["status"] == "completed" else snapshot["status"], **snapshot})
        return

    queue = task_manager.subscribe(task_id)
    try:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=1.5)
            except TimeoutError:
                current = task_manager.get(task_id, include_logs=False)
                if current is None:
                    yield _sse({"type": "error", "error": "Task disappeared.", "status": "failed"})
                    return
                yield _sse({"type": "ping", **current})
                if current.get("status") in TERMINAL_STATUSES or current.get("status") == "paused":
                    yield _sse(
                        {
                            "type": "done" if current["status"] == "completed" else current["status"],
                            **current,
                        }
                    )
                    return
                continue
            yield _sse(event)
            status = event.get("status")
            if event.get("type") in {"done", "completed", "cancelled", "failed", "interrupted", "paused"}:
                return
            if status in TERMINAL_STATUSES or status == "paused":
                if event.get("type") != "token":
                    return
    finally:
        task_manager.unsubscribe(task_id, queue)


@router.get("/tasks")
def list_tasks() -> dict[str, Any]:
    items = task_manager.list_tasks()
    grouped = {
        "active": [
            item
            for item in items
            if item.get("status")
            in {"loading_model", "processing_context", "generating", "using_tools", "waiting_approval", "verifying"}
        ],
        "queued": [item for item in items if item.get("status") == "queued"],
        "paused": [item for item in items if item.get("status") == "paused"],
        "completed": [item for item in items if item.get("status") == "completed"],
        "failed": [item for item in items if item.get("status") in {"failed", "cancelled", "interrupted"}],
    }
    return {
        "tasks": items,
        "groups": grouped,
        "resources": task_manager.snapshot_resources(),
        "gpu_slot": "One heavy model job at a time on this 6 GB GPU.",
    }


@router.get("/tasks/{task_id}")
def get_task(task_id: int) -> dict[str, Any]:
    payload = task_manager.get(task_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    return payload


@router.get("/tasks/{task_id}/stream")
async def stream_task(task_id: int) -> StreamingResponse:
    if task_manager.get(task_id, include_logs=False) is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    return StreamingResponse(task_event_stream(task_id), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: int) -> dict[str, Any]:
    try:
        return task_manager.request_cancel(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found.") from exc


@router.post("/tasks/{task_id}/pause")
async def pause_task(task_id: int) -> dict[str, Any]:
    try:
        return task_manager.request_pause(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found.") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/resume")
async def resume_task(task_id: int) -> dict[str, Any]:
    try:
        for _ in range(40):
            if not task_manager.is_running(task_id):
                break
            await asyncio.sleep(0.05)
        return task_manager.request_resume(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found.") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/chat/jobs")
async def create_chat_job(payload: ChatJobRequest) -> dict[str, Any]:
    try:
        return start_chat_job(payload.model_dump())
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/chat/jobs/{task_id}/permission")
def decide_permission(task_id: int, payload: ChatPermissionDecision) -> dict[str, Any]:
    try:
        return decide_chat_permission(task_id, payload.decision)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found.") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/chat/conversations/{conversation_id}/active-job")
def active_chat_job(conversation_id: int) -> dict[str, Any]:
    payload = task_manager.active_chat(conversation_id)
    if payload is None:
        return {"active": False, "task": None}
    return {"active": True, "task": payload}

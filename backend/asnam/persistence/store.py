"""SQLite-backed agent task, log, and checkpoint storage."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from asnam.core.models import AgentCheckpoint, AgentLog, AgentTask, utcnow


def _loads(raw: str, fallback: Any) -> Any:
    try:
        return json.loads(raw) if raw else fallback
    except json.JSONDecodeError:
        return fallback


def task_to_dict(task: AgentTask) -> dict[str, Any]:
    return {
        "id": task.id,
        "title": task.title,
        "goal": task.goal,
        "workspace": task.workspace,
        "status": task.status,
        "planner": task.planner,
        "model_id": task.model_id,
        "backend": task.backend,
        "acceptance": _loads(task.acceptance_json, []),
        "scripted_actions": _loads(task.scripted_actions_json, []),
        "budget": _loads(task.budget_json, {}),
        "checkpoint": _loads(task.checkpoint_json, {}),
        "strategy": task.strategy,
        "iteration": task.iteration,
        "last_error": task.last_error,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "updated_at": task.updated_at.isoformat() if task.updated_at else None,
    }


def create_task(session: Session, payload: dict[str, Any]) -> dict[str, Any]:
    task = AgentTask(
        title=str(payload.get("title") or "Untitled task"),
        goal=str(payload["goal"]),
        workspace=str(payload["workspace"]),
        status="queued",
        planner=str(payload.get("planner") or "llm"),
        model_id=str(payload.get("model_id") or ""),
        backend=str(payload.get("backend") or "llama.cpp"),
        acceptance_json=json.dumps(payload.get("acceptance") or []),
        scripted_actions_json=json.dumps(payload.get("scripted_actions") or []),
        budget_json=json.dumps(
            payload.get("budget")
            or {"max_iterations": 12, "max_seconds": 600, "max_identical_actions": 3}
        ),
        checkpoint_json="{}",
        strategy=str(payload.get("strategy") or "inspect-plan-act-verify"),
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    add_log(session, task.id, "Task created.", kind="lifecycle")
    return task_to_dict(task)


def get_task(session: Session, task_id: int) -> AgentTask | None:
    return session.get(AgentTask, task_id)


def list_tasks(session: Session) -> list[dict[str, Any]]:
    rows = session.query(AgentTask).order_by(AgentTask.id.desc()).all()
    return [task_to_dict(row) for row in rows]


def update_task(session: Session, task: AgentTask, **fields: Any) -> dict[str, Any]:
    for key, value in fields.items():
        if key in {"acceptance", "scripted_actions", "budget", "checkpoint"}:
            setattr(task, f"{key}_json" if key != "checkpoint" else "checkpoint_json", json.dumps(value))
            if key == "acceptance":
                task.acceptance_json = json.dumps(value)
            elif key == "scripted_actions":
                task.scripted_actions_json = json.dumps(value)
            elif key == "budget":
                task.budget_json = json.dumps(value)
            elif key == "checkpoint":
                task.checkpoint_json = json.dumps(value)
        else:
            setattr(task, key, value)
    task.updated_at = utcnow()
    session.commit()
    session.refresh(task)
    return task_to_dict(task)


def add_log(
    session: Session,
    task_id: int,
    message: str,
    *,
    level: str = "INFO",
    kind: str = "event",
    details: dict[str, Any] | None = None,
) -> None:
    session.add(
        AgentLog(
            task_id=task_id,
            level=level,
            kind=kind,
            message=message,
            details=json.dumps(details) if details is not None else None,
        )
    )
    session.commit()


def list_logs(session: Session, task_id: int, limit: int = 400) -> list[dict[str, Any]]:
    rows = (
        session.query(AgentLog)
        .filter(AgentLog.task_id == task_id)
        .order_by(AgentLog.id.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": row.id,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "level": row.level,
            "kind": row.kind,
            "message": row.message,
            "details": _loads(row.details or "", None),
        }
        for row in reversed(rows)
    ]


def save_checkpoint(session: Session, task: AgentTask, payload: dict[str, Any]) -> dict[str, Any]:
    session.add(
        AgentCheckpoint(
            task_id=task.id,
            iteration=task.iteration,
            payload=json.dumps(payload),
        )
    )
    task.checkpoint_json = json.dumps(payload)
    task.updated_at = utcnow()
    session.commit()
    session.refresh(task)
    return payload


def latest_checkpoint(session: Session, task_id: int) -> dict[str, Any] | None:
    row = (
        session.query(AgentCheckpoint)
        .filter(AgentCheckpoint.task_id == task_id)
        .order_by(AgentCheckpoint.id.desc())
        .first()
    )
    if row is None:
        return None
    return _loads(row.payload, {})


def interrupted_tasks(session: Session) -> list[AgentTask]:
    return (
        session.query(AgentTask)
        .filter(AgentTask.status.in_(["running", "interrupted", "waiting_approval"]))
        .order_by(AgentTask.id.asc())
        .all()
    )

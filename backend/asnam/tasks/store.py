"""SQLite helpers for studio tasks."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from asnam.core.models import StudioTask, StudioTaskLog, utcnow

ACTIVE_STATUSES = {
    "queued",
    "loading_model",
    "processing_context",
    "generating",
    "using_tools",
    "waiting_approval",
    "verifying",
    "paused",
}
TERMINAL_STATUSES = {"completed", "cancelled", "failed", "interrupted"}


def create_task(
    session: Session,
    *,
    kind: str,
    title: str,
    payload: dict[str, Any] | None = None,
    conversation_id: int | None = None,
    assistant_message_id: int | None = None,
    ref_id: int | None = None,
    supports_pause: bool = False,
    supports_resume: bool = False,
    message: str = "Queued.",
) -> StudioTask:
    row = StudioTask(
        kind=kind,
        title=title[:240] or "Untitled task",
        status="queued",
        conversation_id=conversation_id,
        assistant_message_id=assistant_message_id,
        ref_id=ref_id,
        payload_json=json.dumps(payload or {}),
        supports_pause=1 if supports_pause else 0,
        supports_resume=1 if supports_resume else 0,
        message=message,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    add_log(session, row.id, message)
    return row


def get_task(session: Session, task_id: int) -> StudioTask | None:
    return session.get(StudioTask, task_id)


def list_tasks(session: Session, limit: int = 200) -> list[StudioTask]:
    return session.query(StudioTask).order_by(StudioTask.id.desc()).limit(limit).all()


def active_chat_task(session: Session, conversation_id: int) -> StudioTask | None:
    return (
        session.query(StudioTask)
        .filter(
            StudioTask.kind == "chat",
            StudioTask.conversation_id == conversation_id,
            StudioTask.status.in_(tuple(ACTIVE_STATUSES)),
        )
        .order_by(StudioTask.id.desc())
        .first()
    )


def update_task(session: Session, row: StudioTask, **fields: Any) -> StudioTask:
    for key, value in fields.items():
        if key.endswith("_json") and not isinstance(value, str):
            value = json.dumps(value)
        setattr(row, key, value)
    row.updated_at = utcnow()
    session.commit()
    session.refresh(row)
    return row


def add_log(session: Session, task_id: int, message: str, level: str = "INFO") -> None:
    session.add(StudioTaskLog(task_id=task_id, level=level, message=message))
    session.commit()


def list_logs(session: Session, task_id: int, limit: int = 200) -> list[dict[str, Any]]:
    rows = (
        session.query(StudioTaskLog)
        .filter(StudioTaskLog.task_id == task_id)
        .order_by(StudioTaskLog.id.asc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": row.id,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "level": row.level,
            "message": row.message,
        }
        for row in rows
    ]


def serialize_task(row: StudioTask, logs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    payload = {
        "id": row.id,
        "kind": row.kind,
        "title": row.title,
        "status": row.status,
        "progress": row.progress,
        "conversation_id": row.conversation_id,
        "assistant_message_id": row.assistant_message_id,
        "ref_id": row.ref_id,
        "message": row.message,
        "error": row.error,
        "partial_text": row.partial_text,
        "metrics": json.loads(row.metrics_json or "{}"),
        "payload": json.loads(row.payload_json or "{}"),
        "resources": json.loads(row.resource_json or "{}"),
        "supports_pause": bool(row.supports_pause),
        "supports_resume": bool(row.supports_resume),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "active": row.status in ACTIVE_STATUSES,
        "terminal": row.status in TERMINAL_STATUSES,
    }
    if logs is not None:
        payload["logs"] = logs
    return payload


def recover_interrupted(session: Session) -> list[int]:
    recovered: list[int] = []
    rows = session.query(StudioTask).filter(StudioTask.status.in_(tuple(ACTIVE_STATUSES))).all()
    for row in rows:
        if row.kind == "agent":
            row.status = "interrupted"
            row.message = "The agent task was interrupted by an application restart and can be resumed from its checkpoint."
            row.error = row.message
        elif row.kind == "chat":
            row.status = "interrupted"
            row.message = (
                "Chat generation was interrupted by an application restart. "
                "Partial text was kept. Token-level resume is not supported by the inference engine."
            )
            row.error = row.message
        else:
            row.status = "interrupted"
            row.message = "This task was interrupted by an application restart."
            row.error = row.message
        row.finished_at = utcnow()
        row.updated_at = utcnow()
        recovered.append(row.id)
        session.add(StudioTaskLog(task_id=row.id, level="WARNING", message=row.message))
        if row.kind == "chat" and row.conversation_id and row.assistant_message_id and row.partial_text:
            from asnam.chat import service as chat_service

            chat_service.upsert_assistant_message(
                session,
                int(row.conversation_id),
                row.partial_text,
                int(row.assistant_message_id),
            )
    session.commit()
    return recovered

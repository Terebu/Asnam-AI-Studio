"""Chat history helpers."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from asnam.core.models import ChatMessage, Conversation, utcnow
from asnam.chat.artifacts import for_messages


def list_conversations(session: Session, query: str = "") -> list[dict[str, Any]]:
    rows = session.query(Conversation).order_by(Conversation.updated_at.desc()).all()
    summaries = [_conversation_summary(row) for row in rows]
    needle = query.strip().lower()
    if not needle:
        return summaries
    matched = []
    for item in summaries:
        haystack = f"{item.get('title') or ''} {item.get('model_id') or ''}".lower()
        if needle in haystack:
            matched.append(item)
            continue
        messages = (
            session.query(ChatMessage)
            .filter(ChatMessage.conversation_id == item["id"])
            .all()
        )
        if any(needle in (message.content or "").lower() for message in messages):
            matched.append(item)
    return matched


def rename_conversation(session: Session, conversation_id: int, title: str) -> dict[str, Any] | None:
    row = session.get(Conversation, conversation_id)
    if row is None:
        return None
    cleaned = title.strip()[:120] or row.title
    row.title = cleaned
    row.updated_at = utcnow()
    session.commit()
    session.refresh(row)
    return _conversation_summary(row)


def delete_conversation(session: Session, conversation_id: int) -> bool:
    row = session.get(Conversation, conversation_id)
    if row is None:
        return False
    session.query(ChatMessage).filter(ChatMessage.conversation_id == conversation_id).delete()
    session.delete(row)
    session.commit()
    return True


def get_conversation(session: Session, conversation_id: int) -> dict[str, Any] | None:
    row = session.get(Conversation, conversation_id)
    if row is None:
        return None
    messages = (
        session.query(ChatMessage)
        .filter(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.id.asc())
        .all()
    )
    payload = _conversation_summary(row)
    artifacts = for_messages(session, [m.id for m in messages]) if messages else {}
    payload["messages"] = [
        {"id": message.id, "role": message.role, "content": message.content, "artifacts": artifacts.get(message.id, [])}
        for message in messages
    ]
    return payload


def create_conversation(
    session: Session,
    *,
    backend: str,
    model_id: str,
    system_prompt: str,
    title: str = "New chat",
) -> Conversation:
    row = Conversation(
        title=title,
        backend=backend,
        model_id=model_id,
        system_prompt=system_prompt,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def add_message(session: Session, conversation_id: int, role: str, content: str) -> ChatMessage:
    message = ChatMessage(conversation_id=conversation_id, role=role, content=content)
    session.add(message)
    conversation = session.get(Conversation, conversation_id)
    if conversation is not None:
        conversation.updated_at = utcnow()
        if role == "user" and conversation.title == "New chat":
            conversation.title = content.strip().splitlines()[0][:80] or "New chat"
    session.commit()
    session.refresh(message)
    return message


def update_message(session: Session, message_id: int, content: str) -> dict[str, Any] | None:
    message = session.get(ChatMessage, message_id)
    if message is None:
        return None
    message.content = content
    conversation = session.get(Conversation, message.conversation_id)
    if conversation is not None:
        conversation.updated_at = utcnow()
    session.commit()
    return {"id": message.id, "role": message.role, "content": message.content}


def upsert_assistant_message(
    session: Session,
    conversation_id: int,
    content: str,
    message_id: int | None = None,
) -> ChatMessage:
    if message_id is not None:
        existing = session.get(ChatMessage, message_id)
        if existing is not None:
            existing.content = content
            conversation = session.get(Conversation, conversation_id)
            if conversation is not None:
                conversation.updated_at = utcnow()
            session.commit()
            session.refresh(existing)
            return existing
    return add_message(session, conversation_id, "assistant", content)


def history_for_request(session: Session, conversation_id: int) -> list[dict[str, str]]:
    messages = (
        session.query(ChatMessage)
        .filter(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.id.asc())
        .all()
    )
    return [{"role": message.role, "content": message.content} for message in messages]


def export_conversation(session: Session, conversation_id: int, fmt: str) -> str | dict[str, Any] | None:
    payload = get_conversation(session, conversation_id)
    if payload is None:
        return None
    if fmt == "json":
        return payload
    lines = [f"# {payload['title']}", ""]
    if payload.get("system_prompt"):
        lines.extend(["## System", "", payload["system_prompt"], ""])
    for message in payload["messages"]:
        lines.extend([f"## {message['role']}", "", message["content"], ""])
    return "\n".join(lines)


def _conversation_summary(row: Conversation) -> dict[str, Any]:
    return {
        "id": row.id,
        "title": row.title,
        "backend": row.backend,
        "model_id": row.model_id,
        "system_prompt": row.system_prompt,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }

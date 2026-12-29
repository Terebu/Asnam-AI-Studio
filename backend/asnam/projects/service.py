"""Project organization persisted in the same local transaction database."""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy.orm import Session

from asnam.chat.service import _conversation_summary
from asnam.core.models import Conversation, utcnow
from asnam.projects.models import Project, ProjectConversation


def _project(session: Session, project_id: int) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise KeyError("Project not found.")
    return project


def _summary(project: Project, ids: list[int]) -> dict[str, Any]:
    return {
        "id": project.id,
        "name": project.name,
        "created_at": project.created_at.isoformat(),
        "updated_at": project.updated_at.isoformat(),
        "conversation_ids": ids,
        "conversation_count": len(ids),
    }


def list_projects(session: Session) -> list[dict[str, Any]]:
    projects = session.query(Project).order_by(Project.updated_at.desc(), Project.id.desc()).all()
    associations = (
        session.query(ProjectConversation.project_id, Conversation.id)
        .join(Conversation, Conversation.id == ProjectConversation.conversation_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc()).all()
    )
    ids: dict[int, list[int]] = defaultdict(list)
    for project_id, conversation_id in associations:
        ids[project_id].append(conversation_id)
    return [_summary(row, ids[row.id]) for row in projects]


def get_project(session: Session, project_id: int) -> dict[str, Any]:
    project = _project(session, project_id)
    conversations = (
        session.query(Conversation)
        .join(ProjectConversation, Conversation.id == ProjectConversation.conversation_id)
        .filter(ProjectConversation.project_id == project_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc()).all()
    )
    return _summary(project, [row.id for row in conversations]) | {
        "conversations": [_conversation_summary(row) for row in conversations],
    }


def create_project(session: Session, name: str) -> dict[str, Any]:
    project = Project(name=name.strip())
    session.add(project)
    session.commit()
    session.refresh(project)
    return get_project(session, project.id)


def rename_project(session: Session, project_id: int, name: str) -> dict[str, Any]:
    project = _project(session, project_id)
    project.name = name.strip()
    project.updated_at = utcnow()
    session.commit()
    return get_project(session, project_id)


def assign_conversation(session: Session, project_id: int, conversation_id: int) -> dict[str, Any]:
    project = _project(session, project_id)
    if session.get(Conversation, conversation_id) is None:
        raise KeyError("Conversation not found.")
    link = session.get(ProjectConversation, conversation_id)
    if link is None:
        session.add(ProjectConversation(project_id=project_id, conversation_id=conversation_id))
    elif link.project_id != project_id:
        previous = session.get(Project, link.project_id)
        if previous is not None:
            previous.updated_at = utcnow()
        link.project_id = project_id
    project.updated_at = utcnow()
    session.commit()
    return get_project(session, project_id)


def detach_conversation(session: Session, project_id: int, conversation_id: int) -> dict[str, Any]:
    project = _project(session, project_id)
    link = session.get(ProjectConversation, conversation_id)
    if link is None or link.project_id != project_id:
        raise KeyError("Conversation is not in this project.")
    session.delete(link)
    project.updated_at = utcnow()
    session.commit()
    return get_project(session, project_id)


def new_conversation(session: Session, project_id: int, *, backend: str, model_id: str, system_prompt: str, title: str) -> dict[str, Any]:
    project = _project(session, project_id)
    conversation = Conversation(title=title.strip() or "New chat", backend=backend, model_id=model_id, system_prompt=system_prompt)
    session.add(conversation)
    session.flush()
    session.add(ProjectConversation(project_id=project_id, conversation_id=conversation.id))
    project.updated_at = utcnow()
    session.commit()
    session.refresh(conversation)
    return _conversation_summary(conversation)


def remove_project(session: Session, project_id: int) -> None:
    # The association rows cascade, not the conversations, messages or assets.
    session.delete(_project(session, project_id))
    session.commit()

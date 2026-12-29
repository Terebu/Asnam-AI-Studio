"""Local Projects API; chats remain intact when removed from a project."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from asnam.api.deps import db_session
from asnam.projects import service

router = APIRouter(prefix="/projects", tags=["projects"])


class ProjectName(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Project name cannot be blank.")
        return value


class NewConversation(BaseModel):
    title: str = Field(default="New chat", max_length=120)
    backend: Literal["llama.cpp", "ollama", "lmstudio"] = "llama.cpp"
    model_id: str = Field(default="", max_length=128)
    system_prompt: str = Field(default="", max_length=16_384)


def _missing(exc: KeyError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc.args[0]))


@router.get("")
def list_projects(session: Session = Depends(db_session)) -> list[dict[str, Any]]:
    return service.list_projects(session)


@router.post("", status_code=201)
def create_project(payload: ProjectName, session: Session = Depends(db_session)) -> dict[str, Any]:
    return service.create_project(session, payload.name)


@router.get("/{project_id}")
def get_project(project_id: int, session: Session = Depends(db_session)) -> dict[str, Any]:
    try:
        return service.get_project(session, project_id)
    except KeyError as exc:
        raise _missing(exc) from exc


@router.put("/{project_id}")
def rename(project_id: int, payload: ProjectName, session: Session = Depends(db_session)) -> dict[str, Any]:
    try:
        return service.rename_project(session, project_id, payload.name)
    except KeyError as exc:
        raise _missing(exc) from exc


@router.delete("/{project_id}")
def remove(project_id: int, session: Session = Depends(db_session)) -> dict[str, Any]:
    try:
        service.remove_project(session, project_id)
    except KeyError as exc:
        raise _missing(exc) from exc
    return {"deleted": True, "id": project_id, "preserved_conversations": True}


@router.post("/{project_id}/conversations", status_code=201)
def new_chat(project_id: int, payload: NewConversation, session: Session = Depends(db_session)) -> dict[str, Any]:
    try:
        return service.new_conversation(session, project_id, **payload.model_dump())
    except KeyError as exc:
        raise _missing(exc) from exc


@router.put("/{project_id}/conversations/{conversation_id}")
def assign(project_id: int, conversation_id: int, session: Session = Depends(db_session)) -> dict[str, Any]:
    try:
        return service.assign_conversation(session, project_id, conversation_id)
    except KeyError as exc:
        raise _missing(exc) from exc


@router.delete("/{project_id}/conversations/{conversation_id}")
def detach(project_id: int, conversation_id: int, session: Session = Depends(db_session)) -> dict[str, Any]:
    try:
        return service.detach_conversation(session, project_id, conversation_id)
    except KeyError as exc:
        raise _missing(exc) from exc

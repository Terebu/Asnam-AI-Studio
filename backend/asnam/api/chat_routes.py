"""Model and chat API routes."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse, StreamingResponse, FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from asnam.adapters.base import InferenceRequest
from asnam.adapters.llama_cpp import llama_adapter
from asnam.adapters.openai_compat import lmstudio_adapter, ollama_adapter
from asnam.api.deps import db_session
from asnam.chat import service as chat_service
from asnam.config import AppConfig, get_config
from asnam.core.database import session_factory
from asnam.core.settings_store import SettingsStore
from asnam.engines.llama_cpp import engine
from asnam.models.catalog import find_model, scan_models

router = APIRouter()

ADAPTERS = {
    "llama.cpp": llama_adapter,
    "ollama": ollama_adapter,
    "lmstudio": lmstudio_adapter,
}


class LoadModelRequest(BaseModel):
    model_id: str
    backend: Literal["llama.cpp", "ollama", "lmstudio"] = "llama.cpp"
    context_length: int | None = Field(default=None, ge=512, le=32768)
    gpu_layers: int | None = Field(default=None, ge=0, le=256)


class ChatStreamRequest(BaseModel):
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


class MessageUpdate(BaseModel):
    content: str


def _adapter(backend: str):
    adapter = ADAPTERS.get(backend)
    if adapter is None:
        raise HTTPException(status_code=400, detail=f"Unknown backend: {backend}")
    return adapter


@router.get("/engines")
async def engines(config: AppConfig = Depends(get_config)) -> dict[str, Any]:
    return {
        "llama.cpp": await asyncio.to_thread(engine.status, config),
        "ollama": {
            "backend": "ollama",
            "available": await ollama_adapter.is_available(),
            "optional": True,
        },
        "lmstudio": {
            "backend": "lmstudio",
            "available": await lmstudio_adapter.is_available(),
            "optional": True,
        },
    }


@router.get("/models")
async def list_models(config: AppConfig = Depends(get_config)) -> dict[str, Any]:
    local = await asyncio.to_thread(scan_models, config.models_dir)
    optional = []
    optional.extend(await ollama_adapter.list_models())
    optional.extend(await lmstudio_adapter.list_models())
    return {
        "models_dir": str(config.models_dir),
        "local": local,
        "optional": optional,
        "loaded_model_id": llama_adapter.loaded_model_id,
        "engine": await asyncio.to_thread(engine.status, config),
    }


@router.post("/models/load")
async def load_model(
    payload: LoadModelRequest,
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    settings = SettingsStore(session).get_all()
    adapter = _adapter(payload.backend)
    if not await adapter.is_available():
        raise HTTPException(status_code=503, detail=f"{payload.backend} is not available.")
    try:
        await adapter.load_model(
            payload.model_id,
            prefer_gpu=bool(settings.get("prefer_gpu", True)),
            context_length=payload.context_length,
            gpu_layers=payload.gpu_layers,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "loaded": True,
        "backend": payload.backend,
        "model_id": payload.model_id,
        "engine": engine.status(get_config()) if payload.backend == "llama.cpp" else None,
    }


@router.post("/models/unload")
async def unload_model() -> dict[str, Any]:
    await llama_adapter.unload_model()
    await ollama_adapter.unload_model()
    await lmstudio_adapter.unload_model()
    return {"loaded": False}


@router.get("/chat/conversations")
def conversations(q: str = "", session: Session = Depends(db_session)) -> list[dict[str, Any]]:
    return chat_service.list_conversations(session, q)


class ConversationRename(BaseModel):
    title: str


@router.put("/chat/conversations/{conversation_id}")
def rename_conversation(
    conversation_id: int,
    payload: ConversationRename,
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    updated = chat_service.rename_conversation(session, conversation_id, payload.title)
    if updated is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return updated


@router.delete("/chat/conversations/{conversation_id}")
def delete_conversation(conversation_id: int, session: Session = Depends(db_session)) -> dict[str, Any]:
    from asnam.tasks.manager import task_manager

    active = task_manager.active_chat(conversation_id)
    if active:
        raise HTTPException(status_code=409, detail="Stop the active reply before deleting this conversation.")
    if not chat_service.delete_conversation(session, conversation_id):
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"deleted": True, "id": conversation_id}


@router.get("/chat/conversations/{conversation_id}")
def conversation(conversation_id: int, session: Session = Depends(db_session)) -> dict[str, Any]:
    payload = chat_service.get_conversation(session, conversation_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return payload


@router.put("/chat/messages/{message_id}")
def edit_message(
    message_id: int,
    payload: MessageUpdate,
    session: Session = Depends(db_session),
) -> dict[str, Any]:
    updated = chat_service.update_message(session, message_id, payload.content)
    if updated is None:
        raise HTTPException(status_code=404, detail="Message not found.")
    return updated


@router.get("/chat/conversations/{conversation_id}/export")
def export_conversation(
    conversation_id: int,
    format: Literal["markdown", "json"] = "markdown",
    session: Session = Depends(db_session),
):
    exported = chat_service.export_conversation(session, conversation_id, "json" if format == "json" else "markdown")
    if exported is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    if format == "json":
        return exported
    return PlainTextResponse(str(exported), media_type="text/markdown")


@router.post("/chat/stream")
async def chat_stream(payload: ChatStreamRequest) -> StreamingResponse:
    from asnam.api.task_routes import SSE_HEADERS, task_event_stream
    from asnam.tasks.chat_jobs import start_chat_job

    adapter = _adapter(payload.backend)
    if not await adapter.is_available():
        raise HTTPException(status_code=503, detail=f"{payload.backend} is not available.")
    if payload.backend == "llama.cpp":
        model = find_model(get_config().models_dir, payload.model_id)
        if model is None:
            raise HTTPException(status_code=404, detail="Model not found.")
    try:
        job = start_chat_job(payload.model_dump())
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return StreamingResponse(
        task_event_stream(int(job["task_id"])),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


class ChatImageRequest(BaseModel):
    conversation_id: int | None = None
    prompt: str = Field(min_length=1, max_length=4000)
    approved: bool = False
    model_id: str = ""
    checkpoint: str | None = None

@router.get("/chat/artifacts/{artifact_id}")
def chat_artifact_file(artifact_id: int, session: Session = Depends(db_session)):
    from asnam.chat.artifacts import ChatArtifact, image_path
    from asnam.core.models import AssetRecord
    row = session.get(ChatArtifact, artifact_id)
    if row is None:
        raise HTTPException(404, "Image attachment not found.")
    asset = session.get(AssetRecord,row.asset_id)
    try:
        if asset is None:
            raise ValueError("Image asset missing.")
        path = image_path(asset)
    except (ValueError,OSError) as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path, headers={"X-Content-Type-Options":"nosniff"})

@router.post("/chat/images")
def chat_generate_image(payload: ChatImageRequest, session: Session = Depends(db_session)):
    from asnam.api.image_routes import GenerateRequest, post_generate
    from asnam.chat.artifacts import attach_result
    from asnam.tasks.manager import task_manager
    if payload.conversation_id is not None:
        if chat_service.get_conversation(session,payload.conversation_id) is None:
            raise HTTPException(404,"Conversation not found.")
        if task_manager.active_chat(payload.conversation_id):
            raise HTTPException(409,"Finish the active chat before generating an image.")
    # No fake image record: the real image engine validates permissions and output first.
    result = post_generate(GenerateRequest(prompt=payload.prompt,checkpoint=payload.checkpoint,approved=payload.approved,steps=16,width=512,height=512))
    conversation_id = payload.conversation_id
    if conversation_id is None:
        conversation_id = chat_service.create_conversation(session,backend="llama.cpp",model_id=payload.model_id,system_prompt="").id
    chat_service.add_message(session,conversation_id,"user",payload.prompt)
    message = chat_service.add_message(session,conversation_id,"assistant","Изображение создано локальным движком. / Image generated locally.")
    if attach_result(session,message.id,{"ok":True,"result":result}) is None:
        raise HTTPException(500,"Image was generated but could not be attached. It remains in the asset library.")
    return chat_service.get_conversation(session,conversation_id)

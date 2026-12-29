"""Computer Use, voice, and security profile APIs."""

from __future__ import annotations

from typing import Any, Literal

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from asnam.agent.permissions import PermissionAsk, PermissionDenied
from asnam.computer.engine import computer_engine
from asnam.config import get_config
from asnam.security.profiles import apply_profile, current_profile
from asnam.voice.engine import voice_engine

router = APIRouter()


class ComputerPolicyUpdate(BaseModel):
    mode: Literal["disabled", "observer", "assisted", "application_scoped", "autonomous", "custom"] | None = None
    max_actions_per_minute: int | None = Field(default=None, ge=1, le=120)
    allowed_apps: list[str] | None = None
    suspend_on_user_input: bool | None = None


class ComputerAction(BaseModel):
    approved: bool = False
    x: int | None = None
    y: int | None = None
    text: str = ""
    path: str = ""
    name: str = ""


class VoiceRequest(BaseModel):
    text: str
    language: str = "auto"
    voice: str = ""
    rate: int = Field(default=0, ge=-10, le=10)
    format: Literal["wav", "ogg"] = "wav"


class VoiceProfileUpdate(BaseModel):
    default_language: str | None = None
    native_language_mode: bool | None = None
    character_voice_mode: bool | None = None
    voices: dict[str, str] | None = None
    characters: dict[str, str] | None = None


class ProfileUpdate(BaseModel):
    profile: Literal["minimal", "standard", "maximum", "custom"]


def _permission_http(exc: Exception) -> HTTPException:
    if isinstance(exc, PermissionAsk):
        return HTTPException(status_code=409, detail={"ask": True, "permission": exc.permission, "detail": str(exc)})
    return HTTPException(status_code=403, detail=str(exc))


@router.get("/computer/status")
def get_computer_status() -> dict[str, Any]:
    return computer_engine.status()


@router.put("/computer/policy")
def put_computer_policy(payload: ComputerPolicyUpdate) -> dict[str, Any]:
    try:
        return computer_engine.save_policy(payload.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/computer/observe")
def post_computer_observe(payload: ComputerAction) -> dict[str, Any]:
    from asnam.tasks.manager import task_manager

    task = task_manager.create_task(kind="computer", title="Computer observation", message="Observing local windows.")
    task_manager.update(task["id"], status="generating", message="Observing local windows.")
    try:
        result = computer_engine.observe(approved=payload.approved)
        task_manager.finish(task["id"], "completed", "Computer observation completed.")
        if isinstance(result, dict):
            result["task_id"] = task["id"]
        return result
    except (PermissionDenied, PermissionAsk, PermissionError) as exc:
        task_manager.finish(task["id"], "failed", str(exc), error=str(exc))
        raise _permission_http(exc) from exc


@router.post("/computer/screenshot")
def post_computer_screenshot(payload: ComputerAction) -> dict[str, Any]:
    try:
        return computer_engine.screenshot(approved=payload.approved)
    except (PermissionDenied, PermissionAsk, PermissionError) as exc:
        raise _permission_http(exc) from exc


@router.get("/computer/screenshot")
def get_computer_screenshot() -> FileResponse:
    path = get_config().computer_dir / "latest.png"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No computer-use screenshot is available.")
    return FileResponse(path)


@router.post("/computer/click")
def post_computer_click(payload: ComputerAction) -> dict[str, Any]:
    try:
        return computer_engine.click(int(payload.x or 0), int(payload.y or 0), approved=payload.approved)
    except (PermissionDenied, PermissionAsk, PermissionError) as exc:
        raise _permission_http(exc) from exc


@router.post("/computer/type")
def post_computer_type(payload: ComputerAction) -> dict[str, Any]:
    try:
        return computer_engine.type_text(payload.text, approved=payload.approved)
    except (PermissionDenied, PermissionAsk, PermissionError) as exc:
        raise _permission_http(exc) from exc


@router.post("/computer/hotkey")
def post_computer_hotkey(payload: ComputerAction) -> dict[str, Any]:
    try:
        return computer_engine.press_hotkey(payload.text or payload.name, approved=payload.approved)
    except (PermissionDenied, PermissionAsk, PermissionError) as exc:
        raise _permission_http(exc) from exc


@router.post("/computer/launch")
def post_computer_launch(payload: ComputerAction) -> dict[str, Any]:
    try:
        return computer_engine.launch(payload.path, approved=payload.approved)
    except (PermissionDenied, PermissionAsk, PermissionError) as exc:
        raise _permission_http(exc) from exc


@router.post("/computer/clipboard")
def post_computer_clipboard(payload: ComputerAction) -> dict[str, Any]:
    try:
        if payload.text:
            return computer_engine.clipboard_write(payload.text, approved=payload.approved)
        return computer_engine.clipboard_read(approved=payload.approved)
    except (PermissionDenied, PermissionAsk, PermissionError) as exc:
        raise _permission_http(exc) from exc


@router.post("/computer/select")
def post_computer_select(payload: ComputerAction) -> dict[str, Any]:
    try:
        return computer_engine.select_window(int(payload.x or 0), approved=payload.approved)
    except (PermissionDenied, PermissionAsk, PermissionError) as exc:
        raise _permission_http(exc) from exc


@router.post("/computer/stop")
def post_computer_stop() -> dict[str, Any]:
    return computer_engine.emergency_stop()


@router.post("/computer/pause")
def post_computer_pause() -> dict[str, Any]:
    return computer_engine.pause()


@router.post("/computer/resume")
def post_computer_resume() -> dict[str, Any]:
    try:
        return computer_engine.resume_control()
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/voice/status")
def get_voice_status() -> dict[str, Any]:
    return voice_engine.status()


@router.post("/voice/synthesize")
def post_voice_synthesize(payload: VoiceRequest) -> dict[str, Any]:
    from asnam.tasks.manager import task_manager

    task = task_manager.create_task(
        kind="voice",
        title=(payload.text or "Voice synthesis")[:80],
        payload=payload.model_dump(),
        message="Synthesizing speech locally.",
    )
    task_manager.update(task["id"], status="generating", message="Synthesizing speech locally.")
    try:
        result = voice_engine.synthesize(
            payload.text,
            language=payload.language,
            voice=payload.voice,
            rate=payload.rate,
            fmt=payload.format,
        )
        task_manager.finish(task["id"], "completed", "Speech synthesis completed.")
        result["task_id"] = task["id"]
        return result
    except Exception as exc:
        task_manager.finish(task["id"], "failed", str(exc), error=str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/voice/narrate")
def post_voice_narrate(payload: VoiceRequest) -> dict[str, Any]:
    try:
        return voice_engine.narrate(payload.text, language=payload.language, voice=payload.voice, rate=payload.rate)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/voice/audio")
def get_voice_audio(path: str) -> FileResponse:
    target = Path(path).resolve()
    cache = get_config().voice_cache_dir.resolve()
    if cache not in target.parents and target.parent != cache:
        raise HTTPException(status_code=403, detail="Audio files can only be read from the local voice cache.")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Audio file not found.")
    return FileResponse(target)


@router.get("/voice/profiles")
def get_voice_profiles() -> dict[str, Any]:
    return voice_engine.profiles()


@router.put("/voice/profiles")
def put_voice_profiles(payload: VoiceProfileUpdate) -> dict[str, Any]:
    return voice_engine.save_profiles(payload.model_dump(exclude_none=True))


@router.get("/security/profile")
def get_security_profile() -> dict[str, Any]:
    return current_profile()


@router.put("/security/profile")
def put_security_profile(payload: ProfileUpdate) -> dict[str, Any]:
    try:
        return apply_profile(payload.profile)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

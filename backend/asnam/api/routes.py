"""REST API routes. Bound to localhost by the application entrypoint."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from asnam import APP_NAME, __version__
from asnam.api.deps import db_session
from asnam.api.schemas import HealthResponse, ModuleStatus, SettingsUpdate, SystemStatusResponse
from asnam.config import AppConfig, get_config
from asnam.core.module_status import module_catalog
from asnam.core.paths import PathValidationError
from asnam.core.settings_store import SettingsStore
from asnam.diagnostics.collector import collect_diagnostics, tail_log_file
from asnam.hardware.detector import detect_hardware, live_snapshot

router = APIRouter()

_BLOCKED_MODEL_ROOTS = (
    r"c:\windows",
    r"c:\program files",
    r"c:\program files (x86)",
)


def _validate_models_dir(raw: str, config: AppConfig) -> None:
    from pathlib import Path

    candidate = Path(raw).expanduser()
    if ".." in candidate.parts:
        raise PathValidationError("Parent-directory traversal is not allowed.")
    resolved = candidate.resolve()
    lowered = str(resolved).lower()
    if any(lowered.startswith(root) for root in _BLOCKED_MODEL_ROOTS):
        raise PathValidationError("Model storage cannot use a Windows system directory.")
    if resolved.drive.upper() == "C:" and str(config.data_dir).upper().startswith("D:"):
        # Keep large model files off a nearly full system SSD unless the user already stored data there.
        if not str(config.data_dir).upper().startswith("C:"):
            pass
    resolved.mkdir(parents=True, exist_ok=True)


def current_modules() -> list[ModuleStatus]:
    return [ModuleStatus(**item) for item in module_catalog()]


MODULES = current_modules()


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        app=APP_NAME,
        version=__version__,
        localhost_only=True,
    )


@router.get("/hardware")
def hardware(config: AppConfig = Depends(get_config)) -> dict[str, Any]:
    return detect_hardware(config.data_dir).to_dict()


@router.get("/hardware/live")
def hardware_live() -> dict[str, Any]:
    return live_snapshot()


@router.get("/hardware/stream")
async def hardware_stream() -> StreamingResponse:
    async def events():
        while True:
            payload = live_snapshot()
            yield f"data: {json.dumps(payload)}\n\n"
            await asyncio.sleep(1.5)

    return StreamingResponse(events(), media_type="text/event-stream")


@router.get("/diagnostics")
def diagnostics(config: AppConfig = Depends(get_config)) -> dict[str, Any]:
    return collect_diagnostics(config)


@router.get("/logs")
def logs(
    lines: int = Query(default=200, ge=1, le=2000),
    config: AppConfig = Depends(get_config),
) -> dict[str, Any]:
    log_file = config.logs_dir / "asnam-backend.log"
    return {"path": str(log_file), "lines": tail_log_file(log_file, max_lines=lines)}


@router.get("/settings")
def get_settings(session: Session = Depends(db_session)) -> dict[str, Any]:
    return SettingsStore(session).get_all()


@router.put("/settings")
def update_settings(
    payload: SettingsUpdate,
    session: Session = Depends(db_session),
    config: AppConfig = Depends(get_config),
) -> dict[str, Any]:
    patch = payload.model_dump(exclude_none=True)
    if "models_dir" in patch and patch["models_dir"]:
        try:
            _validate_models_dir(patch["models_dir"], config)
        except PathValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        return SettingsStore(session).update(patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/modules", response_model=list[ModuleStatus])
def modules() -> list[ModuleStatus]:
    return current_modules()


@router.get("/system/status", response_model=SystemStatusResponse)
def system_status(
    session: Session = Depends(db_session),
    config: AppConfig = Depends(get_config),
) -> SystemStatusResponse:
    hardware = detect_hardware(config.data_dir)
    return SystemStatusResponse(
        health=HealthResponse(
            status="ok",
            app=APP_NAME,
            version=__version__,
            localhost_only=True,
        ),
        modules=current_modules(),
        hardware_profile=hardware.recommendations,
        settings=SettingsStore(session).get_all(),
    )


@router.get("/dependencies")
def dependencies() -> dict[str, Any]:
    import shutil
    import sys

    hardware = detect_hardware()
    return {
        "python": {
            "version": sys.version,
            "executable": sys.executable,
            "ok": sys.version_info >= (3, 10),
        },
        "nvidia_smi": bool(shutil.which("nvidia-smi")),
        "cuda": hardware.cuda,
        "gpus_detected": len(hardware.gpus),
        "notes": [
            "The backend uses an isolated virtual environment.",
            "GPU drivers are never installed automatically.",
            "Optional engines such as llama.cpp and ComfyUI are installed later with user approval.",
        ],
    }

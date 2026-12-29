"""Pydantic API schemas."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    localhost_only: bool = True


class SettingsUpdate(BaseModel):
    theme: Literal["dark", "light"] | None = None
    language: Literal["en", "ru"] | None = None
    ui_scale: float | None = Field(default=None, ge=0.8, le=1.6)
    models_dir: str | None = None
    confirm_large_downloads: bool | None = None
    large_download_threshold_gb: float | None = Field(default=None, gt=0)
    auto_unload_models: bool | None = None
    prefer_gpu: bool | None = None
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] | None = None
    minimize_to_tray: bool | None = None
    close_to_tray: bool | None = None
    ui_mode: Literal["simple", "advanced"] | None = None
    preview_quality: Literal["off", "economy", "balanced", "high"] | None = None
    first_launch_complete: bool | None = None
    speak_replies: bool | None = None


class ModuleStatus(BaseModel):
    id: str
    name: str
    phase: int
    implemented: bool
    summary: str
    state: str = "planned"
    verification: str = ""


class SystemStatusResponse(BaseModel):
    health: HealthResponse
    modules: list[ModuleStatus]
    hardware_profile: dict[str, Any]
    settings: dict[str, Any]

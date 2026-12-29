"""Runtime configuration for the local backend."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _drive_free_bytes(path: Path) -> int:
    try:
        import shutil

        return int(shutil.disk_usage(path).free)
    except OSError:
        return 0


def _is_virtualized_store_path(path: Path) -> bool:
    text = str(path).replace("/", "\\").lower()
    return "\\packages\\" in text and "\\localcache\\" in text


def _windows_drives() -> list[Path]:
    drives: list[Path] = []
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        root = Path(f"{letter}:/")
        if root.exists():
            drives.append(root)
    return drives


def _default_data_dir() -> Path:
    override = os.environ.get("ASNAM_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()

    local_app_data = os.environ.get("LOCALAPPDATA")
    local_candidate = (
        Path(local_app_data) / "ASNAM-AI-Studio" if local_app_data else Path.home() / ".asnam-ai-studio"
    )

    # Microsoft Store Python virtualizes writes under LocalCache. Prefer a real folder.
    if os.name == "nt":
        local_free = _drive_free_bytes(local_candidate)
        if local_free < 15 * 1024**3 or _is_virtualized_store_path(local_candidate):
            ranked = sorted(_windows_drives(), key=_drive_free_bytes, reverse=True)
            if ranked and _drive_free_bytes(ranked[0]) > local_free:
                return ranked[0] / "ASNAM-AI-Studio"
        return local_candidate

    return local_candidate


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ASNAM_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "ASNAM AI Studio"
    version: str = "0.6.3"
    host: str = "127.0.0.1"
    port: int = 8741
    log_level: str = "INFO"
    data_dir: Path = Field(default_factory=_default_data_dir)
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:1420",
            "http://localhost:1420",
            "tauri://localhost",
            "https://tauri.localhost",
            "http://tauri.localhost",
            "https://asset.localhost",
            "http://asset.localhost",
        ]
    )

    @field_validator("host")
    @classmethod
    def localhost_only(cls, value: str) -> str:
        allowed = {"127.0.0.1", "localhost", "::1"}
        if value not in allowed:
            raise ValueError(
                "ASNAM AI Studio binds to localhost only. "
                f"Refusing host '{value}'."
            )
        return value

    @property
    def db_path(self) -> Path:
        return self.data_dir / "asnam.db"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def config_dir(self) -> Path:
        return self.data_dir / "config"

    @property
    def projects_dir(self) -> Path:
        return self.data_dir / "projects"

    @property
    def runtime_dir(self) -> Path:
        return self.data_dir / "runtime"

    @property
    def models_dir(self) -> Path:
        override = os.environ.get("ASNAM_MODELS_DIR")
        if override:
            return Path(override).expanduser().resolve()
        stored = self.config_dir / "paths.json"
        if stored.is_file():
            try:
                import json

                payload = json.loads(stored.read_text(encoding="utf-8"))
                candidate = str(payload.get("models_dir") or "").strip()
                if candidate:
                    return Path(candidate).expanduser().resolve()
            except (OSError, ValueError):
                pass
        return self.data_dir / "models"

    @property
    def downloads_dir(self) -> Path:
        return self.data_dir / "downloads"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def engines_dir(self) -> Path:
        return self.data_dir / "engines"

    @property
    def assets_dir(self) -> Path:
        return self.data_dir / "assets"

    @property
    def image_models_dir(self) -> Path:
        return self.models_dir / "image"

    @property
    def workflows_dir(self) -> Path:
        return self.data_dir / "workflows"

    @property
    def quarantine_dir(self) -> Path:
        return self.data_dir / "quarantine"

    @property
    def research_dir(self) -> Path:
        return self.data_dir / "research"

    @property
    def browser_profile_dir(self) -> Path:
        return self.data_dir / "browser-profile"

    @property
    def plugins_dir(self) -> Path:
        return self.data_dir / "plugins"

    @property
    def audit_dir(self) -> Path:
        return self.data_dir / "audit"

    @property
    def playwright_dir(self) -> Path:
        return self.engines_dir / "ms-playwright"

    @property
    def computer_dir(self) -> Path:
        return self.data_dir / "computer-use"

    @property
    def voice_dir(self) -> Path:
        return self.data_dir / "voice"

    @property
    def voice_cache_dir(self) -> Path:
        return self.cache_dir / "voice"

    def ensure_directories(self) -> None:
        for path in (
            self.data_dir,
            self.logs_dir,
            self.config_dir,
            self.projects_dir,
            self.runtime_dir,
            self.models_dir,
            self.downloads_dir,
            self.cache_dir,
            self.engines_dir,
            self.assets_dir,
            self.image_models_dir,
            self.models_dir / "loras",
            self.models_dir / "controlnet",
            self.models_dir / "vae",
            self.workflows_dir,
            self.quarantine_dir,
            self.research_dir,
            self.browser_profile_dir,
            self.plugins_dir,
            self.audit_dir,
            self.playwright_dir,
            self.computer_dir,
            self.voice_dir,
            self.voice_cache_dir,
            self.engines_dir / "piper",
            self.engines_dir / "piper-venv",
            self.voice_dir / "piper",
            self.engines_dir / "whisper.cpp",
            self.engines_dir / "voicevox",
        ):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_config() -> AppConfig:
    config = AppConfig()
    config.ensure_directories()
    return config


def reset_config_cache() -> None:
    get_config.cache_clear()

"""Persistent user settings."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from asnam.core.models import SettingRecord, utcnow


DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "dark",
    "language": "en",
    "ui_scale": 1.0,
    "models_dir": "",
    "confirm_large_downloads": True,
    "large_download_threshold_gb": 4.0,
    "auto_unload_models": True,
    "prefer_gpu": True,
    "log_level": "INFO",
    "minimize_to_tray": True,
    "close_to_tray": False,
    "ui_mode": "simple",
    "preview_quality": "balanced",
    "first_launch_complete": False,
    "speak_replies": False,
}


class SettingsStore:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_all(self) -> dict[str, Any]:
        values = dict(DEFAULT_SETTINGS)
        rows = self.session.query(SettingRecord).all()
        for row in rows:
            values[row.key] = json.loads(row.value)
        return values

    def get(self, key: str, default: Any = None) -> Any:
        row = self.session.get(SettingRecord, key)
        if row is None:
            return DEFAULT_SETTINGS.get(key, default)
        return json.loads(row.value)

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        allowed = set(DEFAULT_SETTINGS)
        unknown = set(patch) - allowed
        if unknown:
            raise ValueError(f"Unknown setting keys: {', '.join(sorted(unknown))}")
        for key, value in patch.items():
            self._validate(key, value)
            encoded = json.dumps(value)
            row = self.session.get(SettingRecord, key)
            if row is None:
                self.session.add(SettingRecord(key=key, value=encoded, updated_at=utcnow()))
            else:
                row.value = encoded
                row.updated_at = utcnow()
        self.session.commit()
        return self.get_all()

    def _validate(self, key: str, value: Any) -> None:
        if key == "theme" and value not in {"dark", "light"}:
            raise ValueError("theme must be 'dark' or 'light'")
        if key == "language" and value not in {"en", "ru"}:
            raise ValueError("language must be 'en' or 'ru'")
        if key == "ui_scale":
            if not isinstance(value, (int, float)) or not 0.8 <= float(value) <= 1.6:
                raise ValueError("ui_scale must be between 0.8 and 1.6")
        if key == "confirm_large_downloads" and not isinstance(value, bool):
            raise ValueError("confirm_large_downloads must be a boolean")
        if key == "auto_unload_models" and not isinstance(value, bool):
            raise ValueError("auto_unload_models must be a boolean")
        if key == "prefer_gpu" and not isinstance(value, bool):
            raise ValueError("prefer_gpu must be a boolean")
        if key == "minimize_to_tray" and not isinstance(value, bool):
            raise ValueError("minimize_to_tray must be a boolean")
        if key == "close_to_tray" and not isinstance(value, bool):
            raise ValueError("close_to_tray must be a boolean")
        if key == "ui_mode" and value not in {"simple", "advanced"}:
            raise ValueError("ui_mode must be 'simple' or 'advanced'")
        if key == "preview_quality" and value not in {"off", "economy", "balanced", "high"}:
            raise ValueError("preview_quality must be off, economy, balanced, or high")
        if key == "first_launch_complete" and not isinstance(value, bool):
            raise ValueError("first_launch_complete must be a boolean")
        if key == "speak_replies" and not isinstance(value, bool):
            raise ValueError("speak_replies must be a boolean")
        if key == "large_download_threshold_gb":
            if not isinstance(value, (int, float)) or float(value) <= 0:
                raise ValueError("large_download_threshold_gb must be a positive number")
        if key == "models_dir" and not isinstance(value, str):
            raise ValueError("models_dir must be a string")
        if key == "log_level" and value not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            raise ValueError("log_level must be DEBUG, INFO, WARNING, or ERROR")

"""Keep the latest preview frames in memory and overwrite one local file per channel."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from asnam.config import get_config

QUALITY_INTERVAL = {
    "off": None,
    "economy": 2.5,
    "balanced": 1.2,
    "high": 0.6,
}


class PreviewStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._channels: dict[str, dict[str, Any]] = {}

    def quality(self) -> str:
        try:
            from asnam.core.database import session_factory
            from asnam.core.settings_store import SettingsStore

            session = session_factory()
            try:
                return str(SettingsStore(session).get("preview_quality", "balanced"))
            finally:
                session.close()
        except Exception:
            return "balanced"

    def interval(self) -> float | None:
        return QUALITY_INTERVAL.get(self.quality(), 1.2)

    def enabled(self) -> bool:
        return self.interval() is not None

    def update(self, channel: str, payload: dict[str, Any], image_bytes: bytes | None = None) -> dict[str, Any]:
        if not self.enabled() and channel != "agent":
            return self.snapshot(channel)
        path = None
        if image_bytes:
            path = self._write_image(channel, image_bytes)
        previous = self._channels.get(channel) or {}
        record = {
            "channel": channel,
            "updated_at": time.time(),
            "path": str(path) if path else payload.get("path") or previous.get("path"),
            **payload,
        }
        with self._lock:
            self._channels[channel] = record
        return dict(record)

    def snapshot(self, channel: str | None = None) -> dict[str, Any]:
        with self._lock:
            if channel:
                return dict(self._channels.get(channel) or {"channel": channel, "available": False})
            return {key: dict(value) for key, value in self._channels.items()}

    def image_path(self, channel: str) -> Path | None:
        record = self.snapshot(channel)
        raw = record.get("path")
        if not raw:
            return None
        path = Path(str(raw))
        return path if path.is_file() else None

    def _write_image(self, channel: str, image_bytes: bytes) -> Path:
        folder = get_config().cache_dir / "previews"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{channel}.png"
        path.write_bytes(image_bytes)
        return path


preview_store = PreviewStore()

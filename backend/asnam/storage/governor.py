"""Storage Governor. Prefer sequential I/O and keep large files off the system SSD."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from asnam.config import get_config

DEFAULT_POLICY = {
    "cache_limit_mb": 2048,
    "temp_max_age_hours": 48,
    "sequential_disk_ops": True,
    "avoid_system_drive": True,
    "latency_warn_ms": 25.0,
}


class StorageGovernor:
    def __init__(self) -> None:
        self.policy = dict(DEFAULT_POLICY)
        self.last_status: dict[str, Any] = {}
        self._io_lock = threading.Lock()
        self.cached_model_id: str | None = None

    @contextmanager
    def disk_section(self) -> Iterator[None]:
        self.load_policy()
        if self.policy.get("sequential_disk_ops", True):
            with self._io_lock:
                yield
        else:
            yield

    def remember_model(self, model_id: str | None) -> None:
        self.cached_model_id = model_id

    def should_reload_model(self, model_id: str, currently_loaded: str | None) -> bool:
        return currently_loaded != model_id

    def policy_path(self) -> Path:
        return get_config().data_dir / "storage-governor.json"

    def load_policy(self) -> dict[str, Any]:
        path = self.policy_path()
        if path.is_file():
            try:
                stored = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                stored = {}
            merged = dict(DEFAULT_POLICY)
            merged.update({key: stored[key] for key in DEFAULT_POLICY if key in stored})
            self.policy = merged
        return dict(self.policy)

    def save_policy(self, patch: dict[str, Any]) -> dict[str, Any]:
        self.load_policy()
        for key, value in patch.items():
            if key in DEFAULT_POLICY:
                self.policy[key] = value
        self.policy_path().write_text(json.dumps(self.policy, indent=2), encoding="utf-8")
        return dict(self.policy)

    def detect_media(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        if os.name == "nt":
            command = [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance -Namespace root\\Microsoft\\Windows\\Storage -ClassName MSFT_PhysicalDisk | Select-Object FriendlyName,MediaType,BusType,Size | ConvertTo-Json",
            ]
            try:
                completed = subprocess.run(command, capture_output=True, text=True, timeout=20, check=False)
                payload = json.loads(completed.stdout or "[]")
                if isinstance(payload, dict):
                    payload = [payload]
                for item in payload:
                    media = int(item.get("MediaType") or 0)
                    name = str(item.get("FriendlyName") or "")
                    kind = "ssd" if media == 4 else "hdd" if media == 3 else "unknown"
                    if kind == "unknown" and "WD" in name.upper():
                        kind = "hdd"
                    rows.append(
                        {
                            "name": name,
                            "kind": kind,
                            "media_type": media,
                            "bus_type": item.get("BusType"),
                            "size_bytes": item.get("Size"),
                        }
                    )
            except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError, ValueError):
                rows = []
        return rows

    def measure_read_latency_ms(self, path: Path, size: int = 1024 * 1024) -> float | None:
        target = path if path.is_file() else None
        if target is None and path.is_dir():
            for candidate in path.glob("*"):
                if candidate.is_file() and candidate.stat().st_size >= 4096:
                    target = candidate
                    break
        if target is None or not target.is_file():
            return None
        start = time.perf_counter()
        with target.open("rb") as handle:
            handle.read(min(size, max(4096, target.stat().st_size)))
        return (time.perf_counter() - start) * 1000.0

    def directory_size(self, path: Path) -> int:
        total = 0
        if not path.exists():
            return 0
        for item in path.rglob("*"):
            if item.is_file():
                try:
                    total += item.stat().st_size
                except OSError:
                    continue
        return total

    def status(self) -> dict[str, Any]:
        self.load_policy()
        config = get_config()
        usage = shutil.disk_usage(config.data_dir)
        media = self.detect_media()
        latency = self.measure_read_latency_ms(config.models_dir if config.models_dir.exists() else config.data_dir)
        cache_bytes = self.directory_size(config.cache_dir) + self.directory_size(config.downloads_dir)
        data_drive = config.data_dir.drive.upper() if config.data_dir.drive else ""
        bottleneck = False
        reasons: list[str] = []
        if any(item.get("kind") == "hdd" for item in media) or data_drive == "D:":
            reasons.append("Application data is on a mechanical or unspecified data disk; sequential I/O is preferred.")
        if latency is not None and latency >= float(self.policy["latency_warn_ms"]):
            bottleneck = True
            reasons.append(f"Read latency {latency:.1f} ms exceeded the warning threshold.")
        if cache_bytes > int(self.policy["cache_limit_mb"]) * 1024 * 1024:
            reasons.append("Cache and download folders exceed the configured size limit.")
        payload = {
            "policy": dict(self.policy),
            "data_dir": str(config.data_dir),
            "data_drive": data_drive,
            "free_bytes": usage.free,
            "total_bytes": usage.total,
            "media": media,
            "read_latency_ms": latency,
            "cache_bytes": cache_bytes,
            "bottleneck": bottleneck,
            "reasons": reasons,
            "system_drive_protected": True,
        }
        self.last_status = payload
        return payload

    def cleanup_temp(self) -> dict[str, Any]:
        self.load_policy()
        config = get_config()
        max_age = float(self.policy["temp_max_age_hours"]) * 3600
        removed = 0
        bytes_removed = 0
        now = time.time()
        for folder in (config.cache_dir, config.data_dir / "tmp"):
            if not folder.exists():
                continue
            for item in folder.rglob("*"):
                if not item.is_file():
                    continue
                try:
                    age = now - item.stat().st_mtime
                    if age >= max_age:
                        size = item.stat().st_size
                        item.unlink()
                        removed += 1
                        bytes_removed += size
                except OSError:
                    continue
        return {"removed_files": removed, "bytes_removed": bytes_removed}

    def enforce_cache_limit(self) -> dict[str, Any]:
        self.load_policy()
        config = get_config()
        limit = int(self.policy["cache_limit_mb"]) * 1024 * 1024
        files = [item for item in config.cache_dir.rglob("*") if item.is_file()]
        files.sort(key=lambda item: item.stat().st_mtime)
        total = sum(item.stat().st_size for item in files)
        removed = 0
        while files and total > limit:
            item = files.pop(0)
            size = item.stat().st_size
            try:
                item.unlink()
                total -= size
                removed += 1
            except OSError:
                continue
        return {"cache_bytes": total, "removed_files": removed, "limit_bytes": limit}

    def assert_not_system_drive(self, path: Path) -> None:
        if not self.policy.get("avoid_system_drive", True):
            return
        system = os.environ.get("SystemDrive", "C:").upper()
        drive = path.resolve().drive.upper()
        if drive == system and path.suffix.lower() in {".gguf", ".safetensors", ".ckpt", ".bin"}:
            raise ValueError("Large model files must stay off the system SSD.")


storage_governor = StorageGovernor()

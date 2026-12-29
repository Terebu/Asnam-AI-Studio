"""Collect runtime diagnostics for the System page and support logs."""

from __future__ import annotations

import os
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from asnam import APP_NAME, __version__
from asnam.config import AppConfig
from asnam.hardware.detector import detect_hardware


def tail_log_file(path: Path, max_lines: int = 200) -> list[str]:
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            lines = handle.readlines()
    except OSError:
        return []
    return [line.rstrip("\n") for line in lines[-max_lines:]]


def collect_diagnostics(config: AppConfig) -> dict[str, Any]:
    hardware = detect_hardware(config.data_dir)
    log_file = config.logs_dir / "asnam-backend.log"
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "application": {
            "name": APP_NAME,
            "version": __version__,
            "python": sys.version,
            "executable": sys.executable,
            "pid": os.getpid(),
            "platform": platform.platform(),
        },
        "paths": {
            "data_dir": str(config.data_dir),
            "logs_dir": str(config.logs_dir),
            "models_dir": str(config.models_dir),
            "database": str(config.db_path),
            "log_file": str(log_file),
        },
        "bind": {
            "host": config.host,
            "port": config.port,
            "localhost_only": True,
        },
        "hardware": hardware.to_dict(),
        "recent_logs": tail_log_file(log_file),
        "desktop_startup_log": tail_log_file(config.logs_dir / "desktop-startup.log"),
        "backend_stderr_log": tail_log_file(config.logs_dir / "backend-stderr.log"),
        "privacy": {
            "uploads_user_data": False,
            "telemetry": False,
            "notes": "Diagnostics stay on this computer unless the user exports them.",
        },
    }

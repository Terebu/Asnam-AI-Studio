"""Detect local hardware, models, and engines for the first-launch wizard."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from dataclasses import asdict

from asnam.config import get_config
from asnam.engines.llama_cpp import engine as llama_engine
from asnam.hardware.detector import detect_hardware
from asnam.image.catalog import scan_image_models
from asnam.models.catalog import scan_models
from asnam.voice.engine import voice_engine


def setup_report() -> dict[str, Any]:
    config = get_config()
    hardware = detect_hardware(config.data_dir)
    models = scan_models(config.models_dir)
    images = scan_image_models(config.data_dir)
    voice = voice_engine.status()
    existing_checkpoints = _existing_image_checkpoints()
    return {
        "hardware": asdict(hardware),
        "recommendations": hardware.recommendations,
        "data_dir": str(config.data_dir),
        "models_dir": str(config.models_dir),
        "install_layout": {
            "root_executable": str(config.data_dir / "ASNAM AI Studio.exe"),
            "runtime": str(config.runtime_dir),
            "engines": str(config.engines_dir),
            "models": str(config.models_dir),
            "projects": str(config.projects_dir),
            "plugins": str(config.plugins_dir),
            "assets": str(config.assets_dir),
            "cache": str(config.cache_dir),
            "config": str(config.config_dir),
            "logs": str(config.logs_dir),
        },
        "existing": {
            "language_models": [{"id": item.get("id"), "name": item.get("name"), "path": item.get("path")} for item in models],
            "image_checkpoints": images.get("checkpoint") or [],
            "external_image_checkpoints": existing_checkpoints,
            "llama_cpp": llama_engine.status(config),
            "voice": voice,
        },
        "optional_components": [
            {
                "id": "voice",
                "title": "Local speech",
                "plain": "Lets the studio read answers aloud on this computer. Windows speech can be used until a dedicated engine is installed.",
            },
            {
                "id": "research",
                "title": "Internet research",
                "plain": "Lets the assistant open documentation pages after you allow internet access. It stays off until you choose it.",
            },
            {
                "id": "vision",
                "title": "Image inspection",
                "plain": "Vision requires a compatible local vision model and projector; models are never downloaded without approval.",
            },
        ],
        "paid_services_required": False,
        "hardware_upgrade_required": False,
    }


def save_paths(*, data_dir: str | None = None, models_dir: str | None = None) -> dict[str, Any]:
    config = get_config()
    payload = {
        "data_dir": str(Path(data_dir).expanduser().resolve()) if data_dir else str(config.data_dir),
        "models_dir": str(Path(models_dir).expanduser().resolve()) if models_dir else str(config.models_dir),
    }
    if ".." in Path(payload["models_dir"]).parts:
        raise ValueError("Parent-directory traversal is not allowed.")
    Path(payload["models_dir"]).mkdir(parents=True, exist_ok=True)
    config.config_dir.mkdir(parents=True, exist_ok=True)
    (config.config_dir / "paths.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def _existing_image_checkpoints() -> list[dict[str, str]]:
    config = get_config()
    a1111 = Path(os.environ["ASNAM_A1111_DIR"]) if os.environ.get("ASNAM_A1111_DIR") else config.engines_dir / "automatic1111"
    candidates = [a1111 / "models" / "Stable-diffusion", config.models_dir / "image"]
    found: list[dict[str, str]] = []
    for folder in candidates:
        if not folder.is_dir():
            continue
        for path in folder.glob("*"):
            if path.suffix.lower() in {".safetensors", ".ckpt"}:
                found.append({"name": path.name, "path": str(path)})
    return found

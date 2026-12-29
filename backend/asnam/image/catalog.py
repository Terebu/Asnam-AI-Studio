"""Discover local image checkpoints, LoRAs, and ControlNet models."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

IMAGE_SUFFIXES = {".safetensors", ".ckpt", ".pt", ".pth", ".bin"}


def _model_id(path: Path) -> str:
    return hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()[:16]


def _scan_dir(directory: Path, kind: str) -> list[dict[str, Any]]:
    if not directory.exists():
        return []
    rows: list[dict[str, Any]] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        if path.name.lower().startswith("put "):
            continue
        rows.append(
            {
                "id": _model_id(path),
                "name": path.stem,
                "filename": path.name,
                "path": str(path.resolve()),
                "size_bytes": path.stat().st_size,
                "kind": kind,
                "format": path.suffix.lower().lstrip("."),
            }
        )
    return rows


def default_search_roots(data_dir: Path) -> dict[str, list[Path]]:
    a1111 = Path(os.environ["ASNAM_A1111_DIR"]) if os.environ.get("ASNAM_A1111_DIR") else data_dir / "engines" / "automatic1111"
    return {
        "checkpoint": [
            data_dir / "models" / "image",
            data_dir / "models" / "checkpoints",
            a1111 / "models" / "Stable-diffusion",
            data_dir / "engines" / "comfyui" / "models" / "checkpoints",
        ],
        "lora": [
            data_dir / "models" / "loras",
            a1111 / "models" / "Lora",
            data_dir / "engines" / "comfyui" / "models" / "loras",
        ],
        "controlnet": [
            data_dir / "models" / "controlnet",
            a1111 / "models" / "ControlNet",
            data_dir / "engines" / "comfyui" / "models" / "controlnet",
        ],
        "vae": [
            data_dir / "models" / "vae",
            a1111 / "models" / "VAE",
            data_dir / "engines" / "comfyui" / "models" / "vae",
        ],
    }


def scan_image_models(data_dir: Path) -> dict[str, list[dict[str, Any]]]:
    roots = default_search_roots(data_dir)
    return {kind: [item for directory in directories for item in _scan_dir(directory, kind)] for kind, directories in roots.items()}


def find_image_model(data_dir: Path, model_id: str, kind: str = "checkpoint") -> dict[str, Any] | None:
    for item in scan_image_models(data_dir).get(kind, []):
        if item["id"] == model_id or item["name"] == model_id or item["filename"] == model_id:
            return item
    return None

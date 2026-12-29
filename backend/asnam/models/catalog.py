"""Discover local GGUF models without assuming a single family."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from asnam.models.gguf import (
    GgufError,
    architecture_of,
    block_count_of,
    context_length_of,
    read_gguf_metadata,
)


def model_id_for(path: Path) -> str:
    digest = hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()
    return digest[:16]


def _quantization_hint(filename: str, metadata: dict[str, Any]) -> str | None:
    file_type = metadata.get("general.file_type")
    lowered = filename.lower()
    for token in ("q8_0", "q6_k", "q5_k_m", "q5_k_s", "q4_k_m", "q4_k_s", "q4_0", "q3_k_m", "iq4"):
        if token in lowered:
            return token.upper()
    if isinstance(file_type, int):
        return f"file_type:{file_type}"
    return None


_SHARD_RE = re.compile(r"^(?P<stem>.+)-(?P<index>\d{5})-of-(?P<total>\d{5})\.gguf$", re.IGNORECASE)


def _shard_info(path: Path) -> tuple[str, int, int] | None:
    match = _SHARD_RE.match(path.name)
    if not match:
        return None
    return match.group("stem"), int(match.group("index")), int(match.group("total"))


def _shard_paths(path: Path) -> list[Path]:
    info = _shard_info(path)
    if info is None:
        return [path]
    stem, _index, total = info
    paths = []
    for index in range(1, total + 1):
        candidate = path.with_name(f"{stem}-{index:05d}-of-{total:05d}.gguf")
        paths.append(candidate)
    return paths


def describe_model(path: Path) -> dict[str, Any]:
    shards = _shard_paths(path)
    missing = [str(item) for item in shards if not item.is_file()]
    size = sum(item.stat().st_size for item in shards if item.is_file())
    metadata: dict[str, Any] = {}
    error = None
    try:
        metadata = read_gguf_metadata(path)
    except (OSError, GgufError) as exc:
        error = str(exc)
    if missing:
        error = f"Missing GGUF shards: {', '.join(missing)}"
    architecture = architecture_of(metadata, path.name)
    name = metadata.get("general.name")
    if not isinstance(name, str) or not name.strip():
        name = path.stem
    return {
        "id": model_id_for(path),
        "name": name,
        "filename": path.name,
        "path": str(path.resolve()),
        "size_bytes": size,
        "format": "gguf",
        "architecture": architecture,
        "quantization": _quantization_hint(path.name, metadata),
        "context_length": context_length_of(metadata),
        "block_count": block_count_of(metadata),
        "license": metadata.get("general.license") if isinstance(metadata.get("general.license"), str) else None,
        "chat_template": bool(metadata.get("tokenizer.chat_template")),
        "eos_token_id": metadata.get("tokenizer.ggml.eos_token_id"),
        "readable": error is None,
        "error": error,
        "shards": [str(item) for item in shards],
    }


def scan_models(models_dir: Path) -> list[dict[str, Any]]:
    if not models_dir.exists():
        return []
    models = []
    for path in sorted(models_dir.rglob("*.gguf")):
        relative=path.relative_to(models_dir)
        if not path.is_file() or relative.parts[0].lower() in {"vision","speech","image","checkpoints","loras","controlnet","vae"} or "mmproj" in path.name.lower() or any(part.startswith(".asnam-stage-") for part in relative.parts):
            continue
        shard = _shard_info(path)
        if shard and shard[1] != 1:
            continue
        models.append(describe_model(path))
    return models


def find_model(models_dir: Path, model_id: str) -> dict[str, Any] | None:
    for model in scan_models(models_dir):
        if model["id"] == model_id:
            return model
    return None

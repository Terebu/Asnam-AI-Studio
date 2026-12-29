"""Documented plugin API. Plugins stay under permission and resource controls."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from asnam.agent.permissions import require_permission
from asnam.config import get_config

PLUGIN_API_VERSION = "1.0"
ALLOWED_CAPABILITIES = {
    "sprite_animation",
    "renpy",
    "image_processing",
    "audio_processing",
    "inference_engine",
    "project_tool",
}


def plugin_api_docs() -> dict[str, Any]:
    return {
        "version": PLUGIN_API_VERSION,
        "manifest": "plugin.json",
        "required_fields": ["id", "name", "version", "capabilities"],
        "capabilities": sorted(ALLOWED_CAPABILITIES),
        "permissions": "Plugins declare required permission keys and cannot bypass the guardian or governors.",
        "execution": "Phase 5 loads manifests and metadata only. Plugin code is not executed automatically.",
        "future": [
            "Sprite animation engines such as SAE",
            "Ren'Py development tools",
            "Image processing utilities",
            "Audio processing tools",
            "Additional inference engines",
            "Custom project-specific tools",
        ],
    }


def _read_manifest(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Plugin manifest must be an object.")
    for field in ("id", "name", "version", "capabilities"):
        if field not in payload:
            raise ValueError(f"Plugin manifest missing {field}")
    capabilities = payload.get("capabilities") or []
    unknown = [item for item in capabilities if item not in ALLOWED_CAPABILITIES]
    if unknown:
        raise ValueError(f"Unknown plugin capabilities: {unknown}")
    payload["path"] = str(path.parent)
    payload["enabled"] = False
    payload["executed"] = False
    return payload


def list_plugins() -> list[dict[str, Any]]:
    root = get_config().plugins_dir
    root.mkdir(parents=True, exist_ok=True)
    rows = []
    for manifest in sorted(root.glob("*/plugin.json")):
        try:
            rows.append(_read_manifest(manifest))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            rows.append({"path": str(manifest), "error": str(exc), "enabled": False})
    return rows


def load_plugin(plugin_id: str) -> dict[str, Any]:
    require_permission("filesystem")
    for item in list_plugins():
        if item.get("id") == plugin_id:
            item["note"] = "Manifest loaded. Plugin code was not executed."
            return item
    raise FileNotFoundError(f"Plugin not found: {plugin_id}")

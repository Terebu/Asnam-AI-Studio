"""Image generation service. Permission checks and scheduling stay outside the model."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from asnam.agent.permissions import require_permission
from asnam.assets.library import register_file
from asnam.config import get_config
from asnam.core.database import session_factory
from asnam.image.adapters import select_adapter
from asnam.image.catalog import find_image_model, scan_image_models
from asnam.image.inspect import inspect_image_file
from asnam.image.workflows import build_workflow
from asnam.resources.scheduler import scheduler

EDIT_KINDS = {"img2img", "inpaint"}
_cancel = threading.Event()


def generation_cancelled() -> bool:
    return _cancel.is_set()


def cancel_generation() -> dict[str, Any]:
    _cancel.set()
    from asnam.engines.a1111 import a1111_engine
    from asnam.engines.comfyui import comfy_engine
    import httpx

    for url in (f"{comfy_engine.base_url}/interrupt", f"{a1111_engine.base_url}/sdapi/v1/interrupt"):
        try:
            httpx.post(url, timeout=3.0)
        except Exception:
            continue
    return {"ok": True, "cancelled": True}


def image_status() -> dict[str, Any]:
    config = get_config()
    from asnam.engines.a1111 import a1111_engine
    from asnam.engines.comfyui import comfy_engine

    catalog = scan_image_models(config.data_dir)
    return {
        "comfyui": comfy_engine.status(config),
        "a1111": a1111_engine.status(),
        "scheduler": scheduler.status(),
        "models": catalog,
        "vision_model_available": False,
        "visual_verification": False,
        "notes": [
            "Image verification checks file format, dimensions, and hashes only.",
            "No vision-capable model is installed, so visual content is not judged.",
            "ControlNet and LoRA workflows are available when matching local weights exist.",
        ],
    }


def _resolve_checkpoint(workflow: dict[str, Any]) -> dict[str, Any]:
    config = get_config()
    catalog = scan_image_models(config.data_dir)
    requested = workflow.get("checkpoint")
    if requested:
        found = find_image_model(config.data_dir, str(requested), "checkpoint")
        if found is None:
            raise FileNotFoundError(f"Checkpoint not found: {requested}")
        return found
    if not catalog["checkpoint"]:
        raise FileNotFoundError("No local image checkpoint was found.")
    return catalog["checkpoint"][0]


def _require_optional_weights(workflow: dict[str, Any]) -> None:
    config = get_config()
    if workflow.get("lora"):
        found = find_image_model(config.data_dir, str(workflow["lora"]), "lora")
        if found is None:
            raise FileNotFoundError("The requested LoRA is not installed locally.")
        workflow["lora"] = found["path"]
    if workflow.get("controlnet"):
        found = find_image_model(config.data_dir, str(workflow["controlnet"]), "controlnet")
        if found is None:
            raise FileNotFoundError("The requested ControlNet model is not installed locally.")
        workflow["controlnet"] = found["path"]


def generate_image(
    kind: str,
    params: dict[str, Any],
    *,
    approved: bool = False,
    project: str = "default",
    prefer_backend: str | None = None,
    release_after: bool = True,
) -> dict[str, Any]:
    permission = "image_edit" if kind in EDIT_KINDS else "image_generate"
    require_permission(permission, approved=approved)
    _cancel.clear()
    config = get_config()
    output_dir = (config.assets_dir / project / "generated").resolve()
    if not output_dir.is_relative_to(config.assets_dir.resolve()):
        raise ValueError("Image project path is outside the asset library.")
    workflow = build_workflow(kind, params)
    _require_optional_weights(workflow)
    checkpoint = _resolve_checkpoint(workflow)
    workflow["checkpoint"] = checkpoint["id"]
    if not workflow.get("_client_id"):
        import uuid

        workflow["_client_id"] = str(uuid.uuid4())
    config = get_config()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    workflow_path = config.workflows_dir / f"{stamp}-{kind}.json"
    workflow_path.write_text(json.dumps(workflow, indent=2), encoding="utf-8")

    slot = scheduler.prepare_image(prefer=prefer_backend or "comfyui")
    adapter = select_adapter(slot.get("backend") or prefer_backend)
    from asnam.image.preview import image_preview_watcher

    image_preview_watcher.start(
        backend=adapter.name,
        steps=int(workflow.get("steps") or 20),
        client_id=str(workflow.get("_client_id") or ""),
    )
    try:
        generated = adapter.generate(workflow, checkpoint, output_dir)
    finally:
        image_preview_watcher.stop()
        if release_after:
            scheduler.release_image()

    path = Path(generated["path"])
    inspection = inspect_image_file(path)
    session = session_factory()
    try:
        asset = register_file(
            session,
            path,
            project=project,
            kind="generated",
            name=path.name,
            metadata={
                "workflow": workflow,
                "backend": generated["backend"],
                "inspection": inspection,
                "checkpoint": checkpoint["filename"],
            },
        )
    finally:
        session.close()
    return {
        "ok": True,
        "workflow_path": str(workflow_path),
        "backend": generated["backend"],
        "checkpoint": checkpoint,
        "path": str(path),
        "inspection": inspection,
        "asset": asset,
        "visual_verification": False,
        "scheduler": scheduler.status(),
        "preview": __import__("asnam.preview.store", fromlist=["preview_store"]).preview_store.snapshot("image"),
    }

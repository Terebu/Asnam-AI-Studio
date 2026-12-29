"""Modular vision inspection. File checks are never treated as visual understanding."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from asnam.config import get_config
from asnam.image.inspect import inspect_image_file


class VisionEngine:
    def status(self) -> dict[str, Any]:
        models = self.local_models()
        return {
            "available": bool(models),
            "models": models,
            "visual_verification": False,
            "note": (
                "A vision-capable model is required before composition, defects, or screenshot meaning can be judged. "
                "Format, dimensions, and hashes are file checks only."
            ),
        }

    def local_models(self) -> list[dict[str, Any]]:
        folder = get_config().models_dir / "vision"
        if not folder.is_dir():
            return []
        found = []
        for path in sorted(folder.glob("*")):
            if path.suffix.lower() in {".gguf", ".safetensors", ".onnx"}:
                found.append({"id": path.stem, "path": str(path), "filename": path.name})
        return found

    def inspect(self, path: Path) -> dict[str, Any]:
        file_report = inspect_image_file(path)
        status = self.status()
        return {
            "path": str(path),
            "file_inspection": file_report,
            "vision_model_available": status["available"],
            "visual_verification": False,
            "visual_findings": [],
            "note": status["note"]
            if not status["available"]
            else "A local vision model is present, but this build still refuses to claim visual verification until a real inspection run is recorded.",
        }


vision_engine = VisionEngine()

"""Objective image inspection. This is not visual understanding."""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any


def inspect_image_file(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    info: dict[str, Any] = {
        "path": str(path),
        "bytes": len(data),
        "format": None,
        "width": None,
        "height": None,
        "vision_model_used": False,
        "visual_verification": False,
    }
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        width, height = struct.unpack(">II", data[16:24])
        info.update({"format": "png", "width": int(width), "height": int(height)})
    elif data[:2] == b"\xff\xd8":
        info["format"] = "jpeg"
        index = 2
        while index + 9 < len(data):
            if data[index] != 0xFF:
                break
            marker = data[index + 1]
            if marker in {0xC0, 0xC1, 0xC2}:
                height, width = struct.unpack(">HH", data[index + 5 : index + 9])
                info.update({"width": int(width), "height": int(height)})
                break
            length = struct.unpack(">H", data[index + 2 : index + 4])[0]
            index += 2 + length
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        info["format"] = "webp"
    else:
        raise ValueError("File is not a recognized PNG, JPEG, or WebP image.")
    return info

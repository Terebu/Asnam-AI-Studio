"""Minimal GGUF metadata reader.

Only the header key/value table is parsed. Tensor data is never executed.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any


GGUF_MAGIC = b"GGUF"

# GGUF value types
_UINT8, _INT8, _UINT16, _INT16, _UINT32, _INT32 = 0, 1, 2, 3, 4, 5
_FLOAT32, _BOOL, _STRING, _ARRAY, _UINT64, _INT64, _FLOAT64 = 6, 7, 8, 9, 10, 11, 12


class GgufError(ValueError):
    """Raised when a file is not a readable GGUF header."""


def _read_exact(handle, size: int) -> bytes:
    data = handle.read(size)
    if len(data) != size:
        raise GgufError("Unexpected end of GGUF header.")
    return data


def _read_string(handle) -> str:
    (length,) = struct.unpack("<Q", _read_exact(handle, 8))
    if length > 16_000_000:
        raise GgufError("GGUF string is unreasonably large.")
    return _read_exact(handle, length).decode("utf-8", errors="replace")


def _read_value(handle, value_type: int) -> Any:
    if value_type == _UINT8:
        return struct.unpack("<B", _read_exact(handle, 1))[0]
    if value_type == _INT8:
        return struct.unpack("<b", _read_exact(handle, 1))[0]
    if value_type == _UINT16:
        return struct.unpack("<H", _read_exact(handle, 2))[0]
    if value_type == _INT16:
        return struct.unpack("<h", _read_exact(handle, 2))[0]
    if value_type == _UINT32:
        return struct.unpack("<I", _read_exact(handle, 4))[0]
    if value_type == _INT32:
        return struct.unpack("<i", _read_exact(handle, 4))[0]
    if value_type == _FLOAT32:
        return struct.unpack("<f", _read_exact(handle, 4))[0]
    if value_type == _BOOL:
        return struct.unpack("<?", _read_exact(handle, 1))[0]
    if value_type == _STRING:
        return _read_string(handle)
    if value_type == _UINT64:
        return struct.unpack("<Q", _read_exact(handle, 8))[0]
    if value_type == _INT64:
        return struct.unpack("<q", _read_exact(handle, 8))[0]
    if value_type == _FLOAT64:
        return struct.unpack("<d", _read_exact(handle, 8))[0]
    if value_type == _ARRAY:
        (item_type,) = struct.unpack("<I", _read_exact(handle, 4))
        (count,) = struct.unpack("<Q", _read_exact(handle, 8))
        if count > 1_000_000:
            raise GgufError("GGUF array is unreasonably large.")
        return [_read_value(handle, item_type) for _ in range(count)]
    raise GgufError(f"Unsupported GGUF value type: {value_type}")


def read_gguf_metadata(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        magic = _read_exact(handle, 4)
        if magic != GGUF_MAGIC:
            raise GgufError(f"{path.name} is not a GGUF file.")
        version, tensor_count, kv_count = struct.unpack("<IQQ", _read_exact(handle, 20))
        if kv_count > 100_000:
            raise GgufError("GGUF metadata table is unreasonably large.")
        metadata: dict[str, Any] = {
            "gguf_version": version,
            "tensor_count": tensor_count,
        }
        for _ in range(kv_count):
            key = _read_string(handle)
            (value_type,) = struct.unpack("<I", _read_exact(handle, 4))
            metadata[key] = _read_value(handle, value_type)
        return metadata


def architecture_of(metadata: dict[str, Any], filename: str = "") -> str:
    architecture = metadata.get("general.architecture")
    if isinstance(architecture, str) and architecture.strip():
        return architecture.strip().lower()
    lowered = filename.lower()
    for family in ("qwen", "llama", "gemma", "mistral", "phi", "deepseek"):
        if family in lowered:
            return family
    return "unknown"


def context_length_of(metadata: dict[str, Any]) -> int | None:
    architecture = metadata.get("general.architecture")
    keys = []
    if isinstance(architecture, str):
        keys.append(f"{architecture}.context_length")
    keys.extend(key for key in metadata if key.endswith(".context_length"))
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, int) and value > 0:
            return value
    return None


def block_count_of(metadata: dict[str, Any]) -> int | None:
    architecture = metadata.get("general.architecture")
    keys = []
    if isinstance(architecture, str):
        keys.append(f"{architecture}.block_count")
    keys.extend(key for key in metadata if key.endswith(".block_count"))
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, int) and value > 0:
            return value
    return None

"""Parse native and fallback Qwen tool calls without rewriting model text."""

from __future__ import annotations

import json
import re
from typing import Any

_TOOL_CALL_BLOCK = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.DOTALL | re.IGNORECASE)


def _as_arguments(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        raw = value.get("raw")
        if set(value) == {"raw"} and isinstance(raw, str):
            return _as_arguments(raw)
        return value
    if isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            start = text.find("{")
            end = text.rfind("}")
            if start >= 0 and end > start:
                try:
                    parsed = json.loads(text[start : end + 1])
                except json.JSONDecodeError:
                    return {"raw": value}
            else:
                return {"raw": value}
        if isinstance(parsed, dict):
            return parsed
        return {"value": parsed}
    return {}


def normalize_tool_call(item: dict[str, Any], index: int = 0) -> dict[str, Any] | None:
    function = item.get("function") if isinstance(item.get("function"), dict) else item
    name = str(function.get("name") or item.get("name") or "").strip()
    if not name:
        return None
    arguments = _as_arguments(function.get("arguments") if "arguments" in function else item.get("arguments"))
    call_id = str(item.get("id") or f"call_{index}")
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": arguments},
        "name": name,
        "arguments": arguments,
    }


def merge_stream_tool_calls(collected: dict[int, dict[str, Any]], deltas: list[dict[str, Any]]) -> None:
    for delta in deltas:
        index = int(delta.get("index") or 0)
        current = collected.setdefault(
            index,
            {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
        )
        if delta.get("id"):
            current["id"] = str(delta["id"])
        function = delta.get("function") or {}
        if function.get("name"):
            current["function"]["name"] = str(function["name"])
        if function.get("arguments"):
            current["function"]["arguments"] = str(current["function"].get("arguments") or "") + str(function["arguments"])


def finalize_stream_tool_calls(collected: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    calls = []
    for index in sorted(collected):
        normalized = normalize_tool_call(collected[index], index)
        if normalized:
            calls.append(normalized)
    return calls


def parse_tool_calls_from_text(text: str) -> list[dict[str, Any]]:
    calls = []
    for index, match in enumerate(_TOOL_CALL_BLOCK.finditer(text or "")):
        raw = match.group(1).strip()
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            normalized = normalize_tool_call(payload, index)
            if normalized:
                calls.append(normalized)
    return calls


def strip_tool_call_markup(text: str) -> str:
    cleaned = _TOOL_CALL_BLOCK.sub("", text or "")
    return cleaned.strip()

"""Verify task completion with tests, files, compilation, or commands."""

from __future__ import annotations

import base64
import os
import py_compile
import subprocess
import sys
from pathlib import Path
from typing import Any

from asnam.core.paths import PathValidationError, ensure_within_roots
from asnam.image.inspect import inspect_image_file


class VerificationError(ValueError):
    """Raised when an acceptance criterion is malformed."""


def normalize_criterion(criterion: dict[str, Any]) -> dict[str, Any]:
    """Accept common model aliases without inventing a task-specific plan."""
    item = dict(criterion or {})
    kind = str(item.get("type") or "").strip()
    if not kind:
        if "file_contains" in item or item.get("text") or item.get("content"):
            kind = "file_contains"
        elif "file_exists" in item or item.get("path") or item.get("file_path") or item.get("file"):
            kind = "file_exists"
        elif "command" in item or "command_output" in item:
            kind = "command_succeeds"
    if kind in {"file", "exists"}:
        kind = "file_exists"
    if kind in {"command", "command_output", "command_result", "command_output_contains"} or kind.startswith("command_"):
        kind = "command_succeeds"
    item["type"] = kind
    if kind in {"file_exists", "file_contains", "file_equals", "python_compiles", "image_exists", "image_dimensions"}:
        path = item.get("path") or item.get("file_path")
        if not path and isinstance(item.get("file_exists"), str):
            path = item.get("file_exists")
        if not path and isinstance(item.get("file"), str):
            path = item.get("file")
        if path:
            item["path"] = path
    if kind == "file_contains":
        needle = item.get("text") or item.get("content")
        if not needle and isinstance(item.get("file_contains"), str):
            needle = item.get("file_contains")
        if needle:
            item["text"] = needle
    return item


def _resolve(workspace: Path, raw: str) -> Path:
    candidate = (workspace / raw).resolve() if not Path(raw).is_absolute() else Path(raw).resolve()
    return ensure_within_roots(candidate, [workspace])


def verify_criterion(workspace: Path, criterion: dict[str, Any]) -> dict[str, Any]:
    criterion = normalize_criterion(criterion)
    kind = str(criterion.get("type") or "").strip()
    if not kind:
        raise VerificationError("Each acceptance criterion needs a type.")

    try:
        if kind == "file_exists":
            path = _resolve(workspace, str(criterion["path"]))
            ok = path.is_file()
            return {"type": kind, "ok": ok, "path": str(path), "detail": "found" if ok else "missing"}

        if kind == "file_contains":
            path = _resolve(workspace, str(criterion["path"]))
            needle = str(criterion.get("text") or "")
            if not path.is_file():
                return {"type": kind, "ok": False, "path": str(path), "detail": "missing"}
            text = path.read_text(encoding="utf-8", errors="replace")
            ok = needle in text
            return {
                "type": kind,
                "ok": ok,
                "path": str(path),
                "detail": "matched" if ok else "text not found",
            }

        if kind == "file_equals":
            path = _resolve(workspace, str(criterion["path"]))
            expected = str(criterion.get("text") or "")
            if not path.is_file():
                return {"type": kind, "ok": False, "path": str(path), "detail": "missing"}
            actual = path.read_text(encoding="utf-8", errors="replace")
            ok = actual == expected
            return {"type": kind, "ok": ok, "path": str(path), "detail": "matched" if ok else "content differs"}

        if kind == "python_compiles":
            path = _resolve(workspace, str(criterion["path"]))
            if not path.is_file():
                return {"type": kind, "ok": False, "path": str(path), "detail": "missing"}
            try:
                py_compile.compile(str(path), doraise=True)
            except py_compile.PyCompileError as exc:
                return {"type": kind, "ok": False, "path": str(path), "detail": str(exc)}
            return {"type": kind, "ok": True, "path": str(path), "detail": "compiled"}

        if kind == "command_succeeds":
            command = str(criterion.get("command") or "").strip()
            if not command:
                raise VerificationError("command_succeeds requires a command.")
            timeout = int(criterion.get("timeout_s") or 60)
            if os.name == "nt":
                wrapped = (
                    "$ProgressPreference = 'SilentlyContinue'; "
                    "$PSDefaultParameterValues['Get-Content:Encoding'] = 'utf8'; "
                    "[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false); "
                    "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
                    "$OutputEncoding = [Console]::OutputEncoding; "
                    + command
                )
                encoded = base64.b64encode(wrapped.encode("utf-16le")).decode("ascii")
                completed = subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                    cwd=str(workspace),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    check=False,
                )
            else:
                completed = subprocess.run(
                    command,
                    cwd=str(workspace),
                    shell=True,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    check=False,
                )
            ok = completed.returncode == 0
            output = (completed.stdout or "") + (completed.stderr or "")
            expect = criterion.get("stdout_contains") or criterion.get("text")
            if ok and expect:
                ok = str(expect) in output
            return {
                "type": kind,
                "ok": ok,
                "command": command,
                "returncode": completed.returncode,
                "detail": output[-2000:],
            }

        if kind == "image_exists":
            path = _resolve(workspace, str(criterion["path"]))
            if not path.is_file():
                return {"type": kind, "ok": False, "path": str(path), "detail": "missing"}
            try:
                info = inspect_image_file(path)
            except ValueError as exc:
                return {"type": kind, "ok": False, "path": str(path), "detail": str(exc)}
            return {
                "type": kind,
                "ok": True,
                "path": str(path),
                "detail": info,
                "visual_verification": False,
            }

        if kind == "image_dimensions":
            path = _resolve(workspace, str(criterion["path"]))
            if not path.is_file():
                return {"type": kind, "ok": False, "path": str(path), "detail": "missing"}
            info = inspect_image_file(path)
            width = criterion.get("width")
            height = criterion.get("height")
            ok = True
            if width is not None and info.get("width") != int(width):
                ok = False
            if height is not None and info.get("height") != int(height):
                ok = False
            return {
                "type": kind,
                "ok": ok,
                "path": str(path),
                "detail": info,
                "visual_verification": False,
            }

        if kind == "pytest":
            target = str(criterion.get("path") or ".")
            path = _resolve(workspace, target) if target != "." else workspace
            timeout = int(criterion.get("timeout_s") or 120)
            completed = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", str(path)],
                cwd=str(workspace),
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            output = (completed.stdout or "") + (completed.stderr or "")
            return {
                "type": kind,
                "ok": completed.returncode == 0,
                "returncode": completed.returncode,
                "detail": output[-2000:],
            }
    except PathValidationError as exc:
        return {"type": kind, "ok": False, "detail": str(exc)}
    except subprocess.TimeoutExpired:
        return {"type": kind, "ok": False, "detail": "verification command timed out"}
    except KeyError as exc:
        raise VerificationError(f"Missing field {exc} for criterion {kind}") from exc

    raise VerificationError(f"Unknown verification type: {kind}")


def verify_all(workspace: Path, criteria: list[dict[str, Any]]) -> dict[str, Any]:
    if not criteria:
        return {
            "ok": False,
            "reason": "No objective acceptance criteria were provided. A language-model statement is not enough.",
            "results": [],
        }
    results = [verify_criterion(workspace, item) for item in criteria]
    ok = all(item.get("ok") for item in results)
    return {
        "ok": ok,
        "reason": "All acceptance criteria passed." if ok else "One or more acceptance criteria failed.",
        "results": results,
    }

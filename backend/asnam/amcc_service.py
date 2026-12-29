"""Read-only technical audit adapter for bundled AMCC v0.1.0."""
from __future__ import annotations

from pathlib import Path
from threading import Lock
from typing import Any
import tempfile

from asnam.agent.permissions import PermissionDenied, require_permission, require_root
from asnam.config import get_config
from asnam.vendor.amcc.engine import scan
from asnam.vendor.amcc.model import Limits, Settings
from asnam.vendor.amcc.reporting import groups, ordered, payload

ARCHIVES = {".zip", ".apk", ".ipa", ".rpa"}
PLATFORMS = {"all", "windows", "android", "ios"}
KINDS = {"auto", "mod", "full"}
RENPY_VERSIONS = {"7.x", "7.4.11", "7.8", "8.x", "8.3", "8.4.1", "8.5"}
_scan_lock = Lock()


class ScanBusyError(RuntimeError):
    """Only one AMCC scan is allowed to use the disk and CPU at once."""


def _checked_path(raw: str, workspace: Path | None, *, directory_only: bool = False) -> Path:
    if not raw or len(raw) > 2048 or any(ord(char) < 32 for char in raw):
        raise ValueError("Enter a valid local path.")
    # Reject UNC, device paths and Windows ADS, even before resolution.
    normalized = raw.replace("\\", "/")
    if normalized.startswith("//") or ":" in normalized[2:]:
        raise ValueError("AMCC accepts ordinary local paths only (no network/device paths or alternate streams).")
    candidate = Path(raw).expanduser()
    if ".." in candidate.parts:
        raise ValueError("Parent-directory traversal is not allowed.")
    if not candidate.is_absolute():
        if ":" in normalized:
            raise ValueError("Drive-relative paths are not allowed.")
        if workspace is None:
            raise ValueError("Enter the full local path to your project, archive or SDK.")
        candidate = workspace / candidate
    try:
        resolved = require_root(candidate)
    except PermissionDenied as exc:
        # A one-shot approval cannot widen the configured roots; do not make
        # the ordinary chat repeatedly request the same impossible approval.
        raise ValueError(f"AMCC input outside allowed filesystem roots. Configure the correct project in Permissions. {exc}") from exc
    if resolved == Path(resolved.anchor):
        raise ValueError("Select a specific Ren'Py project or archive rather than an entire drive.")
    if not resolved.exists():
        raise FileNotFoundError(f"AMCC input not found: {resolved}")
    if directory_only and not resolved.is_dir():
        raise ValueError("Select a directory.")
    if not resolved.is_dir() and (not resolved.is_file() or resolved.suffix.lower() not in ARCHIVES):
        raise ValueError("Select a Ren'Py project directory or ZIP/APK/IPA/RPA archive.")
    return resolved


def run_amcc_scan(
    source: str,
    *,
    platform: str = "all",
    renpy: str = "8.4.1",
    kind: str = "auto",
    verify_hashes: bool = True,
    base_game: str | None = None,
    sdk: str | None = None,
    traceback_text: str | None = None,
    workspace: Path | None = None,
    approved: bool = False,
    compact: bool = False,
) -> dict[str, Any]:
    if platform not in PLATFORMS or kind not in KINDS or renpy not in RENPY_VERSIONS:
        raise ValueError("Unknown AMCC target or project type.")
    if traceback_text is not None and len(traceback_text.encode("utf-8")) > 1_048_576:
        raise ValueError("Traceback exceeds the 1 MiB limit.")
    require_permission("filesystem", approved=approved)
    project = _checked_path(source, workspace)
    base = _checked_path(base_game, workspace) if base_game else None
    sdk_path = _checked_path(sdk, workspace, directory_only=True) if sdk else None
    data_root = get_config().data_dir.resolve()
    scratch = (data_root / "cache" / "amcc").resolve()
    if not scratch.is_relative_to(data_root):
        raise ValueError("AMCC temporary directory must remain inside local Studio data.")
    for input_path in (project, base, sdk_path):
        if input_path and input_path.is_dir() and scratch.is_relative_to(input_path):
            raise ValueError("Select a project that does not contain Studio's temporary data directory.")
    if not _scan_lock.acquire(blocking=False):
        raise ScanBusyError("Another AMCC scan is running. Please wait for it to finish.")
    try:
        scratch.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="scan-", dir=scratch) as temporary:
            settings = Settings(
                platform=platform, renpy=renpy, kind=kind, verify_hashes=verify_hashes,
                base_game=str(base) if base else None, sdk=str(sdk_path) if sdk_path else None,
                limits=Limits(max_files=30_000, max_total_bytes=8 * 1024**3,
                              max_text_bytes=4 * 1024**2, max_index_bytes=16 * 1024**2,
                              max_seconds=120, max_findings=8_000, max_interpreter_steps=300_000),
                temp_dir=temporary,
            )
            report = scan(project, settings, traceback_text=traceback_text)
        # The scratch path no longer exists and should not be included in exported reports.
        report.settings.temp_dir = None
        if not compact:
            return payload(report)
        # Small enough for the chat tool context, with the highest-severity evidence first.
        findings = ordered(report)
        top = [f for f in findings if f.severity in {"CRITICAL", "ERROR"}]
        if not top:
            top = [f for f in findings if f.severity in {"WARNING", "UNVERIFIED"}]
        highlights = [f"{f.severity} {f.file}:{f.line or '-'} {f.check}: {f.reason}"[:225] for f in top[:2]]
        return {
            "scanner": "AMCC v0.1.0 (real static scan)", "complete": report.complete,
            "counts": report.counts(), "platform": platform,
            "findings": highlights, "root_cause_groups": len(groups(report)),
            "limitation": "No device launch or compatibility certificate. Open AMCC in Studio for the full findings; no files were changed.",
        }
    finally:
        _scan_lock.release()

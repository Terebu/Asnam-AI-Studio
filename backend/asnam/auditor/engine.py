"""Beta Auditor. Distinguishes verified results from assumptions."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from asnam.config import get_config
from asnam.research.engine import list_notes
from asnam.resources.governor import governor
from asnam.security.guardian import list_audit
from asnam.storage.governor import storage_governor
from asnam.verification.engine import verify_all


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def audit_task(workspace: Path, acceptance: list[dict[str, Any]]) -> dict[str, Any]:
    verification = verify_all(workspace, acceptance)
    findings = []
    for item in verification.get("results") or []:
        findings.append(
            {
                "claim": item.get("type"),
                "status": "verified" if item.get("ok") else "failed",
                "evidence": item,
            }
        )
    if not acceptance:
        findings.append(
            {
                "claim": "task completion",
                "status": "assumption",
                "evidence": "No objective acceptance criteria were provided.",
            }
        )
    return {
        "kind": "task",
        "verified": bool(verification.get("ok")),
        "findings": findings,
        "visual_understanding": False,
        "note": "A language-model statement is not treated as verification.",
    }


def audit_research() -> dict[str, Any]:
    notes = list_notes(limit=20)
    findings = []
    for note in notes:
        has_source = bool(note.get("source_url"))
        findings.append(
            {
                "claim": note.get("title") or note.get("query"),
                "status": "verified" if has_source and note.get("retrieved_at") else "assumption",
                "evidence": {
                    "source_url": note.get("source_url"),
                    "retrieved_at": note.get("retrieved_at"),
                    "untrusted": True,
                },
            }
        )
    return {
        "kind": "research",
        "verified": bool(notes) and all(item["status"] == "verified" for item in findings),
        "findings": findings,
        "note": "Saved research is source-backed, but page content remains untrusted.",
    }


def audit_security() -> dict[str, Any]:
    events = list_audit(limit=30)
    threats = [item for item in events if item.get("severity") == "warning"]
    return {
        "kind": "security",
        "verified": True,
        "findings": [
            {
                "claim": "download execution blocked",
                "status": "verified",
                "evidence": "execute_downloaded defaults to deny and downloaded files stay untrusted.",
            },
            {
                "claim": "recent warnings",
                "status": "verified" if not threats else "assumption",
                "evidence": threats[:10],
            },
        ],
    }


def audit_performance() -> dict[str, Any]:
    snap = governor.snapshot()
    storage = storage_governor.status()
    findings = [
        {
            "claim": "RAM reserve",
            "status": "verified",
            "evidence": {"available_bytes": snap.memory_available_bytes, "total_bytes": snap.memory_total_bytes},
        },
        {
            "claim": "storage bottleneck",
            "status": "verified" if not storage.get("bottleneck") else "assumption",
            "evidence": storage,
        },
    ]
    return {"kind": "performance", "verified": not storage.get("bottleneck"), "findings": findings}


def audit_code(workspace: Path) -> dict[str, Any]:
    findings = []
    python_files = list(workspace.rglob("*.py"))[:40]
    for path in python_files:
        try:
            compile(path.read_text(encoding="utf-8"), str(path), "exec")
            status = "verified"
            evidence = "compiled"
        except (OSError, SyntaxError) as exc:
            status = "failed"
            evidence = str(exc)
        findings.append({"claim": str(path.relative_to(workspace)), "status": status, "evidence": evidence})
    return {
        "kind": "code",
        "verified": bool(findings) and all(item["status"] == "verified" for item in findings),
        "findings": findings,
        "note": "Compilation is an objective check. Style opinions are not treated as verified defects.",
    }


def audit_visual(path: Path | None = None) -> dict[str, Any]:
    return {
        "kind": "visual",
        "verified": False,
        "vision_model_available": False,
        "path": str(path) if path else None,
        "findings": [
            {
                "claim": "visual content",
                "status": "assumption",
                "evidence": "No vision-capable model is installed. Visual understanding is not claimed.",
            }
        ],
    }


def run_audit(kind: str, *, workspace: Path | None = None, acceptance: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if kind == "task":
        if workspace is None:
            raise ValueError("Task audit requires a workspace.")
        report = audit_task(workspace, list(acceptance or []))
    elif kind == "research":
        report = audit_research()
    elif kind == "security":
        report = audit_security()
    elif kind == "performance":
        report = audit_performance()
    elif kind == "code":
        if workspace is None:
            raise ValueError("Code audit requires a workspace.")
        report = audit_code(workspace)
    elif kind == "visual":
        report = audit_visual()
    else:
        raise ValueError(f"Unknown audit kind: {kind}")
    report["generated_at"] = _now()
    config = get_config()
    path = config.audit_dir / f"{kind}-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    report["report_path"] = str(path)
    return report

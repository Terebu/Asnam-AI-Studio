"""Persistent project asset library with hash-based reuse."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from asnam.config import get_config
from asnam.core.models import AssetRecord

ASSET_KINDS = {
    "background",
    "character_sprite",
    "sketch",
    "reference",
    "illustration",
    "audio",
    "document",
    "remote_link",
    "generated",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def asset_to_dict(row: AssetRecord) -> dict[str, Any]:
    try:
        metadata = json.loads(row.metadata_json or "{}")
    except json.JSONDecodeError:
        metadata = {}
    return {
        "id": row.id,
        "project": row.project,
        "kind": row.kind,
        "name": row.name,
        "path": row.path,
        "source_url": row.source_url,
        "sha256": row.sha256,
        "license": row.license,
        "attribution": row.attribution,
        "metadata": metadata,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def find_by_hash(session: Session, digest: str) -> AssetRecord | None:
    if not digest:
        return None
    return session.query(AssetRecord).filter(AssetRecord.sha256 == digest).first()


def find_by_url(session: Session, url: str) -> AssetRecord | None:
    if not url:
        return None
    return session.query(AssetRecord).filter(AssetRecord.source_url == url).first()


def list_assets(session: Session, project: str | None = None) -> list[dict[str, Any]]:
    query = session.query(AssetRecord).order_by(AssetRecord.id.desc())
    if project:
        query = query.filter(AssetRecord.project == project)
    return [asset_to_dict(row) for row in query.all()]


def register_file(
    session: Session,
    source: Path,
    *,
    project: str,
    kind: str,
    name: str | None = None,
    source_url: str = "",
    license_name: str = "",
    attribution: str = "",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if kind not in ASSET_KINDS:
        raise ValueError(f"Unknown asset kind: {kind}")
    if not source.is_file():
        raise FileNotFoundError(f"Asset file not found: {source}")
    digest = sha256_file(source)
    existing = find_by_hash(session, digest)
    if existing is not None:
        return asset_to_dict(existing)
    config = get_config()
    dest_dir = (config.assets_dir / project / kind).resolve()
    if not dest_dir.is_relative_to(config.assets_dir.resolve()):
        raise ValueError("Asset project is outside the asset library.")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{digest[:16]}-{source.name}"
    if source.resolve() != dest.resolve():
        shutil.copy2(source, dest)
    row = AssetRecord(
        project=project,
        kind=kind,
        name=name or source.name,
        path=str(dest),
        source_url=source_url,
        sha256=digest,
        license=license_name,
        attribution=attribution,
        metadata_json=json.dumps(metadata or {}),
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return asset_to_dict(row)


def register_remote_link(
    session: Session,
    *,
    project: str,
    url: str,
    name: str,
    license_name: str = "",
    attribution: str = "",
) -> dict[str, Any]:
    existing = find_by_url(session, url)
    if existing is not None:
        return asset_to_dict(existing)
    row = AssetRecord(
        project=project,
        kind="remote_link",
        name=name,
        path="",
        source_url=url,
        sha256="",
        license=license_name,
        attribution=attribution,
        metadata_json="{}",
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return asset_to_dict(row)


def detect_renpy_project(workspace: Path) -> dict[str, Any]:
    game = workspace / "game"
    markers = {
        "is_renpy": game.is_dir() and ((game / "script.rpy").exists() or any(game.glob("*.rpy"))),
        "game_dir": str(game) if game.is_dir() else None,
        "images_dir": str(game / "images") if (game / "images").exists() else None,
        "audio_dir": str(game / "audio") if (game / "audio").exists() else None,
    }
    return markers

"""Local media endpoints. Uploaded media is isolated under opaque attachment IDs."""
from __future__ import annotations

from pathlib import Path
import json
import shutil
import uuid
import re

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from asnam.agent.permissions import PermissionAsk, PermissionDenied
from asnam.media.engine import ALLOWED_EXT, MAX_BYTES, analyze_media, analyze_upload, media_status, upload_directory

router = APIRouter()

class MediaRequest(BaseModel):
    path: str | None = Field(default=None, max_length=2048)
    upload_id: str | None = Field(default=None, max_length=32)
    approved: bool = False

@router.get('/media/status')
def status():
    return media_status()

@router.post('/media/analyze')
def analyze(request: MediaRequest):
    try:
        if bool(request.path) == bool(request.upload_id):
            raise ValueError('Specify exactly one local path or attachment ID.')
        if request.upload_id:
            return analyze_upload(request.upload_id)
        return analyze_media(request.path or '', approved=request.approved)
    except PermissionAsk as exc:
        raise HTTPException(409, detail={'permission': exc.permission, 'detail': str(exc), 'ask': True}) from exc
    except PermissionDenied as exc:
        raise HTTPException(403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, detail='Media file or attachment not found.') from exc
    except RuntimeError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(400, detail=str(exc)) from exc

@router.post('/media/upload')
async def upload(request: Request, filename: str):
    name = filename.strip()
    if re.fullmatch(r'(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])', name.split('.')[0]) or len(name)>200 or not name or any(ord(c)<32 for c in name) or '/' in name or '\\' in name or ':' in name or name.endswith(('.', ' ')) or Path(name).suffix.lower() not in ALLOWED_EXT:
        raise HTTPException(400, detail='Invalid or unsupported media filename.')
    root = upload_directory()
    length = request.headers.get('content-length')
    if length is not None:
        try:
            if not 0 < int(length) <= MAX_BYTES:
                raise ValueError()
        except ValueError:
            raise HTTPException(413, detail='Media must be between 1 byte and 128 MiB.')
    if shutil.disk_usage(root).free < MAX_BYTES + 512 * 1024 * 1024:
        raise HTTPException(507, detail='Insufficient free disk space.')
    upload_id = uuid.uuid4().hex
    folder = root / upload_id
    folder.mkdir()
    payload_dir = folder / 'payload'
    payload_dir.mkdir()
    target = payload_dir / name
    size = 0
    try:
        with target.open('xb') as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(413, detail='Media exceeds 128 MiB.')
                f.write(chunk)
        if size == 0:
            raise HTTPException(400, detail='Empty media file.')
        (folder / 'manifest.json').write_text(json.dumps({'filename': name, 'size': size}, ensure_ascii=False), encoding='utf-8')
        return {'upload_id': upload_id, 'filename': name, 'bytes': size}
    except BaseException:
        target.unlink(missing_ok=True)
        payload_dir.rmdir()
        (folder / 'manifest.json').unlink(missing_ok=True)
        folder.rmdir()
        raise



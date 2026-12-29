"""Manual AMCC scanning API. Requests are local and governed by filesystem policy."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Literal

from asnam.agent.permissions import PermissionAsk, PermissionDenied
from asnam.amcc_service import ScanBusyError, run_amcc_scan

router = APIRouter()


class AMCCRequest(BaseModel):
    source: str = Field(min_length=1, max_length=2048)
    platform: Literal["all", "windows", "android", "ios"] = "all"
    renpy: str = "8.4.1"
    kind: Literal["auto", "mod", "full"] = "auto"
    verify_hashes: bool = True
    base_game: str | None = Field(default=None, max_length=2048)
    sdk: str | None = Field(default=None, max_length=2048)
    traceback_text: str | None = Field(default=None, max_length=1_048_576)
    approved: bool = False


@router.post("/amcc/scan")
def scan_project(request: AMCCRequest):
    try:
        return run_amcc_scan(**request.model_dump())
    except PermissionAsk as exc:
        raise HTTPException(409, detail={"permission": exc.permission, "detail": str(exc), "ask": True}) from exc
    except PermissionDenied as exc:
        raise HTTPException(403, detail=str(exc)) from exc
    except ScanBusyError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, detail=str(exc)) from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(400, detail=str(exc)) from exc

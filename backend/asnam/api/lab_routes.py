"""Local, user-controlled prompt improvement lab API."""
from __future__ import annotations

from typing import Literal, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from asnam.lab.service import lab
from asnam.lab.scheduling import schedule_manager

router = APIRouter()
Backend = Literal["llama.cpp", "ollama", "lmstudio"]


class Approval(BaseModel):
    approved: bool = False


class Case(BaseModel):
    input: str = Field(min_length=1, max_length=3000)
    check: Literal["exact", "contains", "excludes", "json"]
    expected: str = Field(min_length=1, max_length=1200)


class SuiteRequest(Approval):
    name: str = Field(min_length=1, max_length=120)
    baseline_prompt: str = Field(min_length=1, max_length=4000)
    cases: list[Case] = Field(min_length=1, max_length=6)


class RunRequest(Approval):
    suite_id: str = Field(min_length=1, max_length=80)
    backend: Backend = "llama.cpp"
    model_id: str = Field(min_length=1, max_length=256)
    candidate_prompt: str = Field(min_length=1, max_length=4000)


class ExperimentRequest(Approval):
    suite_id: str = Field(min_length=1, max_length=80)
    backend: Backend = "llama.cpp"
    model_id: str = Field(min_length=1, max_length=256)
    max_attempts: int = Field(default=1, ge=1, le=3)
    research_topic: str | None = Field(default=None, max_length=220)
    research_approved: bool = False


class ScheduleRequest(Approval):
    suite_id: str = Field(min_length=1, max_length=80)
    backend: Backend = "llama.cpp"
    model_id: str = Field(min_length=1, max_length=256)
    max_attempts: int = Field(default=1, ge=1, le=3, strict=True)
    interval: int = Field(ge=1, le=1051200, strict=True)
    unit: Literal["minutes", "hours", "days", "months"]


class RollbackRequest(Approval):
    backend: Backend = "llama.cpp"
    model_id: str = Field(min_length=1, max_length=256)


def error(exc: Exception) -> HTTPException:
    if isinstance(exc, PermissionError):
        return HTTPException(403, str(exc))
    if isinstance(exc, KeyError):
        return HTTPException(404, str(exc))
    if isinstance(exc, RuntimeError):
        return HTTPException(409, str(exc))
    if isinstance(exc, OSError):
        return HTTPException(500, "Local lab storage operation failed. Existing data was not overwritten.")
    return HTTPException(400, str(exc)[:500])


@router.get("/lab")
def get_lab() -> dict[str, Any]:
    try:
        return lab.list()
    except Exception as exc:
        raise error(exc) from exc


@router.post("/lab/suites")
def create_suite(payload: SuiteRequest) -> dict[str, Any]:
    try:
        return lab.add_suite(payload.name, payload.baseline_prompt, [item.model_dump() for item in payload.cases],
                             approved=payload.approved)
    except Exception as exc:
        raise error(exc) from exc


@router.post("/lab/runs")
async def start_run(payload: RunRequest) -> dict[str, Any]:
    try:
        return lab.start(payload.suite_id, payload.backend, payload.model_id, payload.candidate_prompt,
                         approved=payload.approved)
    except Exception as exc:
        raise error(exc) from exc


@router.post("/lab/experiments")
async def start_experiment(payload: ExperimentRequest) -> dict[str, Any]:
    try:
        return lab.start(payload.suite_id, payload.backend, payload.model_id, "",
                         approved=payload.approved, experiment=True, max_attempts=payload.max_attempts,
                         research_topic=payload.research_topic, research_approved=payload.research_approved)
    except Exception as exc:
        raise error(exc) from exc


@router.get("/lab/runs/{rid}")
def get_run(rid: str) -> dict[str, Any]:
    try:
        return lab.get_run(rid)
    except Exception as exc:
        raise error(exc) from exc


@router.post("/lab/runs/{rid}/cancel")
def cancel_run(rid: str) -> dict[str, Any]:
    try:
        return lab.cancel(rid)
    except Exception as exc:
        raise error(exc) from exc


@router.post("/lab/runs/{rid}/suggest")
async def suggest_prompt(rid: str, payload: Approval) -> dict[str, Any]:
    try:
        return lab.suggest(rid, approved=payload.approved)
    except Exception as exc:
        raise error(exc) from exc


@router.post("/lab/runs/{rid}/apply")
def apply_profile(rid: str, payload: Approval) -> dict[str, Any]:
    try:
        return {"profile": lab.apply(rid, approved=payload.approved)}
    except Exception as exc:
        raise error(exc) from exc


@router.get("/lab/profile")
def get_profile(backend: Backend = "llama.cpp", model_id: str = Query(min_length=1, max_length=256)) -> dict[str, Any]:
    try:
        return {"profile": lab.get_profile(backend, model_id)}
    except Exception as exc:
        raise error(exc) from exc


@router.post("/lab/profiles/rollback")
def rollback(payload: RollbackRequest) -> dict[str, Any]:
    try:
        return {"profile": lab.rollback(payload.backend, payload.model_id, approved=payload.approved)}
    except Exception as exc:
        raise error(exc) from exc


@router.get("/lab/schedule")
def get_schedule() -> dict[str, Any]:
    try:
        return schedule_manager.status()
    except Exception as exc:
        raise error(exc) from exc


@router.post("/lab/schedule")
def configure_schedule(payload: ScheduleRequest) -> dict[str, Any]:
    try:
        return schedule_manager.configure(payload.suite_id, payload.backend, payload.model_id, payload.max_attempts,
                                          payload.interval, payload.unit, approved=payload.approved)
    except Exception as exc:
        raise error(exc) from exc


@router.post("/lab/schedule/pause")
def pause_schedule(payload: Approval) -> dict[str, Any]:
    try:
        return schedule_manager.pause(approved=payload.approved)
    except Exception as exc:
        raise error(exc) from exc

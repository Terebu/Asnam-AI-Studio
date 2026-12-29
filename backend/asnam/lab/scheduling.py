"""Opt-in local recurring Lab experiments. No OS task, wakeup, internet, or catch-up run."""
from __future__ import annotations

import asyncio
import calendar
import copy
import json
import logging
import os
import tempfile
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from asnam.config import get_config
from asnam.lab.service import lab, approval, _validate_model, ACTIVE
from asnam.resources.governor import governor
from asnam.resources.scheduler import scheduler

logger = logging.getLogger("asnam.lab.schedule")
UNITS = {"minutes", "hours", "days", "months"}
MAX_FIXED_MINUTES = 730 * 24 * 60
MAX_MONTHS = 24
POLL_SECONDS = 15
LATE_GRACE_SECONDS = 90
MAX_STATE_BYTES = 100_000


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_date(value: str) -> datetime:
    date = datetime.fromisoformat(value)
    if date.tzinfo is None:
        raise ValueError("Schedule timestamp has no timezone.")
    return date.astimezone(timezone.utc)


def interval_valid(interval: int, unit: str) -> None:
    if isinstance(interval, bool) or not isinstance(interval, int) or interval < 1:
        raise ValueError("Interval must be a positive whole number.")
    if unit not in UNITS:
        raise ValueError("Interval unit must be minutes, hours, days or months.")
    if unit == "months":
        if interval > MAX_MONTHS:
            raise ValueError("Calendar-month schedules support at most 24 months.")
        return
    minutes = interval * {"minutes": 1, "hours": 60, "days": 1440}[unit]
    if not 10 <= minutes <= MAX_FIXED_MINUTES:
        raise ValueError("Choose a fixed interval from 10 minutes through 730 days.")


def add_interval(start: datetime, interval: int, unit: str) -> datetime:
    interval_valid(interval, unit)
    start = start.astimezone(timezone.utc)
    if unit != "months":
        return start + timedelta(**{unit: interval})
    month = start.month - 1 + interval
    year = start.year + month // 12
    month = month % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return start.replace(year=year, month=month, day=day)


def default_state() -> dict[str, Any]:
    return {"version": 1, "revision": None, "enabled": False, "suite_id": None,
            "backend": "llama.cpp", "model_id": None, "max_attempts": 2, "interval": 1,
            "unit": "hours", "next_due": None, "last_status": None, "last_run_id": None,
            "last_checked_at": None, "note": "Scheduling is opt-in. Studio must be running; no web research or automatic application."}


def preflight(config: dict[str, Any], include_gate: bool = True) -> tuple[str | None, str | None]:
    """Conservative read-only safety check. Never stop processes or alter permissions."""
    import psutil
    from asnam.adapters.llama_cpp import llama_adapter
    from asnam.engines.llama_cpp import engine
    from asnam.engines.comfyui import comfy_engine
    from asnam.engines.a1111 import a1111_engine
    from asnam.models.catalog import find_model
    from asnam.models.huggingface import model_manager, ACTIVE as DOWNLOAD_ACTIVE
    from asnam.tasks.manager import task_manager

    if (include_gate and scheduler._operation.locked()) or scheduler.image_busy:
        return "skipped_busy", "Another model operation is active; scheduled experiment skipped."
    try:
        if any(task.get("active") for task in task_manager.list_tasks()):
            return "skipped_busy", "An interactive Studio task is active; no work was interrupted."
        if any(job.get("status") in DOWNLOAD_ACTIVE for job in model_manager.list()):
            return "skipped_busy", "A model download is active; disk resources remain available for it."
        # Do not stop a deliberately running image engine just for an unattended lab run.
        if any(item.process is not None and item.process.poll() is None for item in (comfy_engine, a1111_engine)):
            return "skipped_busy", "An image engine is running; scheduled lab will not unload it."
        policy = dict(governor.policy)
        if policy.get("mode") == "dominance":
            return "skipped_resources", "Unattended experiments are disabled in Dominance mode; no third-party applications will be closed."
        available = int(psutil.virtual_memory().available)
        reserve = max(2048, int(policy.get("ram_reserve_mb", 2048))) * 1024**2
        buffer = 512 * 1024**2
        if available < max(3 * 1024**3, reserve + buffer):
            return "skipped_resources", "Available RAM is below the unattended safety reserve."
        if config["backend"] == "llama.cpp":
            if engine.is_running():
                if llama_adapter.loaded_model_id != config["model_id"]:
                    return "skipped_busy", "Another local model is loaded; the schedule will not unload it."
            else:
                model = find_model(get_config().models_dir, config["model_id"])
                if not model or not model.get("readable"):
                    return "skipped_unavailable", "Selected local model is not installed or readable."
                required = governor.estimate_load_ram_bytes(int(model["size_bytes"]), 4096) + reserve + buffer
                if available < required:
                    return "skipped_resources", "Not enough available RAM for the selected model and the safety reserve."
        else:
            return "skipped_unavailable", "Optional external backend cannot guarantee unattended resource limits; use managed llama.cpp."
        if float(psutil.cpu_percent(interval=None)) >= 90:
            return "skipped_resources", "CPU is heavily occupied; scheduled experiment skipped."
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        logger.warning("Schedule safety check unavailable: %s", type(exc).__name__)
        return "skipped_resources", "Unable to verify the current resource or task state; no inference started."
    return None, None


class ScheduleManager:
    def __init__(self, *, lab_service=None, clock: Callable[[], datetime] | None = None,
                 safety_check: Callable[[dict[str, Any]], tuple[str | None, str | None]] | None = None,
                 poll_seconds: float = POLL_SECONDS) -> None:
        self.lock = threading.RLock()
        self.lab = lab_service or lab
        self.clock = clock or utc_now
        self.check = safety_check or preflight
        self.poll_seconds = poll_seconds
        self.online = False
        self.worker: asyncio.Task | None = None

    def path(self) -> Path:
        root = get_config().data_dir.resolve()
        dest = root / "lab" / "schedule.json"
        if not dest.resolve().is_relative_to(root):
            raise ValueError("Lab schedule path is outside the local data root.")
        return dest

    def _read(self) -> dict[str, Any]:
        dest = self.path()
        if not dest.exists():
            return default_state()
        if dest.stat().st_size > MAX_STATE_BYTES:
            raise RuntimeError("Schedule configuration exceeds its storage limit.")
        try:
            stored = json.loads(dest.read_bytes())
            if not isinstance(stored, dict) or stored.get("version") != 1 or not isinstance(stored.get("enabled"), bool):
                raise ValueError("Invalid schedule schema.")
            state = dict(default_state(), **stored)
            if state["enabled"]:
                interval_valid(state["interval"], state["unit"])
                _validate_model(state["backend"], state["model_id"])
                if not isinstance(state["suite_id"], str) or not state["suite_id"] or state["max_attempts"] not in (1, 2, 3):
                    raise ValueError("Invalid persisted lab selection.")
                parse_date(state["next_due"])
            return state
        except (ValueError, KeyError, TypeError, RecursionError) as exc:
            raise RuntimeError("Saved Lab schedule is invalid; no experiment was started and the file was preserved.") from exc

    def _write(self, state: dict[str, Any]) -> None:
        dest = self.path()
        raw = json.dumps(state, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
        if len(raw) > MAX_STATE_BYTES:
            raise RuntimeError("Schedule storage limit exceeded.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".schedule-", suffix=".tmp", delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, dest)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def status(self) -> dict[str, Any]:
        with self.lock:
            return copy.deepcopy(self._read())

    def configure(self, suite_id: str, backend: str, model_id: str, max_attempts: int,
                  interval: int, unit: str, *, approved: bool) -> dict[str, Any]:
        approval(approved)
        _validate_model(backend, model_id)
        if backend != "llama.cpp":
            raise ValueError("Recurring unattended Lab runs require the managed llama.cpp engine; optional external engines can be tested manually.")
        interval_valid(interval, unit)
        if not isinstance(max_attempts, int) or isinstance(max_attempts, bool) or not 1 <= max_attempts <= 3:
            raise ValueError("Choose 1–3 bounded hypothesis attempts.")
        if not any(item["id"] == suite_id for item in self.lab.list()["suites"]):
            raise KeyError("Approved evaluation suite not found.")
        with self.lock:
            state = self._read()
            state.update(enabled=True, revision=uuid.uuid4().hex, suite_id=suite_id, backend=backend,
                         model_id=model_id, max_attempts=max_attempts, interval=interval, unit=unit,
                         next_due=add_interval(self.clock(), interval, unit).isoformat(),
                         note="Schedule enabled for future local runs only, when Studio is running. No internet or automatic application.")
            if state["last_status"] not in {"started", "running"}:
                state["last_status"] = "scheduled"
            self._write(state)
            return copy.deepcopy(state)

    def pause(self, *, approved: bool) -> dict[str, Any]:
        approval(approved)
        with self.lock:
            state = self._read()
            state.update(enabled=False, revision=uuid.uuid4().hex, next_due=None,
                         last_status="paused", note="Future experiments paused. A previously started experiment can finish or be cancelled separately.")
            self._write(state)
            return copy.deepcopy(state)

    def _refresh_last(self, state: dict[str, Any]) -> bool:
        if state.get("last_status") not in {"started", "running"} or not state.get("last_run_id"):
            return False
        try:
            run = self.lab.get_run(state["last_run_id"])
            status = run["status"]
            if status in ACTIVE:
                if status == "running" and state["last_status"] != "running":
                    state.update(last_status="running", note="A scheduled experiment is evaluating the fixed suite.")
                    return True
                return False
            state.update(last_status=status, note=f"Scheduled experiment {status}; no profile applied automatically.")
            return True
        except (KeyError, RuntimeError, ValueError):
            state.update(last_status="interrupted", note="Last scheduled run could not be recovered; it will not restart.")
            return True

    def _advance(self, state: dict[str, Any], instant: datetime, status: str, note: str) -> None:
        # Advance from the current check, never from a backlog of missed due times.
        state.update(next_due=add_interval(instant, state["interval"], state["unit"]).isoformat(),
                     last_checked_at=instant.isoformat(), last_status=status, note=note)
        self._write(state)

    async def start(self) -> None:
        with self.lock:
            if self.online and self.worker and not self.worker.done():
                return
            self.online = True
            try:
                state = self._read()
                if self._refresh_last(state):
                    self._write(state)
                if state["last_status"] == "starting":
                    state.update(last_status="interrupted", note="An earlier due occurrence was consumed but not confirmed started; no automatic retry.")
                    self._write(state)
                instant = self.clock()
                if state["enabled"] and parse_date(state["next_due"]) <= instant:
                    self._advance(state, instant, "skipped_offline",
                                  "Due time passed while Studio was offline; no catch-up experiment. Next interval scheduled.")
            except Exception:
                # A corrupt schedule never blocks ordinary desktop startup or starts work.
                logger.exception("Could not recover Lab schedule; no overdue run started.")
            self.worker = asyncio.create_task(self._loop(), name="asnam-lab-schedule")

    async def stop(self) -> None:
        with self.lock:
            self.online = False
            worker = self.worker
            self.worker = None
        if worker is not None:
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass
        # A run created by this schedule should not continue into engine teardown.
        # The current bounded call may finish; Lab persists cancellation/interruption.
        try:
            rid = None
            with self.lock:
                state = self._read()
                if state.get("last_run_id"):
                    run = self.lab.get_run(state["last_run_id"])
                    if run["status"] in ACTIVE and run.get("scheduled", False):
                        rid = run["id"]
            if rid is not None:
                await self.lab.shutdown_scheduled(rid)
                with self.lock:
                    state = self._read()
                    if state.get("last_run_id") == rid:
                        state.update(last_status="interrupted", note="Studio closed during the scheduled run; it will not resume automatically.")
                        self._write(state)
        except (OSError, ValueError, KeyError, RuntimeError):
            logger.warning("Unable to update scheduled shutdown record.")

    async def _loop(self) -> None:
        while self.online:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Lab schedule check failed; no automatic retry burst.")
            await asyncio.sleep(self.poll_seconds)

    async def tick(self) -> None:
        with self.lock:
            if not self.online:
                return
            state = self._read()
            if self._refresh_last(state):
                self._write(state)
            if not state["enabled"]:
                return
            instant = self.clock()
            due = parse_date(state["next_due"])
            if instant < due:
                return
            if (instant - due).total_seconds() > LATE_GRACE_SECONDS:
                self._advance(state, instant, "skipped_missed",
                              "A scheduled window was missed (e.g. sleep); no catch-up run.")
                return
            revision, due_text = state["revision"], state["next_due"]
        try:
            if self.lab.has_active():
                reject, detail = "skipped_busy", "A local Lab job is active; no work was interrupted."
            else:
                reject, detail = await asyncio.to_thread(self.check, state)
        except Exception as exc:
            logger.warning("Schedule safety check failed: %s", type(exc).__name__)
            reject, detail = "skipped_resources", "Unable to verify resources; no inference started."
        with self.lock:
            if not self.online:
                return
            updated = self._read()
            # Pausing or editing during a safety check invalidates the due occurrence.
            if not updated["enabled"] or updated["revision"] != revision or updated["next_due"] != due_text:
                return
            instant = self.clock()
            if instant < due:
                return
            if reject or self.lab.has_active():
                self._advance(updated, instant, reject or "skipped_busy", detail or "Another Lab job became active.")
                return
            # Consume the occurrence before starting: a crash can lose one run but
            # cannot start the same due occurrence twice.
            self._advance(updated, instant, "starting", "Approved scheduled occurrence consumed.")
            try:
                run = self.lab.start(updated["suite_id"], updated["backend"], updated["model_id"], "",
                                     approved=True, experiment=True, max_attempts=updated["max_attempts"], scheduled=True)
                updated.update(last_run_id=run["id"], last_status="started",
                               note="Started a bounded local scheduled experiment; no external research or automatic application.")
                self._write(updated)
            except Exception as exc:
                logger.warning("Scheduled Lab start refused: %s", type(exc).__name__)
                updated.update(last_status="skipped_unavailable", note="Scheduled run could not start safely. Next interval remains scheduled.")
                self._write(updated)


schedule_manager = ScheduleManager()


"""ASNAM Agent runtime. Plans with a model, executes tools in Python, verifies objectively."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from pathlib import Path
from typing import Any

from asnam.adapters.llama_cpp import llama_adapter
from asnam.adapters.openai_compat import lmstudio_adapter, ollama_adapter
from asnam.agent.permissions import PermissionAsk, PermissionDenied, scoped_workspace
from asnam.resources.scheduler import scheduler
from asnam.agent.planner import LlmPlanner, ScriptedPlanner
from asnam.agent.tools import ToolError, execute_tool
from asnam.core.database import session_factory
from asnam.persistence import store
from asnam.persistence.engine import persistence_engine
from asnam.verification.engine import VerificationError, verify_all

logger = logging.getLogger("asnam.agent")

ADAPTERS = {
    "llama.cpp": llama_adapter,
    "ollama": ollama_adapter,
    "lmstudio": lmstudio_adapter,
}


class AgentRuntime:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.active_task_id: int | None = None

    def is_busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def mark_interrupted_for_shutdown(self) -> None:
        task_id = self.active_task_id
        persistence_engine.request_pause()
        if task_id is None:
            return
        session = session_factory()
        try:
            row = store.get_task(session, task_id)
            if row is not None:
                # Explicit user pauses and unresolved approvals stay paused on restart.
                status = "paused" if row.status in {"paused", "waiting_approval"} else "interrupted"
                store.update_task(session, row, status=status, last_error="Application shutdown preserved this checkpoint.")
                store.add_log(
                    session,
                    task_id,
                    "Application shutdown preserved the current checkpoint.",
                    kind="checkpoint",
                )
        finally:
            session.close()

    def start_task(self, task_id: int) -> None:
        with self._lock:
            if self.is_busy():
                raise RuntimeError("Another agent task is already running.")
            persistence_engine.reset_controls()
            self.active_task_id = task_id
            self._thread = threading.Thread(
                target=self._run_sync,
                args=(task_id,),
                name=f"asnam-agent-{task_id}",
                daemon=True,
            )
            self._thread.start()

    def _run_sync(self, task_id: int) -> None:
        try:
            asyncio.run(self.run_task(task_id))
        except Exception:
            logger.exception("Agent task %s crashed", task_id)
            session = session_factory()
            try:
                task = store.get_task(session, task_id)
                if task is not None:
                    store.update_task(session, task, status="failed", last_error="Agent runtime crashed.")
                    store.add_log(session, task_id, "Agent runtime crashed.", level="ERROR", kind="error")
            finally:
                session.close()
        finally:
            with self._lock:
                self.active_task_id = None

    async def run_task(self, task_id: int) -> dict[str, Any]:
        session = session_factory()
        try:
            row = store.get_task(session, task_id)
            if row is None:
                raise RuntimeError("Task not found.")
            workspace = Path(row.workspace)
        finally:
            session.close()
        try:
            with scoped_workspace(workspace):
                return await self._run_task_scoped(task_id)
        except PermissionDenied as exc:
            return self._fail(task_id, str(exc))

    async def _run_task_scoped(self, task_id: int) -> dict[str, Any]:
        session = session_factory()
        try:
            task_row = store.get_task(session, task_id)
            if task_row is None:
                raise RuntimeError("Task not found.")
            task = store.update_task(session, task_row, status="running", last_error="")
            store.add_log(session, task_id, "Task started.", kind="lifecycle")
        finally:
            session.close()

        workspace = Path(task["workspace"])
        started_at = time.time()
        observations: list[dict[str, Any]] = []
        fingerprints: list[str] = []
        verification_history: list[bool] = []
        checkpoint = task.get("checkpoint") or {}
        if checkpoint:
            observations = list(checkpoint.get("observations") or [])
            fingerprints = list(checkpoint.get("fingerprints") or [])
            verification_history = list(checkpoint.get("verification_history") or [])
            session = session_factory()
            try:
                store.add_log(session, task_id, "Resumed from checkpoint.", kind="checkpoint")
            finally:
                session.close()

        planner_name = task.get("planner") or "llm"
        scripted = ScriptedPlanner(list(task.get("scripted_actions") or []))
        if checkpoint.get("script_index") is not None:
            scripted.index = int(checkpoint["script_index"])

        llm_planner = None
        if planner_name == "llm":
            adapter = ADAPTERS.get(task.get("backend") or "llama.cpp")
            if adapter is None:
                return self._fail(task_id, "Unknown inference backend.")
            if not await adapter.is_available():
                return self._fail(task_id, f"{task.get('backend')} is not available.")
            # Load only when planning actually needs the model. A resumed task
            # whose objective is already achieved should not start a GPU engine.
            llm_planner = LlmPlanner(adapter)

        while True:
            if persistence_engine.stop_requested:
                return self._set_status(task_id, "stopped", "Emergency stop requested.")
            if persistence_engine.pause_requested:
                paused_at = time.monotonic()
                self._set_status(task_id, "paused", "")
                while persistence_engine.pause_requested and not persistence_engine.stop_requested:
                    await asyncio.sleep(0.3)
                started_at += time.monotonic() - paused_at
                if not persistence_engine.stop_requested:
                    self._set_status(task_id, "running", "Resumed.")
            if persistence_engine.stop_requested:
                return self._set_status(task_id, "stopped", "Emergency stop requested.")

            session = session_factory()
            try:
                row = store.get_task(session, task_id)
                if row is None:
                    return {"ok": False, "reason": "Task disappeared."}
                task = store.task_to_dict(row)
            finally:
                session.close()

            try:
                verification = verify_all(workspace, list(task.get("acceptance") or []))
            except VerificationError as exc:
                return self._fail(task_id, str(exc))
            verification_history.append(bool(verification["ok"]))
            if verification["ok"]:
                return self._succeed(task_id, verification)
            exhausted = persistence_engine.budget_exhausted(task, started_at)
            if exhausted:
                return self._fail(task_id, exhausted)

            unproductive = persistence_engine.detect_unproductive(verification_history)
            if unproductive and int(task.get("iteration") or 0) >= 4:
                strategy = persistence_engine.next_strategy(task.get("strategy") or "", unproductive)
                session = session_factory()
                try:
                    row = store.get_task(session, task_id)
                    if row is not None:
                        store.update_task(session, row, strategy=strategy)
                        store.add_log(session, task_id, unproductive, level="WARNING", kind="strategy")
                finally:
                    session.close()

            research_page: dict[str, Any] = {}
            research_notes: list[dict[str, Any]] = []
            try:
                from asnam.research.engine import list_notes, research_status

                status = research_status()
                last_state = status.get("last_state") or {}
                research_page = {
                    "url": last_state.get("url"),
                    "title": last_state.get("title"),
                    "excerpt": str(last_state.get("excerpt") or "")[:240],
                }
                from asnam.agent.tools import unique_research_notes

                research_notes = unique_research_notes(list_notes(limit=24), limit=6)
            except Exception:
                research_page = {}
                research_notes = []

            missing_files = []
            for item in task.get("acceptance") or []:
                relative = str(item.get("path") or "")
                if item.get("type") in {"file_exists", "file_contains"} and relative:
                    if not (workspace / relative).is_file() and relative not in missing_files:
                        missing_files.append(relative)
            context = {
                "goal": task["goal"],
                "workspace": task["workspace"],
                "strategy": task.get("strategy"),
                "acceptance": task.get("acceptance"),
                "observations": observations[-8:],
                "research_page": research_page,
                "research_notes": research_notes,
                "missing_files": missing_files,
            }
            if planner_name == "scripted":
                action = scripted.next_action(context)
            else:
                assert llm_planner is not None
                try:
                    # Image release resets scheduler.active to idle; the model can
                    # also have been unloaded by pressure, pause, or another task.
                    # Revalidate the selected model itself, not the last scheduler label.
                    async with scheduler.language_session():
                        assert adapter is not None
                        if task.get("backend") == "llama.cpp":
                            await adapter.load_model(str(task.get("model_id")), context_length=2048)
                        else:
                            await adapter.load_model(str(task.get("model_id")))
                        if persistence_engine.stop_requested:
                            return self._set_status(task_id, "stopped", "Emergency stop requested.")
                        if persistence_engine.pause_requested:
                            continue
                        action = await llm_planner.next_action(context)
                except Exception as exc:
                    observations.append({"action": {"action": "plan"}, "ok": False, "error": str(exc)})
                    session = session_factory()
                    try:
                        store.add_log(session, task_id, f"Planner failed: {exc}", level="WARNING", kind="planner")
                    finally:
                        session.close()
                    # Never replace a failed inference with an invented planner action.
                    # Keep the checkpoint and allow the user to resume after freeing RAM.
                    return self._fail(task_id, f"Could not plan with the selected model: {exc}")

            if str(action.get("action")) == "finish":
                try:
                    verification = verify_all(workspace, list(task.get("acceptance") or []))
                except VerificationError as exc:
                    return self._fail(task_id, str(exc))
                if verification["ok"]:
                    return self._succeed(task_id, verification)
                observations.append(
                    {
                        "action": action,
                        "ok": False,
                        "error": "Planner proposed finish, but objective verification failed.",
                        "verification": verification,
                    }
                )
                session = session_factory()
                try:
                    store.add_log(
                        session,
                        task_id,
                        "Finish proposal rejected because verification failed.",
                        level="WARNING",
                        kind="verification",
                        details=verification,
                    )
                finally:
                    session.close()
                session = session_factory()
                try:
                    row = store.get_task(session, task_id)
                    if row is None:
                        return {"ok": False, "reason": "Task disappeared."}
                    iteration = int(row.iteration) + 1
                    store.update_task(
                        session,
                        row,
                        iteration=iteration,
                        status="running",
                        last_error="Finish proposal rejected because verification failed.",
                    )
                    store.save_checkpoint(
                        session,
                        row,
                        {
                            "iteration": iteration,
                            "observations": observations[-12:],
                            "fingerprints": fingerprints[-20:],
                            "verification_history": verification_history[-12:],
                            "script_index": scripted.index,
                            "strategy": row.strategy,
                        },
                    )
                finally:
                    session.close()
                continue

            budget = task.get("budget") or {}
            loop = persistence_engine.detect_loop(
                fingerprints,
                action,
                int(budget.get("max_identical_actions") or 3),
            )
            fingerprint = persistence_engine.action_fingerprint(action)
            fingerprints.append(fingerprint)
            if loop:
                strategy = persistence_engine.next_strategy(task.get("strategy") or "", loop)
                session = session_factory()
                try:
                    row = store.get_task(session, task_id)
                    if row is not None:
                        store.update_task(session, row, strategy=strategy, last_error=loop)
                        store.add_log(session, task_id, loop, level="WARNING", kind="loop")
                finally:
                    session.close()
                if fingerprints.count(fingerprint) > int(budget.get("max_identical_actions") or 3) + 1:
                    return self._fail(task_id, loop)
                observations.append(
                    {
                        "action": action,
                        "ok": False,
                        "error": "That action was already repeated. Choose a different next step, such as saving the open page or writing the requested file.",
                    }
                )
                action = {"action": "inspect_project"}

            try:
                if str(action.get("action")) == "invalid":
                    raise ToolError(str(action.get("summary") or "Invalid planner output."))
                result = execute_tool(workspace, action)
                observations.append({"action": action, "ok": True, "result": result})
                log_message = f"Executed {action.get('action')}."
                log_level = "INFO"
            except PermissionAsk as exc:
                result = {"ok": False, "ask": True, "permission": exc.permission, "error": str(exc)}
                observations.append({"action": action, "ok": False, "error": str(exc), "ask": True})
                session = session_factory()
                try:
                    row = store.get_task(session, task_id)
                    if row is not None:
                        store.update_task(session, row, status="waiting_approval", last_error=str(exc))
                        store.add_log(
                            session,
                            task_id,
                            f"Waiting for approval of '{exc.permission}'.",
                            level="WARNING",
                            kind="permission",
                        )
                finally:
                    session.close()
                if planner_name == "scripted":
                    scripted.index = max(0, scripted.index - 1)
                # A permission prompt is not a failed execution and must not count
                # as a repeated action. Save the pending task so restart is resumable.
                if fingerprints:
                    fingerprints.pop()
                session = session_factory()
                try:
                    row = store.get_task(session, task_id)
                    if row is not None:
                        store.save_checkpoint(session, row, {
                            "iteration": int(row.iteration), "observations": observations[-12:],
                            "fingerprints": fingerprints[-20:], "verification_history": verification_history[-12:],
                            "script_index": scripted.index, "strategy": row.strategy,
                        })
                finally:
                    session.close()
                persistence_engine.request_pause()
                paused_at = time.monotonic()
                while persistence_engine.pause_requested and not persistence_engine.stop_requested:
                    await asyncio.sleep(0.3)
                started_at += time.monotonic() - paused_at
                if not persistence_engine.stop_requested:
                    self._set_status(task_id, "running", "Approval wait ended; resuming.")
                continue
            except (ToolError, PermissionDenied, OSError, RuntimeError, ValueError, FileNotFoundError, Exception) as exc:
                result = {"ok": False, "error": str(exc)}
                observations.append({"action": action, "ok": False, "error": str(exc)})
                log_message = f"Action failed: {exc}"
                log_level = "WARNING"
                strategy = persistence_engine.next_strategy(task.get("strategy") or "", str(exc))
                session = session_factory()
                try:
                    row = store.get_task(session, task_id)
                    if row is not None:
                        store.update_task(session, row, strategy=strategy, last_error=str(exc))
                finally:
                    session.close()

            session = session_factory()
            try:
                row = store.get_task(session, task_id)
                if row is None:
                    return {"ok": False, "reason": "Task disappeared."}
                iteration = int(row.iteration) + 1
                store.update_task(session, row, iteration=iteration, status="running")
                store.add_log(
                    session,
                    task_id,
                    log_message,
                    level=log_level,
                    kind="tool",
                    details={"action": action, "result": result},
                )
                store.save_checkpoint(
                    session,
                    row,
                    {
                        "iteration": iteration,
                        "observations": observations[-12:],
                        "fingerprints": fingerprints[-20:],
                        "verification_history": verification_history[-12:],
                        "script_index": scripted.index,
                        "strategy": row.strategy,
                    },
                )
            finally:
                session.close()

            try:
                verification = verify_all(workspace, list(task.get("acceptance") or []))
            except VerificationError as exc:
                return self._fail(task_id, str(exc))
            if verification["ok"]:
                return self._succeed(task_id, verification)

    def _succeed(self, task_id: int, verification: dict[str, Any]) -> dict[str, Any]:
        session = session_factory()
        try:
            row = store.get_task(session, task_id)
            if row is not None:
                store.update_task(session, row, status="succeeded", last_error="")
                store.add_log(
                    session,
                    task_id,
                    "Task verified complete.",
                    kind="verification",
                    details=verification,
                )
        finally:
            session.close()
        return {"ok": True, "status": "succeeded", "verification": verification}

    def _fail(self, task_id: int, reason: str) -> dict[str, Any]:
        session = session_factory()
        try:
            row = store.get_task(session, task_id)
            if row is not None:
                store.update_task(session, row, status="failed", last_error=reason)
                store.add_log(session, task_id, reason, level="ERROR", kind="error")
        finally:
            session.close()
        return {"ok": False, "status": "failed", "reason": reason}

    def _set_status(self, task_id: int, status: str, reason: str) -> dict[str, Any]:
        session = session_factory()
        try:
            row = store.get_task(session, task_id)
            if row is not None:
                store.update_task(session, row, status=status, last_error=reason)
                store.add_log(session, task_id, reason or f"Task {status}.", kind="lifecycle")
        finally:
            session.close()
        return {"ok": status == "succeeded", "status": status, "reason": reason}

    def recover_interrupted(self) -> list[int]:
        session = session_factory()
        recovered: list[int] = []
        auto_resume: list[int] = []
        try:
            for task in store.interrupted_tasks(session):
                pending_approval = task.status == "waiting_approval"
                store.update_task(session, task, status="paused" if pending_approval else "interrupted")
                if not pending_approval:
                    auto_resume.append(task.id)
                store.add_log(
                    session,
                    task.id,
                    "Task was interrupted by an application restart and can be resumed.",
                    kind="lifecycle",
                )
                recovered.append(task.id)
        finally:
            session.close()
        if auto_resume and not self.is_busy():
            try:
                self.start_task(auto_resume[0])
            except RuntimeError:
                logger.info("Interrupted task %s is waiting for a manual resume.", auto_resume[0])
        return recovered


runtime = AgentRuntime()

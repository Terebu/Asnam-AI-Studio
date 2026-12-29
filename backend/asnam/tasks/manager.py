"""Backend-owned Task Manager. Work continues independently of the UI."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from asnam.core.database import session_factory
from asnam.core.models import utcnow
from asnam.resources.governor import governor
from asnam.tasks import store

logger = logging.getLogger("asnam.tasks")

HEAVY_KINDS = {"chat", "agent", "image", "training"}


def _failure_text(exc: BaseException) -> str:
    text = str(exc).strip()
    if text:
        return text
    cause = exc.__cause__ or exc.__context__
    if cause is not None:
        cause_text = str(cause).strip() or cause.__class__.__name__
        return (
            f"{exc.__class__.__name__}: {cause_text}. "
            "The local inference engine stopped before the reply finished."
        )
    return f"{exc.__class__.__name__}: the local inference engine stopped before the reply finished."


class TaskManager:
    def __init__(self) -> None:
        self._loop_tasks: dict[int, asyncio.Task[None]] = {}
        self._cancel: dict[int, asyncio.Event] = {}
        self._pause: dict[int, asyncio.Event] = {}
        self._subscribers: dict[int, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._gpu_lock = asyncio.Lock()
        self._gpu_holder: str | None = None
        self._resource_cache: dict[str, Any] = {}
        self._resource_cache_at = 0.0

    def reset_runtime(self) -> None:
        for task in list(self._loop_tasks.values()):
            task.cancel()
        self._loop_tasks.clear()
        self._cancel.clear()
        self._pause.clear()
        self._subscribers.clear()
        self._gpu_holder = None
        self._gpu_lock = asyncio.Lock()

    def recover_interrupted(self) -> list[int]:
        session = session_factory()
        try:
            recovered = store.recover_interrupted(session)
        finally:
            session.close()
        if recovered:
            logger.info("Marked interrupted studio tasks: %s", recovered)
        return recovered

    def interrupt_running_for_shutdown(self) -> list[int]:
        recovered = self.recover_interrupted()
        for task_id, event in list(self._cancel.items()):
            event.set()
        return recovered

    def snapshot_resources(self) -> dict[str, Any]:
        now = time.time()
        if self._resource_cache and now - self._resource_cache_at < 1.5:
            cached = dict(self._resource_cache)
            cached["gpu_holder"] = self._gpu_holder
            return cached
        try:
            import psutil

            memory = psutil.virtual_memory()
            gpu: dict[str, Any] = {}
            cached_snap = governor.last_snapshot
            if cached_snap and cached_snap.gpus:
                gpu = cached_snap.gpus[0]
            else:
                try:
                    from asnam.hardware.detector import _detect_gpus_nvml

                    detected = _detect_gpus_nvml()
                    if detected:
                        gpu = {
                            "vram_used_bytes": detected[0].vram_used_bytes,
                            "vram_free_bytes": detected[0].vram_free_bytes,
                        }
                except Exception:
                    gpu = {}
            payload = {
                "cpu_percent": float(psutil.cpu_percent(interval=None)),
                "memory_available_bytes": int(memory.available),
                "memory_percent": float(memory.percent),
                "vram_used_bytes": gpu.get("vram_used_bytes"),
                "vram_free_bytes": gpu.get("vram_free_bytes"),
                "gpu_holder": self._gpu_holder,
            }
            self._resource_cache = dict(payload)
            self._resource_cache_at = now
            return payload
        except Exception as exc:
            return {"error": str(exc), "gpu_holder": self._gpu_holder}

    def get(self, task_id: int, include_logs: bool = True) -> dict[str, Any] | None:
        session = session_factory()
        try:
            row = store.get_task(session, task_id)
            if row is None:
                return None
            logs = store.list_logs(session, task_id) if include_logs else None
            payload = store.serialize_task(row, logs)
            payload["resources"] = payload.get("resources") or self.snapshot_resources()
            return payload
        finally:
            session.close()

    def list_tasks(self) -> list[dict[str, Any]]:
        session = session_factory()
        try:
            rows = store.list_tasks(session)
            items = [store.serialize_task(row) for row in rows]
        finally:
            session.close()
        resources = self.snapshot_resources()
        for item in items:
            item["resources"] = item.get("resources") or resources
        items.extend(self._agent_mirrors(items, resources))
        items.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
        return items

    def _agent_mirrors(self, existing: list[dict[str, Any]], resources: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        known = {item.get("ref_id") for item in existing if item.get("kind") == "agent"}
        mirrors: list[dict[str, Any]] = []
        shared_resources = resources or self.snapshot_resources()
        try:
            from asnam.persistence import store as agent_store

            session = session_factory()
            try:
                for task in agent_store.list_tasks(session):
                    task_id = int(task["id"])
                    if task_id in known:
                        continue
                    status = str(task.get("status") or "")
                    mapped = {
                        "queued": "queued",
                        "running": "generating",
                        "paused": "paused",
                        "succeeded": "completed",
                        "failed": "failed",
                        "stopped": "cancelled",
                        "interrupted": "interrupted",
                    }.get(status, status)
                    mirrors.append(
                        {
                            "id": 1_000_000 + task_id,
                            "kind": "agent",
                            "title": task.get("title") or "Agent task",
                            "status": mapped,
                            "progress": min(100, int(task.get("iteration") or 0) * 8),
                            "conversation_id": None,
                            "assistant_message_id": None,
                            "ref_id": task_id,
                            "message": task.get("last_error") or f"Agent task is {status}.",
                            "error": task.get("last_error") or "",
                            "partial_text": "",
                            "metrics": {"iteration": task.get("iteration")},
                            "payload": {"workspace": task.get("workspace"), "goal": task.get("goal")},
                            "resources": shared_resources,
                            "supports_pause": True,
                            "supports_resume": True,
                            "created_at": task.get("created_at"),
                            "updated_at": task.get("updated_at"),
                            "started_at": None,
                            "finished_at": None,
                            "active": mapped in store.ACTIVE_STATUSES,
                            "terminal": mapped in store.TERMINAL_STATUSES,
                            "agent_task_id": task_id,
                        }
                    )
            finally:
                session.close()
        except Exception:
            logger.exception("Could not mirror agent tasks into the Task Center.")
        return mirrors

    def active_chat(self, conversation_id: int) -> dict[str, Any] | None:
        session = session_factory()
        try:
            row = store.active_chat_task(session, conversation_id)
            if row is None:
                return None
            return store.serialize_task(row, store.list_logs(session, row.id))
        finally:
            session.close()

    def subscribe(self, task_id: int) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers.setdefault(task_id, set()).add(queue)
        return queue

    def unsubscribe(self, task_id: int, queue: asyncio.Queue[dict[str, Any]]) -> None:
        listeners = self._subscribers.get(task_id)
        if not listeners:
            return
        listeners.discard(queue)
        if not listeners:
            self._subscribers.pop(task_id, None)

    def publish(self, task_id: int, event: dict[str, Any]) -> None:
        for queue in list(self._subscribers.get(task_id, ())):
            queue.put_nowait(event)

    def update(self, task_id: int, *, log: str | None = None, level: str = "INFO", **fields: Any) -> dict[str, Any]:
        session = session_factory()
        try:
            row = store.get_task(session, task_id)
            if row is None:
                raise KeyError(task_id)
            if "resources" not in fields:
                fields["resource_json"] = self.snapshot_resources()
            store.update_task(session, row, **fields)
            if log:
                store.add_log(session, task_id, log, level=level)
            payload = store.serialize_task(row)
        finally:
            session.close()
        self.publish(task_id, {"type": "status", **payload})
        return payload

    def create_task(self, **kwargs: Any) -> dict[str, Any]:
        session = session_factory()
        try:
            row = store.create_task(session, **kwargs)
            return store.serialize_task(row, store.list_logs(session, row.id))
        finally:
            session.close()

    def spawn(self, task_id: int, runner) -> None:
        self._cancel[task_id] = asyncio.Event()
        self._pause[task_id] = asyncio.Event()
        self._loop_tasks[task_id] = asyncio.create_task(self._run_guarded(task_id, runner), name=f"studio-task-{task_id}")

    async def _run_guarded(self, task_id: int, runner) -> None:
        try:
            await runner(task_id)
        except asyncio.CancelledError:
            self.finish(task_id, "cancelled", "The task was cancelled.", persist_partial=True)
            raise
        except Exception as exc:
            logger.exception("Studio task %s failed", task_id)
            detail = _failure_text(exc)
            self.finish(task_id, "failed", detail, error=detail, persist_partial=True)
        finally:
            current = asyncio.current_task()
            if self._loop_tasks.get(task_id) is current:
                self._loop_tasks.pop(task_id, None)

    def cancelled(self, task_id: int) -> bool:
        event = self._cancel.get(task_id)
        return bool(event and event.is_set())

    def pause_requested(self, task_id: int) -> bool:
        event = self._pause.get(task_id)
        return bool(event and event.is_set())

    def is_running(self, task_id: int) -> bool:
        running = self._loop_tasks.get(task_id)
        return bool(running and not running.done())

    def finish(
        self,
        task_id: int,
        status: str,
        message: str,
        *,
        error: str = "",
        persist_partial: bool = False,
        progress: int | None = None,
    ) -> dict[str, Any]:
        session = session_factory()
        try:
            row = store.get_task(session, task_id)
            if row is None:
                raise KeyError(task_id)
            if row.status in store.TERMINAL_STATUSES and row.status != status:
                if persist_partial and row.assistant_message_id and row.partial_text:
                    from asnam.chat import service as chat_service

                    chat_service.upsert_assistant_message(
                        session,
                        int(row.conversation_id or 0),
                        row.partial_text,
                        row.assistant_message_id,
                    )
                return store.serialize_task(row)
            if persist_partial and row.assistant_message_id and row.partial_text:
                from asnam.chat import service as chat_service

                chat_service.upsert_assistant_message(
                    session,
                    int(row.conversation_id or 0),
                    row.partial_text,
                    row.assistant_message_id,
                )
            store.update_task(
                session,
                row,
                status=status,
                message=message,
                error=error,
                progress=100 if status == "completed" else (progress if progress is not None else row.progress),
                finished_at=utcnow(),
                resource_json=self.snapshot_resources(),
            )
            store.add_log(session, task_id, message, level="ERROR" if status == "failed" else "INFO")
            payload = store.serialize_task(row)
        finally:
            session.close()
        self.publish(task_id, {"type": "status", **payload})
        self.publish(task_id, {"type": "done" if status == "completed" else status, **payload})
        return payload

    async def acquire_gpu(self, holder: str) -> None:
        await self._gpu_lock.acquire()
        self._gpu_holder = holder

    def release_gpu(self) -> None:
        self._gpu_holder = None
        if self._gpu_lock.locked():
            self._gpu_lock.release()

    def request_cancel(self, task_id: int) -> dict[str, Any]:
        payload = self.get(task_id, include_logs=False)
        if payload is None:
            raise KeyError(task_id)
        if payload.get("kind") == "agent" and payload.get("agent_task_id"):
            from asnam.agent.runtime import runtime
            from asnam.persistence.engine import persistence_engine

            persistence_engine.request_stop()
            return self.get(task_id) or payload
        event = self._cancel.get(task_id)
        if event:
            event.set()
        try:
            from asnam.chat.permissions import cancel_wait

            cancel_wait(task_id)
        except Exception:
            logger.debug("No chat permission waiter for task %s", task_id)
        pause = self._pause.get(task_id)
        if pause:
            pause.clear()
        if payload["status"] in store.TERMINAL_STATUSES:
            return payload
        if task_id not in self._loop_tasks:
            return self.finish(task_id, "cancelled", "The task was cancelled.", persist_partial=True)
        self.update(task_id, message="Cancellation requested.", log="Cancellation requested.")
        return self.get(task_id) or payload

    def request_pause(self, task_id: int) -> dict[str, Any]:
        payload = self.get(task_id, include_logs=False)
        if payload is None:
            raise KeyError(task_id)
        if not payload.get("supports_pause"):
            raise RuntimeError("This task does not support pause.")
        if payload.get("kind") == "agent" and payload.get("agent_task_id"):
            from asnam.persistence.engine import persistence_engine

            persistence_engine.request_pause()
            return self.get(task_id) or payload
        event = self._pause.get(task_id)
        if event:
            event.set()
        self.update(task_id, status="paused", message="Pause requested. Partial text is kept.", log="Pause requested.")
        return self.get(task_id) or payload

    def request_resume(self, task_id: int) -> dict[str, Any]:
        payload = self.get(task_id, include_logs=False)
        if payload is None:
            raise KeyError(task_id)
        if payload.get("kind") == "agent" and payload.get("agent_task_id"):
            from asnam.agent.runtime import runtime

            runtime.start_task(int(payload["agent_task_id"]))
            return self.get(task_id) or payload
        if payload["status"] not in {"paused", "interrupted"}:
            raise RuntimeError("Only paused or interrupted tasks can be resumed.")
        if payload["kind"] != "chat":
            raise RuntimeError("This task cannot be resumed after interruption.")
        from asnam.tasks.chat_jobs import resume_chat_job

        return resume_chat_job(task_id)


task_manager = TaskManager()

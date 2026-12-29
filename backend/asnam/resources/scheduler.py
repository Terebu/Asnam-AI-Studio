"""Sequential LLM / image model scheduling for 6 GB VRAM machines."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
import threading
import time
from typing import Any

from asnam.adapters.llama_cpp import llama_adapter
from asnam.config import get_config
from asnam.engines.a1111 import a1111_engine
from asnam.engines.comfyui import comfy_engine
from asnam.engines.llama_cpp import engine as llama_engine
from asnam.resources.governor import governor

logger = logging.getLogger("asnam.scheduler")


class ModelScheduler:
    def __init__(self) -> None:
        self.active = "idle"
        self.history: list[str] = []
        self.image_busy = False
        self._lock = threading.RLock()
        # One process-wide gate, not an asyncio lock bound to a single event loop.
        # The Agent runs on its own thread; chat jobs run on the backend loop.
        self._operation = threading.Lock()
        self._language_owner = ContextVar("asnam_language_owner", default=None)
        self._image_guard_held = False
        self._status_lock = threading.Lock()
        self._external_status_at = 0.0
        self._external_status = {"comfy_running": False, "a1111_running": False}

    @asynccontextmanager
    async def language_session(self, wait_s: float = 600):
        if self._language_owner.get() is self:
            yield
            return
        deadline = time.monotonic() + max(0.0, wait_s)
        while not self._operation.acquire(blocking=False):
            if time.monotonic() >= deadline:
                raise RuntimeError("Another local model operation is still active. Wait for it to finish.")
            await asyncio.sleep(0.2)
        token = self._language_owner.set(self)
        try:
            with governor.language_activity():
                yield
        finally:
            self._language_owner.reset(token)
            self._operation.release()

    @contextmanager
    def media_session(self):
        """One auxiliary inference process at a time; free owned model engines first."""
        if not self._operation.acquire(blocking=False):
            raise RuntimeError("Another local model operation is active. Wait for it before analyzing media.")
        try:
            with self._lock:
                self.unload_language_model()
                self.unload_image_backends()
                self.active="media"
            snap=governor.snapshot()
            free_mb=snap.memory_available_bytes/(1024*1024)
            if free_mb<max(3072,float(governor.policy["ram_reserve_mb"])+1024):
                raise RuntimeError("Not enough free RAM for auxiliary media inference.")
            self._record(f"Media inference slot ready. Available RAM {int(free_mb)} MiB.")
            yield snap
        finally:
            with self._lock:self.active="idle"
            self._operation.release()

    def status(self) -> dict[str, Any]:
        with self._status_lock:
            if time.monotonic() - self._external_status_at >= 5.0:
                self._external_status = {
                    "comfy_running": comfy_engine.is_running() if comfy_engine.process is None else False,
                    "a1111_running": a1111_engine.is_running() if a1111_engine.process is None else False,
                }
                self._external_status_at = time.monotonic()
            result = dict(self._external_status)
        for key, image_engine in (("comfy_running", comfy_engine), ("a1111_running", a1111_engine)):
            if image_engine.process is not None:
                result[key] = image_engine.process.poll() is None
        return {"active": self.active, "history": list(self.history[-12:]),
                "llama_running": llama_engine.is_running(), **result, "image_busy": self.image_busy}

    def _record(self, message: str) -> None:
        self.history.append(message)
        del self.history[:-100]
        logger.info("Scheduler: %s", message)

    def unload_language_model(self) -> None:
        if llama_engine.is_running() or llama_adapter.loaded_model_id:
            llama_adapter.loaded_model_id = None
            llama_engine.stop()
            self._record("Unloaded the language model before image generation.")
            time.sleep(1.0)

    def unload_image_backends(self) -> None:
        stopped = False
        # Never stop or probe external image servers just to use a language model.
        if comfy_engine.process is not None:
            comfy_engine.stop()
            self._record("Stopped ComfyUI.")
            stopped = True
        if a1111_engine.process is not None:
            a1111_engine.stop()
            self._record("Stopped AUTOMATIC1111.")
            stopped = True
        if stopped:
            time.sleep(0.5)

    def prepare_language(self, wait_s: float = 0) -> dict[str, Any]:
        deadline = time.time() + max(0.0, wait_s)
        while self.image_busy and time.time() < deadline:
            time.sleep(0.4)
        if self.image_busy:
            raise RuntimeError("Image generation is using the GPU. Wait for it to finish before loading a language model.")
        self.unload_image_backends()
        self.active = "language"
        snap = governor.snapshot()
        self._record(
            f"Language slot ready. RAM available={snap.memory_available_bytes} VRAM free="
            f"{(snap.gpus[0].get('vram_free_bytes') if snap.gpus else None)}"
        )
        return self.status()

    def prepare_image(self, prefer: str = "comfyui") -> dict[str, Any]:
        config = get_config()
        # Do not unload a model while it is planning or answering in another thread.
        if not self._operation.acquire(blocking=False):
            raise RuntimeError("A local model operation is active. Wait for it to finish before generating an image.")
        self._lock.acquire()
        self._image_guard_held = True
        self.image_busy = True
        self.active = "image"
        try:
            self.unload_language_model()
            snap = governor.snapshot()
            available_mb = snap.memory_available_bytes / (1024 * 1024)
            if available_mb < float(governor.policy["ram_critical_mb"]):
                raise RuntimeError("Not enough RAM to start an image backend safely.")
        except BaseException:
            self.image_busy = False
            self.active = "idle"
            self._image_guard_held = False
            self._operation.release()
            self._lock.release()
            raise
        backend = prefer
        comfy_error = None
        try:
            if prefer != "a1111" and comfy_engine.is_available(config):
                try:
                    comfy_engine.start(config)
                    self.active = "comfyui"
                    self._record("Loaded ComfyUI for image generation.")
                    return {"backend": "comfyui", **self.status()}
                except Exception as exc:
                    comfy_error = str(exc)
                    self._record(f"ComfyUI failed to start: {exc}")
                    comfy_engine.stop()
            if a1111_engine.is_available():
                a1111_engine.start(config)
                backend = "a1111"
                self.active = "a1111"
                note = "Loaded AUTOMATIC1111 because ComfyUI is not ready."
                if comfy_error:
                    note = f"Loaded AUTOMATIC1111 after ComfyUI failed: {comfy_error}"
                self._record(note)
                return {"backend": backend, **self.status()}
            raise RuntimeError(
                "No image backend is available. Install ComfyUI or keep a local AUTOMATIC1111 runtime."
                + (f" ComfyUI error: {comfy_error}" if comfy_error else "")
            )
        except BaseException:
            self.image_busy = False
            self.active = "idle"
            self._image_guard_held = False
            self._operation.release()
            raise
        finally:
            self._lock.release()

    def release_image(self) -> dict[str, Any]:
        # Release can be invoked from a different thread by the API or shutdown.
        # The operation gate is a plain Lock and is not tied to thread identity.
        with self._lock:
            try:
                self.unload_image_backends()
                self.active = "idle"
                if self.image_busy:
                    self._record("Released the image slot.")
            finally:
                self.image_busy = False
                if self._image_guard_held:
                    self._image_guard_held = False
                    self._operation.release()
            return self.status()


scheduler = ModelScheduler()

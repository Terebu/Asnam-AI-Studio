"""Resource Governor. Enforcement lives outside the language model."""

from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from asnam.config import get_config
from asnam.resources.monitor import ResourceSnapshot, collect_snapshot
from asnam.resources.processes import ProcessControlError, close_allowlisted_apps, close_process

logger = logging.getLogger("asnam.governor")

ResourceMode = Literal["passive", "adaptive", "performance", "dominance", "custom"]

DEFAULT_POLICY: dict[str, Any] = {
    "mode": "adaptive",
    "ram_reserve_mb": 2048,
    "ram_critical_mb": 1024,
    "vram_reserve_mb": 700,
    "disk_reserve_gb": 2.0,
    "idle_unload_seconds": 600,
    "max_context": 4096,
    "min_context": 1024,
    "max_threads": 6,
    "close_allowlist": [],
    "custom_ram_limit_mb": None,
    "custom_vram_limit_mb": None,
    "auto_unload_idle": True,
    "refuse_unsafe_load": True,
}


@dataclass
class LoadPlan:
    allowed: bool
    reason: str
    gpu_layers: int
    context_length: int
    threads: int
    estimated_ram_bytes: int
    actions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ResourceGovernor:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.policy = dict(DEFAULT_POLICY)
        self.last_snapshot: ResourceSnapshot | None = None
        self._snapshot_at = 0.0
        self._snapshot_path: Path | None = None
        self._snapshot_lock = threading.Lock()
        self._language_users = 0
        self.last_actions: list[str] = []
        self.last_inference_at = time.time()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._started = False

    def policy_path(self) -> Path:
        return get_config().data_dir / "governor.json"

    def load_policy(self) -> dict[str, Any]:
        path = self.policy_path()
        if path.is_file():
            try:
                stored = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                stored = {}
            merged = dict(DEFAULT_POLICY)
            for key, value in stored.items():
                if key in DEFAULT_POLICY:
                    merged[key] = value
            self._validate(merged)
            self.policy = merged
        return dict(self.policy)

    def save_policy(self) -> None:
        path = self.policy_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.policy, indent=2), encoding="utf-8")

    def configure(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            next_policy = dict(self.policy)
            for key, value in patch.items():
                if key not in DEFAULT_POLICY:
                    raise ValueError(f"Unknown governor key: {key}")
                next_policy[key] = value
            self._validate(next_policy)
            self.policy = next_policy
            self.save_policy()
            return dict(self.policy)

    def _validate(self, policy: dict[str, Any]) -> None:
        if policy["mode"] not in {"passive", "adaptive", "performance", "dominance", "custom"}:
            raise ValueError("mode must be passive, adaptive, performance, dominance, or custom")
        if int(policy["ram_reserve_mb"]) < 512:
            raise ValueError("ram_reserve_mb must be at least 512")
        if int(policy["ram_critical_mb"]) < 256:
            raise ValueError("ram_critical_mb must be at least 256")
        if not isinstance(policy["close_allowlist"], list):
            raise ValueError("close_allowlist must be a list")

    def snapshot(self, data_dir: Path | None = None, *, fresh: bool = True) -> ResourceSnapshot:
        path = (data_dir or get_config().data_dir).resolve()
        # Dashboard polling may reuse a snapshot for two seconds. Safety decisions always sample fresh.
        with self._snapshot_lock:
            if not fresh and self.last_snapshot is not None and self._snapshot_path == path and time.monotonic() - self._snapshot_at < 2.0:
                return self.last_snapshot
            snap = collect_snapshot(path)
            self.last_snapshot = snap
            self._snapshot_path = path
            self._snapshot_at = time.monotonic()
            return snap

    def mark_inference(self) -> None:
        with self._lock:
            self.last_inference_at = time.time()

    @contextmanager
    def language_activity(self):
        """Prevent an idle timeout from killing a model during a long load or inference."""
        with self._lock:
            self._language_users += 1
            self.last_inference_at = time.time()
        try:
            yield
        finally:
            with self._lock:
                self._language_users -= 1
                self.last_inference_at = time.time()

    def status(self) -> dict[str, Any]:
        snap = self.snapshot(fresh=False)
        with self._lock:
            return {
                "policy": dict(self.policy),
                "snapshot": snap.to_dict(),
                "last_actions": list(self.last_actions),
                "idle_seconds": max(0, int(time.time() - self.last_inference_at)),
                "pressure": self._pressure(snap),
            }

    def _pressure(self, snap: ResourceSnapshot) -> str:
        available_mb = snap.memory_available_bytes / (1024 * 1024)
        if available_mb < float(self.policy["ram_critical_mb"]):
            return "critical"
        if available_mb < float(self.policy["ram_reserve_mb"]):
            return "high"
        gpu = snap.gpus[0] if snap.gpus else None
        if gpu and gpu.get("temperature_c") and float(gpu["temperature_c"]) >= 84:
            return "thermal"
        return "normal"

    def recommend_threads(self, snap: ResourceSnapshot | None = None) -> int:
        snap = snap or self.snapshot()
        logical = max(1, snap.cpu_count)
        mode = self.policy["mode"]
        if mode == "performance":
            threads = min(int(self.policy["max_threads"]), max(1, logical - 1))
        elif mode == "passive":
            threads = min(int(self.policy["max_threads"]), max(1, logical // 2 or 1))
        else:
            threads = min(int(self.policy["max_threads"]), max(1, logical - 2 if logical > 3 else logical - 1))
        if snap.cpu_percent >= 90:
            threads = max(1, threads - 1)
        return threads

    def recommend_context(self, requested: int, snap: ResourceSnapshot | None = None) -> int:
        snap = snap or self.snapshot()
        requested = max(int(self.policy["min_context"]), min(int(requested), int(self.policy["max_context"])))
        if self.policy["mode"] == "passive":
            return requested
        available_mb = snap.memory_available_bytes / (1024 * 1024)
        reserve = float(self.policy["ram_reserve_mb"])
        if self.policy["mode"] == "performance":
            reserve = max(1536.0, reserve - 512)
        if available_mb < reserve + 512:
            return int(self.policy["min_context"])
        if available_mb < reserve + 1536:
            return min(requested, 2048)
        return requested

    def estimate_load_ram_bytes(self, model_bytes: int, context_length: int) -> int:
        # llama.cpp memory-maps the GGUF, so Windows charges most of the file to RAM
        # even when layers are offloaded to the GPU. KV cache and CUDA host buffers add more.
        kv_overhead = max(256, context_length // 4) * 1024 * 1024
        return int(model_bytes + kv_overhead)

    def plan_load(
        self,
        *,
        model_bytes: int,
        block_count: int | None,
        requested_context: int,
        requested_gpu_layers: int | None,
        prefer_gpu: bool,
        vram_free_bytes: int | None,
    ) -> LoadPlan:
        from asnam.models.offload import recommend_gpu_layers

        snap = self.snapshot()
        mode = self.policy["mode"]
        threads = self.recommend_threads(snap)
        context = int(requested_context)
        actions: list[str] = []

        gpu_layers = requested_gpu_layers
        if gpu_layers is None:
            gpu_layers = recommend_gpu_layers(
                model_bytes=model_bytes,
                block_count=block_count,
                vram_free_bytes=vram_free_bytes,
                prefer_gpu=prefer_gpu,
            )

        if mode != "passive":
            context = self.recommend_context(requested_context, snap)
            if context < requested_context:
                actions.append(f"Reduced context from {requested_context} to {context} to protect RAM.")
            if mode == "performance" and prefer_gpu and vram_free_bytes:
                gpu_layers = recommend_gpu_layers(
                    model_bytes=model_bytes,
                    block_count=block_count,
                    vram_free_bytes=vram_free_bytes,
                    prefer_gpu=True,
                )
            if mode == "adaptive" and snap.gpus:
                temp = snap.gpus[0].get("temperature_c")
                if temp is not None and float(temp) >= 82 and gpu_layers > 0:
                    gpu_layers = max(0, gpu_layers - 2)
                    actions.append("Reduced GPU layers because the GPU is hot.")

        estimated = self.estimate_load_ram_bytes(model_bytes, context)
        remaining = snap.memory_available_bytes - estimated
        reserve = int(self.policy["ram_reserve_mb"]) * 1024 * 1024
        critical = int(self.policy["ram_critical_mb"]) * 1024 * 1024
        allowed = True
        reason = "Load is within the current resource policy."

        if mode == "passive":
            return LoadPlan(True, "Passive mode monitors only.", gpu_layers, context, threads, estimated, actions)

        if remaining < reserve:
            actions.append("Available RAM after the estimated mmap load would fall below the Windows reserve.")
            if context > 2048:
                context = 2048
                estimated = self.estimate_load_ram_bytes(model_bytes, context)
                remaining = snap.memory_available_bytes - estimated
                actions.append(f"Context reduced to {context}.")
            if remaining < critical and context > int(self.policy["min_context"]):
                context = int(self.policy["min_context"])
                estimated = self.estimate_load_ram_bytes(model_bytes, context)
                remaining = snap.memory_available_bytes - estimated
                actions.append(f"Context reduced to {context}.")
            if remaining < critical and bool(self.policy["refuse_unsafe_load"]):
                allowed = False
                reason = (
                    "Refusing to load the model because available RAM would drop below the safety reserve. "
                    "Unload other models or free memory first."
                )
            elif remaining < reserve:
                reason = "Load is allowed with reduced context, but RAM will be tight."

        if mode == "custom" and self.policy.get("custom_ram_limit_mb"):
            limit = int(self.policy["custom_ram_limit_mb"]) * 1024 * 1024
            if estimated > limit:
                allowed = False
                reason = "Custom RAM limit would be exceeded by this model load."

        return LoadPlan(allowed, reason, int(gpu_layers), int(context), int(threads), estimated, actions)

    def apply_runtime_pressure(self) -> list[str]:
        from asnam.adapters.llama_cpp import llama_adapter
        from asnam.engines.llama_cpp import engine

        snap = self.snapshot()
        actions: list[str] = []
        mode = self.policy["mode"]
        if mode == "passive":
            with self._lock:
                self.last_actions = ["Passive mode: monitoring only."]
            return list(self.last_actions)

        available_mb = snap.memory_available_bytes / (1024 * 1024)
        idle_for = time.time() - self.last_inference_at
        idle_limit = int(self.policy["idle_unload_seconds"])
        auto_idle = bool(self.policy["auto_unload_idle"])

        # Recheck under the activity lock so idle unload cannot race a new request.
        with self._lock:
            idle_for = time.time() - self.last_inference_at
            if not self._language_users and engine.is_running() and auto_idle and idle_for >= idle_limit:
                engine.stop()
                llama_adapter.loaded_model_id = None
                actions.append(f"Unloaded idle model after {int(idle_for)} seconds.")

        if available_mb < float(self.policy["ram_critical_mb"]) and engine.is_running():
            engine.stop()
            llama_adapter.loaded_model_id = None
            actions.append("Unloaded the model because available RAM entered the critical range.")

        if mode == "dominance" and available_mb < float(self.policy["ram_reserve_mb"]):
            allowlist = list(self.policy.get("close_allowlist") or [])
            if allowlist:
                closed = close_allowlisted_apps(allowlist)
                for item in closed:
                    if item.get("closed"):
                        actions.append(f"Closed allowlisted application {item.get('name')}.")
                    elif item.get("error"):
                        actions.append(str(item["error"]))
            else:
                actions.append("Dominance mode needs an allowlist before closing third-party applications.")

        if not actions:
            actions.append("No resource adjustment was required.")
        with self._lock:
            self.last_actions = actions
        for action in actions:
            if action != "No resource adjustment was required.":
                logger.info("Governor: %s", action)
        return actions

    def close_application(self, pid: int, *, authorized: bool) -> dict[str, Any]:
        mode = self.policy["mode"]
        if mode not in {"dominance", "custom"} and not authorized:
            raise ProcessControlError("Closing third-party applications requires Dominance or Custom mode plus authorization.")
        return close_process(
            pid,
            allowlist=list(self.policy.get("close_allowlist") or []),
            authorized=authorized,
        )

    def start(self) -> None:
        if self._started:
            return
        self.load_policy()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="asnam-governor", daemon=True)
        self._thread.start()
        self._started = True
        logger.info("Resource Governor started in %s mode", self.policy["mode"])

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._thread = None
        self._started = False

    def _loop(self) -> None:
        while not self._stop.wait(5.0):
            try:
                self.apply_runtime_pressure()
            except Exception:
                logger.exception("Resource Governor loop failed")


governor = ResourceGovernor()

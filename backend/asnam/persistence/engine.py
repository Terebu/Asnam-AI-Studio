"""Persistence Engine: budgets, checkpoints, loop detection, pause/resume/stop."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any


class PersistenceEngine:
    def __init__(self) -> None:
        self.pause_requested = False
        self.stop_requested = False

    def reset_controls(self) -> None:
        self.pause_requested = False
        self.stop_requested = False

    def request_pause(self) -> None:
        self.pause_requested = True

    def request_resume(self) -> None:
        self.pause_requested = False

    def request_stop(self) -> None:
        self.stop_requested = True
        self.pause_requested = False

    def budget_exhausted(self, task: dict[str, Any], started_at: float) -> str | None:
        budget = task.get("budget") or {}
        max_iterations = int(budget.get("max_iterations") or 12)
        max_seconds = int(budget.get("max_seconds") or 600)
        if int(task.get("iteration") or 0) >= max_iterations:
            return f"Iteration budget of {max_iterations} was exhausted."
        if time.time() - started_at >= max_seconds:
            return f"Time budget of {max_seconds} seconds was exhausted."
        return None

    def action_fingerprint(self, action: dict[str, Any]) -> str:
        encoded = json.dumps(action, sort_keys=True, default=str)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]

    def detect_loop(self, history: list[str], action: dict[str, Any], limit: int) -> str | None:
        fingerprint = self.action_fingerprint(action)
        recent = history[-limit:]
        if len(recent) >= limit and all(item == fingerprint for item in recent):
            return f"Detected a repeated action loop ({fingerprint})."
        if history.count(fingerprint) >= limit:
            return f"Action {fingerprint} repeated {limit} times without verified completion."
        return None

    def detect_unproductive(self, verification_history: list[bool], window: int = 4) -> str | None:
        if len(verification_history) < window:
            return None
        recent = verification_history[-window:]
        if not any(recent) and len(set(recent)) == 1:
            return "Verification failed repeatedly with no objective progress."
        return None

    def next_strategy(self, current: str, failure: str) -> str:
        lowered = failure.lower()
        if "permission" in lowered:
            return "request-narrower-action"
        if "not found" in lowered or "missing" in lowered:
            return "inspect-then-create"
        if "json" in lowered or "invalid" in lowered:
            return "replan-with-strict-json"
        if current == "inspect-plan-act-verify":
            return "debug-from-last-error"
        if current == "debug-from-last-error":
            return "simplify-and-verify"
        return "inspect-plan-act-verify"


persistence_engine = PersistenceEngine()

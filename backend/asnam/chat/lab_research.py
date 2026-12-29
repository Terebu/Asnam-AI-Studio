"""One bounded public research pass for an explicitly opted-in lab experiment."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from asnam.agent.permissions import get_permissions, PermissionAsk, PermissionDenied
from asnam.chat.auto_research import public_query, research_public, execute_public_research_tool


async def research_lab_topic(topic: str, cancelled: Callable[[], bool]) -> dict[str, Any]:
    """Research only the user-supplied public topic, using the existing read-only policy.

    The caller must enforce opt-in and call at most once per experiment. No lab
    examples, model outputs, attachment contents or history are accepted here.
    No one-shot approval or permission change is performed by this function.
    """
    query = public_query(topic)
    if cancelled():
        return {"status": "cancelled", "sources": []}
    if query is None:
        return {"status": "private_or_unsuitable", "sources": [],
                "reason": "Supply a short public topic without private information, files or links."}

    def denied_state() -> dict[str, Any] | None:
        level = get_permissions().levels.get("internet", "deny")
        if level == "allow_project":
            return None
        return {"status": "denied", "sources": [], "permission_setting": level,
                "reason": "Internet permission must be allowed in settings, or use ordinary chat's research approval."}

    denied = denied_state()
    if denied is not None:
        return denied

    blocked: dict[str, Any] | None = None

    def execute(call: dict[str, Any]) -> dict[str, Any]:
        nonlocal blocked
        # Recheck the persistent setting before each operation: transient chat
        # approvals must not be inherited by a laboratory experiment.
        denied = denied_state()
        if denied is not None:
            blocked = denied
            return {"ok": False, "denied": True, **denied}
        try:
            return execute_public_research_tool(call["name"], call["arguments"])
        except (PermissionAsk, PermissionDenied):
            blocked = denied_state() or {"status": "denied", "sources": [],
                "reason": "Internet permission was refused by the existing policy."}
            return {"ok": False, "denied": True, **blocked}
        except (RuntimeError, ValueError, OSError):
            # The bounded workflow may use its known official-page fallback;
            # never retry a blocked search or expose exception internals.
            return {"ok": False}

    async def invoke(call: dict[str, Any]) -> dict[str, Any]:
        if cancelled():
            return {"ok": False, "cancelled": True}
        result = await asyncio.to_thread(execute, call)
        if cancelled():
            return {"ok": False, "cancelled": True}
        return result

    result = await research_public(query, invoke, cancelled)
    if blocked is not None and result.get("status") != "cancelled":
        result = {**result, **blocked, "sources": []}
    return {"query": query, "sources_untrusted": True, **result}

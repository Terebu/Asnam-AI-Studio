"""Multi-step Chat tool loop. The model sees real tool results and chooses the next action."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from asnam.adapters.base import InferenceRequest
from asnam.agent.permissions import PermissionAsk, PermissionDenied, scoped_action_approvals
from asnam.agent.tools import ToolError
from asnam.chat.language import detect_language, reply_wrong_language
from asnam.chat.permissions import permission_prompt, wait_for_decision
from asnam.chat.tool_parse import strip_tool_call_markup
from asnam.tools.registry import (
    chat_workspace,
    execute_registered_tool,
    list_tool_definitions,
    tool_activity_label,
    tool_permission,
)

MAX_TOOL_STEPS = 8
RESULT_LIMIT = 1200


def _shrink(value: Any, limit: int = 280) -> Any:
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "…"
    if isinstance(value, list):
        return [_shrink(item, limit) for item in value[:6]]
    if isinstance(value, dict):
        skip = {"screenshot", "injection_markers", "html", "content_base64"}
        if "results" in value:
            skip.add("excerpt")
        compact = {}
        for key, item in value.items():
            if key in skip:
                continue
            if key in {"url", "source_url", "path"} and isinstance(item, str):
                compact[key] = item
                continue
            if (
                key == "results"
                and isinstance(item, list)
                and item
                and isinstance(item[0], dict)
                and item[0].get("url")
            ):
                compact[key] = [
                    {
                        "title": str(entry.get("title") or "")[:120],
                        "url": str(entry.get("url") or ""),
                    }
                    if isinstance(entry, dict)
                    else entry
                    for entry in item[:3]
                ]
                compact["note"] = "Search hits only. Page text is not included. Copy URLs exactly."
                continue
            field_limit = 560 if key in {"excerpt", "text", "content", "readme_excerpt", "stdout", "stderr"} else limit
            compact[key] = _shrink(item, field_limit)
        return compact
    return value


def compact_tool_result(payload: dict[str, Any]) -> str:
    compact = _shrink(payload)
    text = json.dumps(compact, ensure_ascii=False, default=str)
    if len(text) <= RESULT_LIMIT:
        return text
    if isinstance(compact, dict) and isinstance(compact.get("result"), dict):
        result = dict(compact["result"])
        result.pop("links", None)
        result.pop("note", None)
        if isinstance(result.get("results"), list):
            result["results"] = [
                {"url": item.get("url")} if isinstance(item, dict) else item
                for item in result["results"][:3]
            ]
        for key in ("excerpt", "text", "content", "stdout", "stderr"):
            if isinstance(result.get(key), str) and len(result[key]) > 240:
                result[key] = result[key][:240] + "…"
        compact = dict(compact)
        compact["result"] = result
        text = json.dumps(compact, ensure_ascii=False, default=str)
        if len(text) <= RESULT_LIMIT:
            return text
        if isinstance(result.get("results"), list) and result["results"]:
            result["results"] = result["results"][:1]
            compact["result"] = result
            text = json.dumps(compact, ensure_ascii=False, default=str)
            if len(text) <= RESULT_LIMIT:
                return text
    urls = []
    blob = json.dumps(payload, ensure_ascii=False, default=str)
    urls = re.findall(r"https?://[^\s\"']+", blob)[:3]
    return json.dumps(
        {
            "tool": payload.get("tool"),
            "ok": payload.get("ok", True),
            "result": {"urls": urls, "detail": "Tool result was shortened to fit the local context."},
        },
        ensure_ascii=False,
    )


def assistant_tool_message(tool_calls: list[dict[str, Any]], content: str = "") -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": content or "",
        "tool_calls": [
            {
                "id": call.get("id"),
                "type": "function",
                "function": {
                    "name": call.get("name") or (call.get("function") or {}).get("name"),
                    "arguments": call.get("arguments") or (call.get("function") or {}).get("arguments") or {},
                },
            }
            for call in tool_calls
        ],
    }


def tool_result_message(call: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "role": "tool",
        "tool_call_id": call.get("id") or call.get("name"),
        "name": call.get("name"),
        "content": compact_tool_result(payload),
    }


async def execute_chat_tool(
    *,
    task_id: int,
    call: dict[str, Any],
    language: str,
    publish,
    update,
    cancelled,
    user_text: str = "",
    project_changes_allowed: bool = True,
    confirm_project_changes: bool = False,
    public_research: bool = False,
) -> dict[str, Any]:
    name = str(call.get("name") or "")
    arguments = dict(call.get("arguments") or {})
    label = tool_activity_label(name, language)
    update(
        status="using_tools",
        message=label,
        log=f"{label}: {name}",
    )
    publish(
        {
            "type": "tool_activity",
            "tool": name,
            "activity": label,
            "arguments": arguments,
            "status": "using_tools",
            "message": label,
        }
    )
    approved_permissions: set[str] = set()
    mutating = name in {"write_file", "replace_text", "run_command"}
    if mutating and not project_changes_allowed:
        result={"ok":False,"tool":name,"detail":"Project changes are disabled for this chat request. Read and report only."}
        publish({"type":"tool_result","tool":name,"ok":False,"result":result,"status":"using_tools"})
        return result
    if mutating and confirm_project_changes:
        target=str(arguments.get("path") or arguments.get("command") or "")[:400]
        preview=str(arguments.get("new") or arguments.get("content") or "")[:300]
        message=(f"Разрешить действие {name} над {target}? {preview}" if language=="ru" else f"Allow {name} on {target}? {preview}")
        update(status="waiting_approval",message=message,log="Waiting for explicit project mutation approval.")
        publish({"type":"permission_request","tool":name,"permission":"project_change","status":"waiting_approval","message":message,"activity":message})
        decision=await wait_for_decision(task_id)
        if cancelled() or decision!="approve":
            result={"ok":False,"tool":name,"denied":True,"detail":"User did not approve this project change."}
            publish({"type":"tool_result","tool":name,"ok":False,"result":result,"status":"using_tools"})
            return result
        approved_permissions.add("terminal" if name=="run_command" else "filesystem")

    def invoke_tool() -> dict[str, Any]:
        # Exactly this tool and arguments are covered by the user's decisions.
        # Never pass a blanket approved=True that authorizes unrelated ASK checks.
        with scoped_action_approvals(approved_permissions):
            if public_research:
                from asnam.chat.auto_research import execute_public_research_tool
                return execute_public_research_tool(name, arguments)
            return execute_registered_tool(
                name, arguments, workspace=chat_workspace(), approved=False, user_text=user_text
            )

    while True:
        if cancelled():
            return {"ok": False, "cancelled": True, "detail": "The task was cancelled."}
        try:
            result = await asyncio.to_thread(invoke_tool)
            publish(
                {
                    "type": "tool_result",
                    "tool": name,
                    "activity": label,
                    "ok": bool(result.get("ok", True)),
                    "result": result.get("result"),
                    "status": "using_tools",
                }
            )
            return result
        except (PermissionAsk, PermissionDenied) as exc:
            needed = getattr(exc, "permission", None)
            if not needed or needed in approved_permissions:
                # Workspace boundaries and hard policy blocks cannot be loosened
                # by repeating a generic approval request.
                failure = {"ok": False, "tool": name, "detail": str(exc), "permission_setting": True}
                publish({"type": "tool_result", "tool": name, "activity": label,
                         "ok": False, "result": failure, "status": "using_tools"})
                return failure
            prompt = permission_prompt(str(needed), language, name)
            if public_research:
                # The exact outward request is visible before a one-time approval.
                target = str(arguments.get("query") or arguments.get("url") or "")
                prompt["message"] += "\n" + target[:1600]
            update(
                status="waiting_approval",
                message=prompt["message"],
                log=f"Waiting for permission '{needed}' before {name}.",
            )
            publish(
                {
                    "type": "permission_request",
                    "permission": needed,
                    "tool": name,
                    "activity": prompt["message"],
                    "message": prompt["message"],
                    "status": "waiting_approval",
                }
            )
            decision = await wait_for_decision(task_id)
            if cancelled() or decision != "approve":
                denied = {
                    "ok": False,
                    "permission": needed,
                    "denied": True,
                    "detail": (
                        f"Permission '{needed}' was not granted. "
                        "This is a permission setting, not a technical outage."
                    ),
                }
                publish(
                    {
                        "type": "tool_result",
                        "tool": name,
                        "activity": label,
                        "ok": False,
                        "result": denied,
                        "status": "using_tools",
                    }
                )
                return denied
            approved_permissions.add(str(needed))
        except PermissionError as exc:
            failure = {
                "ok": False,
                "tool": name,
                "detail": str(exc),
                "permission_setting": True,
            }
            publish(
                {
                    "type": "tool_result",
                    "tool": name,
                    "activity": label,
                    "ok": False,
                    "result": failure,
                    "status": "using_tools",
                }
            )
            return failure
        except (ToolError, ValueError, OSError, RuntimeError) as exc:
            failure = {"ok": False, "tool": name, "detail": str(exc)}
            publish(
                {
                    "type": "tool_result",
                    "tool": name,
                    "activity": label,
                    "ok": False,
                    "result": failure,
                    "status": "using_tools",
                }
            )
            return failure


def should_retry_language(text: str, language: str, user_text: str) -> bool:
    return bool(text.strip()) and reply_wrong_language(text, language, user_text)


def reply_missing_requested_summary(user_text: str, reply: str) -> bool:
    asked = any(token in (user_text or "").lower() for token in ("резюме", "summary", "要約"))
    if not asked:
        return False
    prose = re.sub(r"https?://\S+", " ", reply or "")
    words = [item for item in re.split(r"\s+", prose) if item]
    return len(words) < 35


def reply_asks_user_to_run_tools(text: str) -> bool:
    sample = (text or "").lower()
    markers = ("fetch_url", "research_open", "web_search", "verify_result", "run_command")
    return any(marker in sample for marker in markers)


def reply_has_unknown_url(text: str, tool_events: list[dict[str, Any]]) -> bool:
    reply_urls = [item.rstrip(".,;)]>") for item in re.findall(r"https?://[^\s<>\"]+", text or "")]
    if not reply_urls:
        return False
    known: set[str] = set()
    for event in tool_events:
        blob = json.dumps(event.get("result") or event.get("arguments") or {}, ensure_ascii=False)
        known.update(item.rstrip(".,;)]>") for item in re.findall(r"https?://[^\s\"']+", blob))
    if not known:
        return False
    for url in reply_urls:
        if url in known:
            continue
        if any(item.startswith(url) and item != url for item in known):
            return True
        if not any(url.startswith(item) or item.startswith(url) for item in known):
            return True
    return False


def visible_assistant_text(text: str) -> str:
    return strip_tool_call_markup(text)


def build_request(
    *,
    prompt: str,
    system_prompt: str,
    history: list[dict[str, Any]],
    temperature: float,
    top_p: float,
    max_tokens: int,
    tools: list[dict[str, Any]] | None = None,
) -> InferenceRequest:
    return InferenceRequest(
        prompt=prompt,
        system_prompt=system_prompt,
        history=history,
        temperature=temperature,
        top_p=top_p,
        max_tokens=max_tokens,
        tools=tools if tools is not None else list_tool_definitions(),
    )


def user_language(payload: dict[str, Any]) -> str:
    return detect_language(str(payload.get("message") or ""))

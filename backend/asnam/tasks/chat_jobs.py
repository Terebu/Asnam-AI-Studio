"""Chat generation jobs owned by the backend Task Manager."""

from __future__ import annotations

import asyncio
from contextlib import aclosing
import json
import logging
import time
from typing import Any

from asnam.adapters.base import InferenceRequest
from asnam.adapters.llama_cpp import llama_adapter
from asnam.adapters.openai_compat import lmstudio_adapter, ollama_adapter
from asnam.chat import service as chat_service
from asnam.chat import auto_research as public_research
from asnam.chat.language import build_system_prompt, detect_language, generation_defaults
from asnam.chat.orchestrator import (
    MAX_TOOL_STEPS,
    assistant_tool_message,
    build_request,
    execute_chat_tool,
    reply_asks_user_to_run_tools,
    reply_has_unknown_url,
    reply_missing_requested_summary,
    should_retry_language,
    tool_result_message,
    visible_assistant_text,
)
from asnam.chat.permissions import cancel_wait, resolve_decision
from asnam.config import get_config
from asnam.core.database import session_factory
from asnam.core.models import Conversation, utcnow
from asnam.chat.artifacts import attach_result
from asnam.core.settings_store import SettingsStore
from asnam.engines.llama_cpp import engine
from asnam.models.catalog import find_model
from asnam.resources.scheduler import scheduler
from asnam.security.guardian import audit
from asnam.tasks.manager import task_manager
from asnam.tools.registry import list_tool_definitions

logger = logging.getLogger("asnam.chat.jobs")

ADAPTERS = {
    "llama.cpp": llama_adapter,
    "ollama": ollama_adapter,
    "lmstudio": lmstudio_adapter,
}

FIRST_TOKEN_TIMEOUT = 180.0
TOTAL_TIMEOUT = 900.0
PERSIST_EVERY_SECONDS = 0.4


def start_chat_job(payload: dict[str, Any]) -> dict[str, Any]:
    backend = str(payload.get("backend") or "llama.cpp")
    adapter = ADAPTERS.get(backend)
    if adapter is None:
        raise ValueError(f"Unknown backend: {backend}")

    session = session_factory()
    try:
        conversation_id = payload.get("conversation_id")
        if conversation_id is None:
            conversation = chat_service.create_conversation(
                session,
                backend=backend,
                model_id=str(payload["model_id"]),
                system_prompt=str(payload.get("system_prompt") or ""),
            )
            conversation_id = conversation.id
            history: list[dict[str, str]] = []
        else:
            existing = chat_service.get_conversation(session, int(conversation_id))
            if existing is None:
                raise FileNotFoundError("Conversation not found.")
            active = task_manager.active_chat(int(conversation_id))
            if active:
                raise RuntimeError("This conversation already has an active generation.")
            conversation = session.get(Conversation, int(conversation_id))
            conversation.model_id = str(payload["model_id"])
            conversation.backend = backend
            conversation.system_prompt = str(payload.get("system_prompt") or "")
            session.commit()
            history = [
                {"role": item["role"], "content": item["content"]}
                for item in existing["messages"]
            ]
        if payload.get("regenerate"):
            if conversation_id is None:
                raise RuntimeError("Regenerate requires an existing conversation.")
            existing = chat_service.get_conversation(session, int(conversation_id))
            if existing is None:
                raise FileNotFoundError("Conversation not found.")
            messages = list(existing["messages"])
            if messages and messages[-1]["role"] == "assistant":
                chat_service.update_message(session, int(messages[-1]["id"]), "")
                assistant_message_id = int(messages[-1]["id"])
                messages = messages[:-1]
            else:
                assistant = chat_service.add_message(session, int(conversation_id), "assistant", "")
                assistant_message_id = assistant.id
            user_messages = [item for item in messages if item["role"] == "user"]
            if not user_messages:
                raise RuntimeError("There is no user message to regenerate.")
            user_message_id = int(user_messages[-1]["id"])
            history = [{"role": item["role"], "content": item["content"]} for item in messages[:-1]]
            payload["message"] = user_messages[-1]["content"]
            title = str(payload["message"]).strip().splitlines()[0][:80]
        else:
            user_message = chat_service.add_message(session, int(conversation_id), "user", str(payload["message"]))
            assistant = chat_service.add_message(session, int(conversation_id), "assistant", "")
            user_message_id = user_message.id
            assistant_message_id = assistant.id
            title = str(payload["message"]).strip().splitlines()[0][:80]
    finally:
        session.close()

    job_payload = dict(payload)
    job_payload["conversation_id"] = int(conversation_id)
    job_payload["history"] = history
    job_payload["assistant_message_id"] = assistant_message_id
    job_payload["user_message_id"] = user_message_id
    job_payload["continuation"] = False
    task = task_manager.create_task(
        kind="chat",
        title=title or "Chat generation",
        payload=job_payload,
        conversation_id=int(conversation_id),
        assistant_message_id=assistant_message_id,
        supports_pause=True,
        supports_resume=True,
        message="Queued for local generation.",
    )
    task_manager.spawn(task["id"], run_chat_job)
    audit("chat", f"Started chat task {task['id']} for conversation {conversation_id}.")
    return {
        "task_id": task["id"],
        "conversation_id": int(conversation_id),
        "assistant_message_id": assistant_message_id,
        "user_message_id": user_message_id,
        "task": task_manager.get(task["id"]),
    }


def decide_chat_permission(task_id: int, decision: str) -> dict[str, Any]:
    current = task_manager.get(task_id, include_logs=False)
    if current is None:
        raise KeyError(task_id)
    if current.get("status") != "waiting_approval":
        raise RuntimeError("This chat task is not waiting for a permission decision.")
    return resolve_decision(task_id, decision)


def resume_chat_job(task_id: int) -> dict[str, Any]:
    current = task_manager.get(task_id)
    if current is None:
        raise KeyError(task_id)
    payload = dict(current.get("payload") or {})
    if task_manager.is_running(task_id):
        raise RuntimeError("This chat task is still stopping. Resume again in a moment.")
    payload["continuation"] = True
    payload["partial_text"] = current.get("partial_text") or ""
    session = session_factory()
    try:
        from asnam.tasks import store

        row = store.get_task(session, task_id)
        if row is None:
            raise KeyError(task_id)
        store.update_task(
            session,
            row,
            status="queued",
            message="Queued to continue from the saved partial reply. This is not token-level recovery.",
            error="",
            finished_at=None,
            payload_json=payload,
        )
        store.add_log(
            session,
            task_id,
            "Resume requested. llama.cpp cannot restore exact token state, so generation continues from the saved text.",
        )
    finally:
        session.close()
    task_manager.spawn(task_id, run_chat_job)
    return task_manager.get(task_id) or current


async def run_chat_job(task_id: int) -> None:
    current = task_manager.get(task_id, include_logs=False)
    if current is None:
        return
    payload = dict(current.get("payload") or {})
    backend = str(payload.get("backend") or "llama.cpp")
    adapter = ADAPTERS[backend]
    conversation_id = int(payload["conversation_id"])
    assistant_message_id = int(payload["assistant_message_id"])
    started = time.perf_counter()
    first_token_at: float | None = None
    token_events = 0
    collected = str(payload.get("partial_text") or current.get("partial_text") or "")
    last_persist = 0.0
    gpu_held = False

    def metrics() -> dict[str, Any]:
        elapsed = time.perf_counter() - started
        generated = token_events
        ttft = None if first_token_at is None else round((first_token_at - started) * 1000)
        tps = None
        if first_token_at is not None and generated > 0:
            gen_elapsed = max(time.perf_counter() - first_token_at, 0.001)
            tps = round(generated / gen_elapsed, 2)
        return {
            "elapsed_ms": int(elapsed * 1000),
            "ttft_ms": ttft,
            "tokens_per_second": tps,
            "token_events": generated,
            "generated_tokens": generated,
            "characters": len(collected),
        }

    def persist(force: bool = False) -> None:
        nonlocal last_persist
        now = time.perf_counter()
        if not force and now - last_persist < PERSIST_EVERY_SECONDS:
            return
        session = session_factory()
        try:
            chat_service.upsert_assistant_message(session, conversation_id, collected, assistant_message_id)
        finally:
            session.close()
        last_persist = now
        task_manager.update(
            task_id,
            partial_text=collected,
            metrics_json=metrics(),
            progress=min(95, 10 + token_events),
        )

    try:
        # Simple read-only local facts have a reliable OS-backed path. Do not
        # require the LLM to guess a tool or load several GB of weights first.
        from asnam.chat.local_status import disk_request, format_disk_usage
        disk = disk_request(str(payload.get("message") or ""), payload.get("history")) if payload.get("tools_enabled", True) and not payload.get("continuation") else None
        if disk is not None and not task_manager.cancelled(task_id):
            lang = detect_language(str(payload.get("message") or ""))
            def publish_disk(event: dict[str, Any]) -> None:
                task_manager.publish(task_id, dict(event, task_id=task_id, conversation_id=conversation_id))
            result = await execute_chat_tool(
                task_id=task_id, call={"name": "system_disk_usage", "arguments": {"drive": disk}},
                language=lang, publish=publish_disk, update=lambda **fields: task_manager.update(task_id, **fields),
                cancelled=lambda: task_manager.cancelled(task_id), user_text=str(payload.get("message") or ""),
                project_changes_allowed=False,
            )
            if result.get("cancelled") or task_manager.cancelled(task_id):
                task_manager.finish(task_id, "cancelled", "Local inspection cancelled.")
                return
            collected = format_disk_usage(result.get("result") or {"disks": [], "unavailable": []}, lang)
            persist(force=True)
            task_manager.update(task_id, partial_text=collected, metrics_json=metrics(), progress=100)
            task_manager.finish(task_id, "completed", "Local disk inspection completed.")
            task_manager.publish(task_id, {"type": "done", "done": True, "text": collected, "conversation_id": conversation_id, "task_id": task_id, "metrics": metrics(), "status": "completed"})
            return
        task_manager.update(
            task_id,
            status="queued",
            message="Waiting for the local GPU slot.",
            started_at=utcnow(),
            log="Chat task entered the queue.",
        )
        await task_manager.acquire_gpu(f"chat:{task_id}")
        gpu_held = True
        if task_manager.cancelled(task_id):
            persist(force=True)
            task_manager.finish(task_id, "cancelled", "Generation cancelled before the model started.", persist_partial=True)
            return

        if not await adapter.is_available():
            raise RuntimeError(f"{backend} is not available.")

        async with scheduler.language_session():
            if backend == "llama.cpp":
                model = find_model(get_config().models_dir, str(payload["model_id"]))
                if model is None:
                    raise FileNotFoundError("Model not found.")
                needs_load = llama_adapter.loaded_model_id != payload["model_id"] or not engine.is_running()
                if needs_load:
                    task_manager.update(
                        task_id,
                        status="loading_model",
                        message="Loading the local model. The first load from disk can take several minutes.",
                        progress=8,
                        log="Loading llama.cpp model.",
                    )
                    session = session_factory()
                    try:
                        settings = SettingsStore(session).get_all()
                    finally:
                        session.close()
                    if scheduler.image_busy:
                        task_manager.update(
                            task_id,
                            status="queued",
                            message="Waiting for image generation to finish before loading the language model.",
                            log="Waiting for the image GPU slot.",
                        )
                    await asyncio.to_thread(scheduler.prepare_language, 600)
                    await llama_adapter.load_model(
                        str(payload["model_id"]),
                        prefer_gpu=bool(settings.get("prefer_gpu", True)),
                        context_length=payload.get("context_length") or 4096,
                    )
            else:
                task_manager.update(
                    task_id,
                    status="loading_model",
                    message=f"Selecting the {backend} model.",
                    progress=8,
                    log=f"Selecting {backend} model.",
                )
                await adapter.load_model(str(payload["model_id"]))

        if task_manager.cancelled(task_id):
            persist(force=True)
            task_manager.finish(task_id, "cancelled", "Generation cancelled while the model was loading.", persist_partial=True)
            return

        task_manager.update(
            task_id,
            status="processing_context",
            message="Processing the conversation context.",
            progress=15,
            log="Sending the prompt to the inference engine.",
        )

        history = list(payload.get("history") or [])
        prompt = str(payload.get("message") or "")
        language = detect_language(prompt)
        defaults = generation_defaults(language)
        system_prompt = build_system_prompt(prompt, str(payload.get("system_prompt") or ""))
        temperature = float(payload.get("temperature") or defaults["temperature"])
        top_p = float(payload.get("top_p") or defaults["top_p"])
        max_tokens = int(payload.get("max_tokens") or 512)
        tools = list_tool_definitions() if backend == "llama.cpp" and payload.get("tools_enabled", True) else []
        allow_changes = bool(payload.get("allow_project_changes",False))
        # This is per-turn opt-in, independent from general model tool access.
        auto_research = bool(payload.get("auto_research", False))
        research_state = dict(payload.get("automatic_research_state") or {}) if auto_research else {}
        research_attempted = bool(research_state)
        research_sources: list[dict[str, str]] = list(research_state.get("sources") or [])
        original_question = str(payload.get("message") or "")
        if auto_research:
            # Model-proposed queries may include data from history or local tools.
            # Only the bounded backend workflow may issue a web lookup in this mode.
            tools = [t for t in tools if t.get("function", {}).get("name") not in public_research.NETWORK_TOOLS]
            system_prompt += "\n" + public_research.INSTRUCTION
        if not allow_changes:
            tools=[t for t in tools if t.get("function",{}).get("name") not in {"write_file","replace_text","run_command"}]
            system_prompt += "\nProject changes are disabled in this request. Read and report only; do not call writing or terminal tools."
        if tools:
            max_tokens = min(max_tokens, 640)
        tool_events: list[dict[str, Any]] = list(payload.get("tool_events") or [])
        loop_history = list(payload.get("tool_history") or [])
        if payload.get("continuation") and collected:
            history = history + [{"role": "assistant", "content": collected}]
            prompt = (
                "Continue the assistant reply from the saved partial text. "
                "Do not repeat text that is already written."
            )
            tools = []

        async def stream_once(request: InferenceRequest, *, hide_tokens: bool) -> dict[str, Any]:
            nonlocal collected, token_events, first_token_at
            step_text = ""
            tool_calls: list[dict[str, Any]] = []
            finish_reason = None
            stream = adapter.stream_events(request) if hasattr(adapter, "stream_events") else _token_events(adapter, request)
            async with aclosing(stream):
                async for event in stream:
                    if task_manager.cancelled(task_id):
                        cancel_wait(task_id)
                        persist(force=True)
                        task_manager.finish(task_id, "cancelled", "Generation cancelled. Partial text was kept.", persist_partial=True)
                        return {"cancelled": True}
                    if task_manager.pause_requested(task_id):
                        persist(force=True)
                        payload["tool_history"] = loop_history
                        payload["tool_events"] = tool_events
                        task_manager.update(
                            task_id,
                            status="paused",
                            message="Generation paused. Partial text was kept. Resume continues from that text.",
                            metrics_json=metrics(),
                            payload_json=payload,
                            log="Generation paused.",
                        )
                        return {"paused": True}
                    elapsed = time.perf_counter() - started
                    if first_token_at is None and elapsed > FIRST_TOKEN_TIMEOUT:
                        raise TimeoutError("The model did not produce a first token before the timeout.")
                    if elapsed > TOTAL_TIMEOUT:
                        raise TimeoutError("Generation exceeded the local time limit.")
                    if event.get("status") == "processing_context":
                        task_manager.update(
                            task_id,
                            status="processing_context",
                            message="The engine is processing the prompt.",
                            metrics_json=metrics(),
                        )
                        continue
                    if event.get("tool_call_delta") and first_token_at is None:
                        first_token_at = time.perf_counter()
                    token = event.get("token")
                    if token:
                        if first_token_at is None:
                            first_token_at = time.perf_counter()
                        step_text += str(token)
                        if not hide_tokens:
                            collected += str(token)
                            token_events += 1
                            persist()
                            if token_events == 1 or token_events % 24 == 0:
                                task_manager.update(
                                    task_id,status="generating",message="Generating a response.",progress=20,metrics_json=metrics(),
                                )
                            task_manager.publish(
                                task_id,
                                {
                                    "type": "token",
                                    "token": token,
                                    "text": collected,
                                    "conversation_id": conversation_id,
                                    "task_id": task_id,
                                    "metrics": metrics(),
                                    "status": "generating",
                                },
                            )
                    if event.get("tool_calls") is not None:
                        tool_calls = list(event.get("tool_calls") or [])
                        finish_reason = event.get("finish_reason")
                    usage = event.get("usage") or {}
                    if usage:
                        current_metrics = metrics()
                        if usage.get("completion_tokens") is not None:
                            current_metrics["generated_tokens"] = usage.get("completion_tokens")
                        if usage.get("prompt_tokens") is not None:
                            current_metrics["prompt_tokens"] = usage.get("prompt_tokens")
                        task_manager.update(task_id, metrics_json=current_metrics)
            return {
                "text": step_text,
                "tool_calls": tool_calls,
                "finish_reason": finish_reason,
            }

        async def ensure_language_loaded() -> None:
            if backend != "llama.cpp":
                return
            needs_load = llama_adapter.loaded_model_id != payload["model_id"] or not engine.is_running()
            if not needs_load:
                return
            task_manager.update(
                task_id,
                status="loading_model",
                message="Loading the local model. The first load from disk can take several minutes.",
                progress=8,
                log="Loading llama.cpp model.",
            )
            session = session_factory()
            try:
                settings = SettingsStore(session).get_all()
            finally:
                session.close()
            if scheduler.image_busy:
                task_manager.update(
                    task_id,
                    status="queued",
                    message="Waiting for image generation to finish before loading the language model.",
                    log="Waiting for the image GPU slot.",
                )
            await asyncio.to_thread(scheduler.prepare_language, 600)
            if engine.is_running():
                await llama_adapter.unload_model()
            await llama_adapter.load_model(
                str(payload["model_id"]),
                prefer_gpu=bool(settings.get("prefer_gpu", True)),
                context_length=payload.get("context_length") or 4096,
            )

        current_prompt = prompt
        current_history = history + loop_history
        final_text = collected
        language_retry_used = 0
        url_retry_used = False
        tool_handoff_retry_used = False
        summary_retry_used = False
        completed_tool_calls: dict[str, dict[str,Any]] = {}

        def research_publish(event: dict[str, Any]) -> None:
            event = dict(event, conversation_id=conversation_id, task_id=task_id)
            tool_events.append(event)
            payload["tool_events"] = tool_events
            # This is untrusted source data kept in the current job only, not a KB.
            task_manager.update(task_id, payload_json=payload, message=str(event.get("message") or event.get("activity") or ""))
            task_manager.publish(task_id, event)

        async def invoke_research(call: dict[str, Any]) -> dict[str, Any]:
            return await execute_chat_tool(
                task_id=task_id, call=call, language=language, public_research=True,
                publish=research_publish, update=lambda **fields: task_manager.update(task_id, **fields),
                cancelled=lambda: task_manager.cancelled(task_id), user_text=original_question,
            )

        if research_attempted:
            # A resumed job never silently reruns network activity from a partial checkpoint.
            if research_sources:
                current_prompt = public_research.synthesis_prompt(original_question, research_sources)
                current_history = []
                tools = []
                collected = ""
            else:
                final_text = public_research.no_evidence_reply(str(research_state.get("status") or "interrupted"), language)

        for step in range(MAX_TOOL_STEPS + 1):
            if research_attempted and not research_sources:
                break
            if step == MAX_TOOL_STEPS and tools:
                tools=[]
                current_prompt="Answer the user from the actual tool results. Do not retry tools."
            hide_tokens = bool(tools) and step < MAX_TOOL_STEPS
            # Buffer the first local draft: never flash an unsupported guess before research.
            buffer_research_draft = auto_research and not research_attempted
            request = build_request(
                prompt=current_prompt,
                system_prompt=system_prompt,
                history=current_history,
                temperature=temperature,
                top_p=top_p,
                max_tokens=max_tokens,
                tools=tools,
            )
            if not tools:
                request = InferenceRequest(
                    prompt=current_prompt,
                    system_prompt=system_prompt,
                    history=current_history,
                    temperature=temperature,
                    top_p=top_p,
                    max_tokens=max_tokens,
                    stop=list(payload.get("stop") or []),
                )
            try:
                async with scheduler.language_session():
                    await ensure_language_loaded()
                    outcome = await stream_once(request, hide_tokens=buffer_research_draft)
            except RuntimeError as exc:
                detail = str(exc)
                if "exceed_context_size" not in detail and "exceeds the available context size" not in detail:
                    raise
                if len(loop_history) > 2:
                    loop_history = loop_history[-2:]
                    current_history = history + loop_history
                    payload["tool_history"] = loop_history
                    task_manager.update(
                        task_id,
                        payload_json=payload,
                        log="Trimmed tool history after the local context filled up.",
                    )
                    continue
                raise
            if outcome.get("cancelled") or outcome.get("paused"):
                return
            tool_calls = list(outcome.get("tool_calls") or [])
            step_text = visible_assistant_text(str(outcome.get("text") or ""))
            # A missing-knowledge signal or current-fact question triggers one bounded
            # public research pass; no query from model arguments is ever executed.
            proposed_web_call = any(str(call.get("name") or "") in public_research.NETWORK_TOOLS for call in tool_calls)
            if auto_research and not research_attempted and (
                proposed_web_call or public_research.should_research(original_question, step_text, tool_calls)
            ):
                research_attempted = True
                research_state = {"status": "interrupted", "sources": []}
                payload["automatic_research_state"] = research_state
                task_manager.update(task_id, payload_json=payload, log="Local response needs public-source verification.")
                research_state = await public_research.research_public(original_question, invoke_research,
                    lambda: task_manager.cancelled(task_id))
                payload["automatic_research_state"] = research_state
                task_manager.update(task_id, payload_json=payload)
                if research_state["status"] == "cancelled":
                    persist(force=True)
                    task_manager.finish(task_id, "cancelled", "Automatic research was cancelled.", persist_partial=True)
                    return
                research_sources = list(research_state.get("sources") or [])
                if not research_sources:
                    final_text = public_research.no_evidence_reply(str(research_state.get("status")), language)
                    break
                collected = ""
                current_prompt = public_research.synthesis_prompt(original_question, research_sources)
                current_history = []
                tools = []  # Untrusted web content cannot initiate actions.
                system_prompt = build_system_prompt(original_question, "")
                if step == MAX_TOOL_STEPS:
                    final_text = public_research.render_sourced_answer(
                        public_research.no_evidence_reply("no_evidence", language), research_sources, language)
                    break
                continue
            if (not tool_calls or not tools) and (hide_tokens or buffer_research_draft) and step_text and not collected:
                collected = step_text
                persist(force=True)
                task_manager.publish(
                    task_id,
                    {
                        "type": "snapshot_text",
                        "text": collected,
                        "conversation_id": conversation_id,
                        "task_id": task_id,
                        "metrics": metrics(),
                        "status": "generating",
                    },
                )
            if tool_calls and tools:
                loop_history.append(assistant_tool_message(tool_calls, step_text))
                current_history = history + loop_history
                current_prompt = ""
                repeated_call=False
                for call in tool_calls:
                    def publish(event: dict[str, Any]) -> None:
                        event = dict(event)
                        event["conversation_id"] = conversation_id
                        event["task_id"] = task_id
                        tool_events.append(event)
                        payload["tool_events"] = tool_events
                        task_manager.update(task_id, payload_json=payload, message=str(event.get("message") or event.get("activity") or ""))
                        task_manager.publish(task_id, event)

                    def update(**fields: Any) -> None:
                        task_manager.update(task_id, **fields)

                    signature=json.dumps({"name":call.get("name"),"arguments":call.get("arguments") or {}},sort_keys=True,ensure_ascii=False,default=str)
                    cached=signature in completed_tool_calls
                    if cached:
                        # Identical requests (especially repeated mutations) never execute twice in one turn.
                        result=completed_tool_calls[signature]
                        repeated_call=True
                        task_manager.update(task_id,log="Repeated identical tool call blocked; reused previous result.")
                    else:
                        result = await execute_chat_tool(
                            task_id=task_id,
                            call=call,
                            language=language,
                            publish=publish,
                            update=update,
                            cancelled=lambda: task_manager.cancelled(task_id),
                            user_text=str(payload.get("message") or ""),
                            project_changes_allowed=allow_changes,
                            confirm_project_changes=True,
                        )
                        completed_tool_calls[signature]=result
                    if result.get("cancelled"):
                        persist(force=True)
                        task_manager.finish(task_id, "cancelled", "Generation cancelled. Partial text was kept.", persist_partial=True)
                        return
                    loop_history.append(tool_result_message(call, result))
                    if not cached and str(call.get("name") or "") == "image_generate" and result.get("ok"):
                        session = session_factory()
                        try:
                            artifact_id = attach_result(session, assistant_message_id, result)
                            if artifact_id:
                                task_manager.publish(task_id,{"type":"image_artifact","conversation_id":conversation_id,"task_id":task_id,"message_id":assistant_message_id,"artifact_id":artifact_id})
                        except (ValueError,OSError) as exc:
                            logger.warning("Could not attach generated image: %s",exc)
                        finally:
                            session.close()
                        # Re-load the selected language model only when another inference step needs it.
                history_limit = 1600 if int(getattr(engine, "context_length", 0) or 0) <= 2048 else 3500
                if len(json.dumps(loop_history, ensure_ascii=False, default=str)) > history_limit:
                    loop_history = loop_history[-4:]
                current_history = history + loop_history
                payload["tool_history"] = loop_history
                payload["tool_events"] = tool_events
                task_manager.update(task_id, payload_json=payload)
                if repeated_call:
                    tools=[]
                    current_prompt="The requested tool has already returned its result. Answer the original user request directly, without repeating the tool or inventing details."
                    collected=""
                continue
            final_text = visible_assistant_text(collected or step_text)
            if auto_research:
                if research_sources:
                    final_text = public_research.render_sourced_answer(final_text, research_sources, language)
                    break
                final_text = public_research.clean_marker(final_text)
            if (
                language_retry_used < 2
                and should_retry_language(final_text, language, str(payload.get("message") or ""))
            ):
                language_retry_used += 1
                collected = ""
                rewrite = {
                    "ru": "Перепиши ответ только на русском языке. Не добавляй китайские или другие посторонние фрагменты.",
                    "ja": "回答は日本語だけで書き直してください。関係のない外国語を混ぜないでください。",
                }.get(language, "Rewrite the answer in the user's language only. Do not include unrelated foreign-language fragments.")
                current_prompt = f"{payload.get('message')}\n\n{rewrite}"
                current_history = history + loop_history
                tools = []
                task_manager.update(task_id, log="Retrying the reply to keep the user's language.")
                continue
            if not url_retry_used and reply_has_unknown_url(final_text, tool_events):
                url_retry_used = True
                collected = ""
                current_prompt = (
                    f"{payload.get('message')}\n\n"
                    "Rewrite the answer using only exact URLs from the tool results. "
                    "Do not invent or shorten a source URL."
                )
                current_history = history + loop_history
                continue
            if not tool_handoff_retry_used and reply_asks_user_to_run_tools(final_text):
                tool_handoff_retry_used = True
                collected = ""
                current_prompt = (
                    f"{payload.get('message')}\n\n"
                    "Complete the task yourself. Do not ask the user to call tools. "
                    "Give the requested summary and an exact source URL from the tool results."
                )
                current_history = history + loop_history
                continue
            if not summary_retry_used and reply_missing_requested_summary(str(payload.get("message") or ""), final_text):
                summary_retry_used = True
                collected = ""
                current_prompt = (
                    f"{payload.get('message')}\n\n"
                    "Write the requested summary now. Use an exact source URL from the tool results. "
                    "Open a result first if you have not read the page yet."
                )
                current_history = history + loop_history
                continue
            break

        collected = final_text.strip()
        persist(force=True)
        text = collected.strip()
        if not text:
            raise RuntimeError("The model returned an empty response.")
        session = session_factory()
        try:
            chat_service.upsert_assistant_message(session, conversation_id, text, assistant_message_id)
        finally:
            session.close()
        task_manager.update(task_id, partial_text=text, metrics_json=metrics(), progress=100)
        task_manager.finish(task_id, "completed", "Generation completed.")
        task_manager.publish(
            task_id,
            {
                "type": "done",
                "done": True,
                "text": text,
                "conversation_id": conversation_id,
                "task_id": task_id,
                "metrics": metrics(),
                "status": "completed",
            },
        )
    except Exception:
        persist(force=True)
        raise
    finally:
        if gpu_held:
            task_manager.release_gpu()


async def _token_events(adapter, request: InferenceRequest):
    async for token in adapter.stream(request):
        yield {"token": token}

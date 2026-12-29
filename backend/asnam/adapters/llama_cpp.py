"""llama.cpp adapter using the OpenAI-compatible local server API."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from asnam.adapters.base import InferenceAdapter, InferenceRequest, InferenceResult
from asnam.config import get_config
from asnam.engines.llama_cpp import engine
from asnam.models.catalog import find_model
from asnam.hardware.detector import detect_gpus
from asnam.resources.governor import governor


class LlamaCppAdapter(InferenceAdapter):
    backend_id = "llama.cpp"
    display_name = "llama.cpp"

    def __init__(self) -> None:
        self.loaded_model_id: str | None = None

    async def is_available(self) -> bool:
        return engine.is_available(get_config())

    async def list_models(self) -> list[dict[str, Any]]:
        from asnam.models.catalog import scan_models

        return scan_models(get_config().models_dir)

    async def load_model(self, model_id: str, **kwargs: Any) -> None:
        from asnam.resources.scheduler import scheduler
        async with scheduler.language_session():
            # Shield the thread so a cancelled caller cannot release the model gate
            # while the thread is still creating a heavy local server.
            work = asyncio.create_task(asyncio.to_thread(self._load_model_sync, model_id, kwargs))
            try:
                await asyncio.shield(work)
            except asyncio.CancelledError:
                await work
                raise

    def _load_model_sync(self, model_id: str, kwargs: dict[str, Any]) -> None:
        config = get_config()
        if self.loaded_model_id == model_id and engine.is_running():
            governor.mark_inference()
            return
        model = find_model(config.models_dir, model_id)
        if model is None:
            raise FileNotFoundError(f"Unknown model id: {model_id}")
        if not model["readable"]:
            raise ValueError(model.get("error") or "Model metadata could not be read.")
        from asnam.resources.scheduler import scheduler

        scheduler.prepare_language()
        # Plan from RAM/VRAM released by the previous model, not while both
        # would be counted as resident. The selected model is already validated.
        if engine.is_running() or self.loaded_model_id is not None:
            engine.stop()
            self.loaded_model_id = None

        prefer_gpu = bool(kwargs.get("prefer_gpu", True))
        gpus = detect_gpus()
        vram_free = gpus[0].vram_free_bytes if gpus else None
        requested_context = kwargs.get("context_length") or model.get("context_length") or 4096
        requested_context = int(min(int(requested_context), 4096))
        plan = governor.plan_load(
            model_bytes=int(model["size_bytes"]),
            block_count=model.get("block_count"),
            requested_context=requested_context,
            requested_gpu_layers=kwargs.get("gpu_layers"),
            prefer_gpu=prefer_gpu,
            vram_free_bytes=vram_free,
        )
        if not plan.allowed:
            raise RuntimeError(plan.reason)
        governor.mark_inference()
        engine.start(
            config,
            path_from_model(model),
            gpu_layers=int(plan.gpu_layers),
            context_length=int(plan.context_length),
            threads=int(plan.threads),
        )
        governor.mark_inference()
        self.loaded_model_id = model_id

    async def unload_model(self) -> None:
        from asnam.resources.scheduler import scheduler
        async with scheduler.language_session():
            await asyncio.to_thread(engine.stop)
            self.loaded_model_id = None

    def _messages(self, request: InferenceRequest) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        for item in request.history:
            message = dict(item)
            if message.get("role") == "assistant" and message.get("tool_calls"):
                serialized = []
                for call in message["tool_calls"]:
                    function = call.get("function") if isinstance(call.get("function"), dict) else call
                    arguments = function.get("arguments")
                    if isinstance(arguments, dict):
                        arguments = json.dumps(arguments, ensure_ascii=False)
                    serialized.append(
                        {
                            "id": call.get("id") or function.get("name"),
                            "type": "function",
                            "function": {
                                "name": function.get("name") or call.get("name"),
                                "arguments": arguments or "{}",
                            },
                        }
                    )
                message["tool_calls"] = serialized
                message.setdefault("content", "")
            messages.append(message)
        if request.prompt:
            messages.append({"role": "user", "content": request.prompt})
        return messages

    def _payload(self, request: InferenceRequest, stream: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.loaded_model_id or "local",
            "messages": self._messages(request),
            "temperature": request.temperature,
            "top_p": request.top_p,
            "max_tokens": request.max_tokens,
            "stream": stream,
        }
        tools = request.tools or request.extra.get("tools") or []
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if request.extra.get("route_json") is True:
            # llama.cpp supports constrained JSON generation for the separate local planner.
            payload["response_format"] = {"type": "json_object"}
        if stream:
            payload["stream_options"] = {"include_usage": True}
        stop = list(request.stop or [])
        for token in ("<|im_end|>", "<|im_start|>"):
            if token not in stop:
                stop.append(token)
        payload["stop"] = stop
        return payload

    async def generate(self, request: InferenceRequest) -> InferenceResult:
        from asnam.resources.scheduler import scheduler
        async with scheduler.language_session():
            return await self._generate(request)

    async def _generate(self, request: InferenceRequest) -> InferenceResult:
        if not engine.is_running():
            raise RuntimeError("No llama.cpp model is loaded.")
        governor.mark_inference()
        async with httpx.AsyncClient(timeout=300.0) as client:
            response = await client.post(
                f"{engine.base_url}/v1/chat/completions",
                json=self._payload(request, stream=False),
            )
            if response.status_code >= 400:
                raise RuntimeError(
                    f"llama.cpp rejected the chat request ({response.status_code}): {response.text[:800]}"
                )
            data = response.json()
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        usage = data.get("usage") or {}
        from asnam.chat.tool_parse import normalize_tool_call, parse_tool_calls_from_text

        tool_calls = []
        for index, item in enumerate(message.get("tool_calls") or []):
            if isinstance(item, dict):
                normalized = normalize_tool_call(item, index)
                if normalized:
                    tool_calls.append(normalized)
        text = str(message.get("content") or "")
        if not tool_calls:
            tool_calls = parse_tool_calls_from_text(text)
        return InferenceResult(
            text=text,
            model_id=self.loaded_model_id or "",
            backend=self.backend_id,
            tokens_in=usage.get("prompt_tokens"),
            tokens_out=usage.get("completion_tokens"),
            finish_reason=choice.get("finish_reason"),
            tool_calls=tool_calls,
        )

    async def stream(self, request: InferenceRequest) -> AsyncIterator[str]:
        async for event in self.stream_events(request):
            token = event.get("token")
            if token:
                yield str(token)

    async def stream_events(self, request: InferenceRequest) -> AsyncIterator[dict[str, Any]]:
        from asnam.resources.scheduler import scheduler
        from contextlib import aclosing
        async with scheduler.language_session():
            async with aclosing(self._stream_events(request)) as events:
                async for event in events:
                    yield event

    async def _stream_events(self, request: InferenceRequest) -> AsyncIterator[dict[str, Any]]:
        if not engine.is_running():
            raise RuntimeError("No llama.cpp model is loaded.")
        governor.mark_inference()
        yield {"status": "processing_context"}
        timeout = httpx.Timeout(connect=10.0, read=180.0, write=30.0, pool=10.0)
        from asnam.chat.tool_parse import finalize_stream_tool_calls, merge_stream_tool_calls, parse_tool_calls_from_text

        streamed_calls: dict[int, dict[str, Any]] = {}
        collected_text = ""
        finish_reason = None
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream(
                    "POST",
                    f"{engine.base_url}/v1/chat/completions",
                    json=self._payload(request, stream=True),
                ) as response:
                    if response.status_code >= 400:
                        detail = (await response.aread()).decode("utf-8", errors="replace")[:800]
                        raise RuntimeError(f"llama.cpp rejected the chat request ({response.status_code}): {detail}")
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if not data or data == "[DONE]":
                            continue
                        try:
                            payload = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        usage = payload.get("usage")
                        if usage:
                            yield {"usage": usage}
                        choices = payload.get("choices") or []
                        if not choices:
                            continue
                        choice = choices[0]
                        if choice.get("finish_reason"):
                            finish_reason = choice.get("finish_reason")
                        delta = choice.get("delta") or {}
                        if delta.get("tool_calls"):
                            merge_stream_tool_calls(streamed_calls, list(delta.get("tool_calls") or []))
                            yield {"tool_call_delta": True}
                        token = delta.get("content")
                        if token:
                            collected_text += str(token)
                            yield {"token": str(token)}
            tool_calls = finalize_stream_tool_calls(streamed_calls)
            if not tool_calls:
                tool_calls = parse_tool_calls_from_text(collected_text)
            if tool_calls or finish_reason:
                yield {"tool_calls": tool_calls, "finish_reason": finish_reason, "text": collected_text}
        except httpx.HTTPError as exc:
            detail = str(exc).strip() or exc.__class__.__name__
            raise RuntimeError(
                f"llama.cpp stream failed: {detail}. The local inference engine stopped before the reply finished."
            ) from exc


def path_from_model(model: dict[str, Any]):
    from pathlib import Path

    return Path(model["path"])


llama_adapter = LlamaCppAdapter()

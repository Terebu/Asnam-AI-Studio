"""Optional OpenAI-compatible local backends: Ollama and LM Studio."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from asnam.adapters.base import InferenceAdapter, InferenceRequest, InferenceResult


class OpenAICompatAdapter(InferenceAdapter):
    def __init__(self, backend_id: str, display_name: str, base_url: str) -> None:
        self.backend_id = backend_id
        self.display_name = display_name
        self.base_url = base_url.rstrip("/")
        self.loaded_model_id: str | None = None

    async def is_available(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=0.8) as client:
                response = await client.get(f"{self.base_url}/v1/models")
                return response.status_code == 200
        except httpx.HTTPError:
            return False

    async def list_models(self) -> list[dict[str, Any]]:
        if not await self.is_available():
            return []
        async with httpx.AsyncClient(timeout=3.0) as client:
            response = await client.get(f"{self.base_url}/v1/models")
            response.raise_for_status()
            payload = response.json()
        models = []
        for item in payload.get("data") or []:
            model_id = str(item.get("id") or "")
            if not model_id:
                continue
            models.append(
                {
                    "id": f"{self.backend_id}:{model_id}",
                    "name": model_id,
                    "filename": model_id,
                    "path": "",
                    "size_bytes": None,
                    "format": "remote-local",
                    "architecture": "unknown",
                    "backend": self.backend_id,
                    "readable": True,
                }
            )
        return models

    async def load_model(self, model_id: str, **kwargs: Any) -> None:
        prefix = f"{self.backend_id}:"
        self.loaded_model_id = model_id[len(prefix) :] if model_id.startswith(prefix) else model_id

    async def unload_model(self) -> None:
        self.loaded_model_id = None

    def _payload(self, request: InferenceRequest, stream: bool) -> dict[str, Any]:
        messages: list[dict[str, str]] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.extend(request.history)
        if request.prompt:
            messages.append({"role": "user", "content": request.prompt})
        payload = {
            "model": self.loaded_model_id,
            "messages": messages,
            "temperature": request.temperature,
            "top_p": request.top_p,
            "max_tokens": request.max_tokens,
            "stream": stream,
            "stop": request.stop or None,
        }
        tools = request.tools or request.extra.get("tools") or []
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        return payload

    async def generate(self, request: InferenceRequest) -> InferenceResult:
        if not self.loaded_model_id:
            raise RuntimeError(f"No {self.display_name} model is selected.")
        async with httpx.AsyncClient(timeout=300.0) as client:
            response = await client.post(
                f"{self.base_url}/v1/chat/completions",
                json=self._payload(request, stream=False),
            )
            response.raise_for_status()
            data = response.json()
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        return InferenceResult(
            text=str(message.get("content") or ""),
            model_id=self.loaded_model_id,
            backend=self.backend_id,
            finish_reason=choice.get("finish_reason"),
        )

    async def stream(self, request: InferenceRequest) -> AsyncIterator[str]:
        if not self.loaded_model_id:
            raise RuntimeError(f"No {self.display_name} model is selected.")
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/v1/chat/completions",
                json=self._payload(request, stream=True),
            ) as response:
                response.raise_for_status()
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
                    choices = payload.get("choices") or []
                    if not choices:
                        continue
                    token = (choices[0].get("delta") or {}).get("content")
                    if token:
                        yield str(token)


ollama_adapter = OpenAICompatAdapter("ollama", "Ollama", "http://127.0.0.1:11434")
lmstudio_adapter = OpenAICompatAdapter("lmstudio", "LM Studio", "http://127.0.0.1:1234")

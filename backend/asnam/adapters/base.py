"""Standard adapter contract for local inference engines.

llama.cpp, Ollama, and optional LM Studio adapters implement this
interface. The desktop UI talks to adapters, never to a specific model family.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any


@dataclass
class InferenceRequest:
    prompt: str
    system_prompt: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    temperature: float = 0.7
    top_p: float = 0.9
    max_tokens: int = 512
    stop: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)
    tools: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class InferenceResult:
    text: str
    model_id: str
    backend: str
    tokens_in: int | None = None
    tokens_out: int | None = None
    finish_reason: str | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


class InferenceAdapter(ABC):
    backend_id: str
    display_name: str

    @abstractmethod
    async def is_available(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    async def list_models(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    async def load_model(self, model_id: str, **kwargs: Any) -> None:
        raise NotImplementedError

    @abstractmethod
    async def unload_model(self) -> None:
        raise NotImplementedError

    @abstractmethod
    async def generate(self, request: InferenceRequest) -> InferenceResult:
        raise NotImplementedError

    @abstractmethod
    async def stream(self, request: InferenceRequest) -> AsyncIterator[str]:
        raise NotImplementedError
        yield ""  # pragma: no cover

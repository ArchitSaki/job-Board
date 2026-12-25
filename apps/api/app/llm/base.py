"""LLM provider contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


class LLMError(Exception):
    """Raised for provider failures. Callers must degrade, never crash."""


class LLMUnavailable(LLMError):
    """No provider is configured, or the budget guard is closed."""


@dataclass
class LLMResult:
    text: str = ""
    data: dict[str, Any] | None = None
    provider: str = "heuristic"
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    cached: bool = False
    ok: bool = False
    error: str = ""
    retries: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class GenerationRequest:
    system: str
    user: str
    model: str
    max_tokens: int = 4096
    temperature: float = 0.2
    #: When set, the provider is asked to emit an object matching this JSON Schema.
    json_schema: dict[str, Any] | None = None
    #: Name given to the structured-output tool/function.
    schema_name: str = "result"
    stop_sequences: list[str] = field(default_factory=list)


class BaseLLMProvider(ABC):
    """Every provider returns an :class:`LLMResult`; it never raises for model errors."""

    name: str = "base"

    @property
    @abstractmethod
    def available(self) -> bool:
        """True when the provider has credentials and its SDK is importable."""

    @abstractmethod
    def generate(self, request: GenerationRequest) -> LLMResult:
        """Run a single completion. Structured output is requested via tool use."""

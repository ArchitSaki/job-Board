"""Concrete LLM providers: Anthropic, OpenAI, Gemini, and a no-op fallback.

SDK imports are lazy so the API boots (and every deterministic feature works)
even when no provider package is installed.
"""

from __future__ import annotations

import json
import time
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger
from app.llm.base import BaseLLMProvider, GenerationRequest, LLMResult
from app.llm.pricing import approximate_tokens

log = get_logger(__name__)

_JSON_INSTRUCTION = (
    "Respond with a single JSON object and nothing else. No prose, no markdown "
    "fences. The object must conform to this JSON Schema:\n"
)


def _extract_json(text: str) -> dict[str, Any] | None:
    """Best-effort JSON extraction from a model response."""
    if not text:
        return None
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = candidate.split("```")[1] if "```" in candidate[3:] else candidate[3:]
        candidate = candidate.removeprefix("json").strip()
    try:
        parsed = json.loads(candidate)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(candidate[start : end + 1])
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    return None


class HeuristicProvider(BaseLLMProvider):
    """The 'no LLM' provider.

    Reporting ``available = False`` is what makes every caller take its
    deterministic path, which is why the product works without API keys.
    """

    name = "heuristic"

    @property
    def available(self) -> bool:
        return False

    def generate(self, request: GenerationRequest) -> LLMResult:
        return LLMResult(
            provider=self.name,
            model="none",
            ok=False,
            error="No LLM provider configured; using deterministic analysis.",
        )


class AnthropicProvider(BaseLLMProvider):
    name = "anthropic"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._client: Any = None

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    def _get_client(self) -> Any:
        if self._client is None:
            import anthropic  # noqa: PLC0415

            self._client = anthropic.Anthropic(
                api_key=self._api_key, timeout=settings.llm_timeout_seconds
            )
        return self._client

    def generate(self, request: GenerationRequest) -> LLMResult:
        started = time.perf_counter()
        result = LLMResult(provider=self.name, model=request.model)
        try:
            client = self._get_client()
            kwargs: dict[str, Any] = {
                "model": request.model,
                "max_tokens": request.max_tokens,
                "temperature": request.temperature,
                "system": request.system,
                "messages": [{"role": "user", "content": request.user}],
            }
            if request.json_schema:
                # Tool use gives schema-constrained output rather than free-form text.
                kwargs["tools"] = [
                    {
                        "name": request.schema_name,
                        "description": "Return the structured result.",
                        "input_schema": request.json_schema,
                    }
                ]
                kwargs["tool_choice"] = {"type": "tool", "name": request.schema_name}

            response = client.messages.create(**kwargs)

            texts: list[str] = []
            for block in response.content:
                if getattr(block, "type", "") == "tool_use":
                    result.data = dict(block.input)
                elif getattr(block, "type", "") == "text":
                    texts.append(block.text)
            result.text = "\n".join(texts)
            if result.data is None and request.json_schema:
                result.data = _extract_json(result.text)

            usage = getattr(response, "usage", None)
            result.input_tokens = getattr(usage, "input_tokens", 0) or 0
            result.output_tokens = getattr(usage, "output_tokens", 0) or 0
            result.ok = result.data is not None or bool(result.text)
        except Exception as exc:  # noqa: BLE001 - provider failures must degrade
            result.error = f"{type(exc).__name__}: {exc}"
            log.warning("llm_call_failed", provider=self.name, error=result.error)
        result.latency_ms = int((time.perf_counter() - started) * 1000)
        return result


class OpenAIProvider(BaseLLMProvider):
    name = "openai"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._client: Any = None

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    def _get_client(self) -> Any:
        if self._client is None:
            from openai import OpenAI  # noqa: PLC0415

            self._client = OpenAI(api_key=self._api_key, timeout=settings.llm_timeout_seconds)
        return self._client

    def generate(self, request: GenerationRequest) -> LLMResult:
        started = time.perf_counter()
        result = LLMResult(provider=self.name, model=request.model)
        try:
            client = self._get_client()
            system = request.system
            if request.json_schema:
                system = f"{system}\n\n{_JSON_INSTRUCTION}{json.dumps(request.json_schema)}"

            kwargs: dict[str, Any] = {
                "model": request.model,
                "max_tokens": request.max_tokens,
                "temperature": request.temperature,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": request.user},
                ],
            }
            if request.json_schema:
                kwargs["response_format"] = {"type": "json_object"}

            response = client.chat.completions.create(**kwargs)
            result.text = response.choices[0].message.content or ""
            if request.json_schema:
                result.data = _extract_json(result.text)

            usage = getattr(response, "usage", None)
            result.input_tokens = getattr(usage, "prompt_tokens", 0) or 0
            result.output_tokens = getattr(usage, "completion_tokens", 0) or 0
            result.ok = result.data is not None or bool(result.text)
        except Exception as exc:  # noqa: BLE001
            result.error = f"{type(exc).__name__}: {exc}"
            log.warning("llm_call_failed", provider=self.name, error=result.error)
        result.latency_ms = int((time.perf_counter() - started) * 1000)
        return result


class GeminiProvider(BaseLLMProvider):
    name = "gemini"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._client: Any = None

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai  # noqa: PLC0415

            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def generate(self, request: GenerationRequest) -> LLMResult:
        started = time.perf_counter()
        result = LLMResult(provider=self.name, model=request.model)
        try:
            client = self._get_client()
            system = request.system
            if request.json_schema:
                system = f"{system}\n\n{_JSON_INSTRUCTION}{json.dumps(request.json_schema)}"

            config: dict[str, Any] = {
                "system_instruction": system,
                "temperature": request.temperature,
                "max_output_tokens": request.max_tokens,
            }
            if request.json_schema:
                config["response_mime_type"] = "application/json"

            response = client.models.generate_content(
                model=request.model, contents=request.user, config=config
            )
            result.text = getattr(response, "text", "") or ""
            if request.json_schema:
                result.data = _extract_json(result.text)

            usage = getattr(response, "usage_metadata", None)
            result.input_tokens = getattr(usage, "prompt_token_count", 0) or approximate_tokens(
                request.system + request.user
            )
            result.output_tokens = getattr(
                usage, "candidates_token_count", 0
            ) or approximate_tokens(result.text)
            result.ok = result.data is not None or bool(result.text)
        except Exception as exc:  # noqa: BLE001
            result.error = f"{type(exc).__name__}: {exc}"
            log.warning("llm_call_failed", provider=self.name, error=result.error)
        result.latency_ms = int((time.perf_counter() - started) * 1000)
        return result


def build_provider(name: str | None = None) -> BaseLLMProvider:
    """Instantiate the configured provider, falling back to heuristic."""
    provider_name = name or settings.effective_llm_provider
    if provider_name == "anthropic":
        return AnthropicProvider(settings.anthropic_api_key)
    if provider_name == "openai":
        return OpenAIProvider(settings.openai_api_key)
    if provider_name == "gemini":
        return GeminiProvider(settings.google_api_key)
    return HeuristicProvider()

"""LLM facade: caching, retries, cost tracking and the monthly budget guard.

Callers use :meth:`LLMClient.structured` and must always handle ``ok=False`` by
falling back to their deterministic implementation.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from app.core.cache import cache
from app.core.config import settings
from app.core.logging import get_logger
from app.llm.base import BaseLLMProvider, GenerationRequest, LLMResult
from app.llm.pricing import estimate_cost
from app.llm.providers import build_provider

log = get_logger(__name__)

ModelTier = Literal["fast", "strong"]

CACHE_TTL_SECONDS = 60 * 60 * 24 * 7  # JD analyses rarely change within a week
MAX_ATTEMPTS = 3
BACKOFF_BASE_SECONDS = 1.5


class LLMClient:
    """Thin orchestration layer over a :class:`BaseLLMProvider`."""

    def __init__(self, provider: BaseLLMProvider | None = None) -> None:
        self._provider = provider or build_provider()

    @property
    def provider(self) -> BaseLLMProvider:
        return self._provider

    @property
    def provider_name(self) -> str:
        return self._provider.name

    @property
    def available(self) -> bool:
        """False when no provider is configured or the monthly budget is spent."""
        return self._provider.available and not self.budget_exhausted()

    def model_for(self, tier: ModelTier) -> str:
        return settings.llm_strong_model if tier == "strong" else settings.llm_fast_model

    # ------------------------------------------------------------ budget
    @staticmethod
    def _budget_key() -> str:
        return f"ai:spend:{datetime.now(UTC):%Y-%m}"

    def month_to_date_usd(self) -> float:
        raw = cache.get(self._budget_key())
        try:
            return float(raw) if raw else 0.0
        except ValueError:
            return 0.0

    def budget_exhausted(self) -> bool:
        if settings.ai_monthly_budget_usd <= 0:
            return False
        return self.month_to_date_usd() >= settings.ai_monthly_budget_usd

    def _record_spend(self, amount: float) -> None:
        if amount <= 0:
            return
        key = self._budget_key()
        cache.set(key, str(round(self.month_to_date_usd() + amount, 6)), ttl=60 * 60 * 24 * 40)

    # ------------------------------------------------------------- calls
    def structured(
        self,
        *,
        operation: str,
        system: str,
        user: str,
        json_schema: dict[str, Any],
        tier: ModelTier = "fast",
        temperature: float = 0.1,
        max_tokens: int | None = None,
        use_cache: bool = True,
        user_id: uuid.UUID | None = None,
        agent_run_id: uuid.UUID | None = None,
    ) -> LLMResult:
        """Request a JSON object conforming to ``json_schema``.

        Never raises: on any failure the result has ``ok=False`` and the caller
        falls back to deterministic logic.
        """
        if not self._provider.available:
            return LLMResult(
                provider=self._provider.name,
                ok=False,
                error="LLM provider not configured.",
            )
        if self.budget_exhausted():
            log.warning("ai_budget_exhausted", operation=operation)
            return LLMResult(
                provider=self._provider.name,
                ok=False,
                error=(
                    f"Monthly AI budget of ${settings.ai_monthly_budget_usd:.2f} reached; "
                    "using deterministic analysis."
                ),
            )

        model = self.model_for(tier)
        cache_key = self._cache_key(operation, model, system, user, json_schema)

        if use_cache:
            cached = cache.get_json(cache_key)
            if cached is not None:
                result = LLMResult(
                    data=cached.get("data"),
                    text=cached.get("text", ""),
                    provider=self._provider.name,
                    model=model,
                    cached=True,
                    ok=True,
                )
                self._record_usage(
                    result, operation, "completion", user_id, agent_run_id, cache_hit=True
                )
                return result

        request = GenerationRequest(
            system=system,
            user=user,
            model=model,
            max_tokens=max_tokens or settings.llm_max_output_tokens,
            temperature=temperature,
            json_schema=json_schema,
            schema_name=operation,
        )

        result = self._generate_with_retries(request)

        if result.ok and result.data is not None and use_cache:
            cache.set_json(
                cache_key, {"data": result.data, "text": result.text}, ttl=CACHE_TTL_SECONDS
            )

        cost = estimate_cost(model, result.input_tokens, result.output_tokens)
        self._record_spend(cost)
        self._record_usage(result, operation, "completion", user_id, agent_run_id, cost=cost)
        return result

    def _generate_with_retries(self, request: GenerationRequest) -> LLMResult:
        result = LLMResult(provider=self._provider.name, model=request.model)
        for attempt in range(MAX_ATTEMPTS):
            result = self._provider.generate(request)
            result.retries = attempt
            if result.ok and (request.json_schema is None or result.data is not None):
                return result
            if attempt < MAX_ATTEMPTS - 1:
                delay = BACKOFF_BASE_SECONDS**attempt
                log.info(
                    "llm_retry",
                    provider=self._provider.name,
                    attempt=attempt + 1,
                    delay_s=delay,
                    error=result.error,
                )
                time.sleep(delay)
        result.ok = False
        if not result.error:
            result.error = "Model did not return a valid structured response."
        return result

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _cache_key(
        operation: str, model: str, system: str, user: str, schema: dict[str, Any]
    ) -> str:
        payload = json.dumps(
            {"o": operation, "m": model, "s": system, "u": user, "j": schema},
            sort_keys=True,
            default=str,
        )
        return f"llm:{hashlib.sha256(payload.encode()).hexdigest()}"

    def _record_usage(
        self,
        result: LLMResult,
        operation: str,
        call_type: str,
        user_id: uuid.UUID | None,
        agent_run_id: uuid.UUID | None,
        cost: float | None = None,
        cache_hit: bool = False,
    ) -> None:
        """Persist an ``ai_usage`` row. Never fails the caller."""
        from app.db.session import session_scope  # noqa: PLC0415 - avoids import cycle
        from app.models.observability import AIUsage  # noqa: PLC0415

        try:
            with session_scope() as session:
                session.add(
                    AIUsage(
                        user_id=user_id,
                        agent_run_id=agent_run_id,
                        provider=result.provider,
                        model=result.model or "unknown",
                        call_type=call_type,
                        operation=operation,
                        input_tokens=result.input_tokens,
                        output_tokens=result.output_tokens,
                        estimated_cost_usd=cost if cost is not None else 0.0,
                        latency_ms=result.latency_ms,
                        cache_hit=cache_hit,
                        success=result.ok,
                        error=result.error[:2000],
                    )
                )
        except Exception as exc:  # noqa: BLE001 - telemetry must never break a request
            log.warning("ai_usage_record_failed", error=str(exc))


_client: LLMClient | None = None


def get_llm_client() -> LLMClient:
    global _client  # noqa: PLW0603 - process-wide singleton
    if _client is None:
        _client = LLMClient()
    return _client


def reset_llm_client() -> None:
    """Test hook: rebuild the client after changing settings."""
    global _client  # noqa: PLW0603
    _client = None

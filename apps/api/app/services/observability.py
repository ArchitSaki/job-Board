"""Agent-run tracing, payload truncation and AI cost reporting."""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models.enums import AgentRunStatus
from app.models.observability import AgentRun, AIUsage, AuditLog
from app.schemas.analytics import AIUsageSummary, BreakdownItem

log = get_logger(__name__)

MAX_PAYLOAD_CHARS = 4000


def truncate_payload(value: Any, limit: int = MAX_PAYLOAD_CHARS) -> Any:
    """Bound a captured payload so ``agent_runs`` rows stay small."""
    if value is None:
        return None
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + f"…[+{len(value) - limit} chars]"
    if isinstance(value, dict):
        return {k: truncate_payload(v, limit // 2) for k, v in list(value.items())[:40]}
    if isinstance(value, list):
        head = [truncate_payload(v, limit // 4) for v in value[:20]]
        if len(value) > 20:
            head.append(f"…[+{len(value) - 20} more]")
        return head
    return value


@contextmanager
def agent_run(
    session: Session,
    agent: str,
    *,
    node: str = "",
    user_id: uuid.UUID | None = None,
    trace_id: str = "",
    parent_run_id: uuid.UUID | None = None,
    input_payload: dict | None = None,
) -> Iterator[AgentRun]:
    """Record one agent/node execution with timing, status and error capture.

    Telemetry failures never propagate: the wrapped work is what matters.
    """
    run = AgentRun(
        user_id=user_id,
        trace_id=trace_id or uuid.uuid4().hex,
        parent_run_id=parent_run_id,
        agent=agent,
        node=node,
        status=AgentRunStatus.RUNNING.value,
        input_payload=truncate_payload(input_payload or {}),
        provider=settings.effective_llm_provider,
    )
    session.add(run)
    session.flush()

    started = time.perf_counter()
    try:
        yield run
    except Exception as exc:
        run.status = AgentRunStatus.FAILED.value
        run.error = f"{type(exc).__name__}: {exc}"[:4000]
        run.duration_ms = int((time.perf_counter() - started) * 1000)
        run.finished_at = datetime.now(UTC)
        try:
            session.flush()
        except Exception:  # noqa: BLE001 - never mask the original failure
            session.rollback()
        log.exception("agent_run_failed", agent=agent, node=node)
        raise
    else:
        if run.status == AgentRunStatus.RUNNING.value:
            run.status = AgentRunStatus.SUCCESS.value
        run.duration_ms = int((time.perf_counter() - started) * 1000)
        run.finished_at = datetime.now(UTC)
        run.output_payload = truncate_payload(run.output_payload)
        session.flush()


def record_audit(
    session: Session,
    *,
    user_id: uuid.UUID | None,
    action: str,
    entity_type: str = "",
    entity_id: str = "",
    human_confirmed: bool = False,
    detail: dict | None = None,
    request_id: str = "",
    ip_address: str = "",
) -> AuditLog:
    """Log a sensitive or human-confirmed action."""
    entry = AuditLog(
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id)[:64],
        human_confirmed=human_confirmed,
        detail=truncate_payload(detail or {}),
        request_id=request_id,
        ip_address=ip_address,
    )
    session.add(entry)
    return entry


def ai_usage_summary(
    session: Session, user_id: uuid.UUID | None = None, *, days: int = 30
) -> AIUsageSummary:
    """Aggregate AI spend and latency for the usage dashboard."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    statement = select(AIUsage).where(AIUsage.created_at >= cutoff)
    if user_id is not None:
        statement = statement.where(AIUsage.user_id == user_id)

    rows = list(session.execute(statement).scalars())

    total_calls = len(rows)
    cache_hits = sum(1 for r in rows if r.cache_hit)
    latencies = [r.latency_ms for r in rows if r.latency_ms > 0]

    by_model: dict[str, list[AIUsage]] = {}
    by_operation: dict[str, list[AIUsage]] = {}
    for row in rows:
        by_model.setdefault(row.model, []).append(row)
        by_operation.setdefault(row.operation or "unknown", []).append(row)

    month_start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_to_date = (
        session.execute(
            select(func.coalesce(func.sum(AIUsage.estimated_cost_usd), 0.0)).where(
                AIUsage.created_at >= month_start
            )
        ).scalar_one()
        or 0.0
    )

    return AIUsageSummary(
        total_calls=total_calls,
        total_input_tokens=sum(r.input_tokens for r in rows),
        total_output_tokens=sum(r.output_tokens for r in rows),
        total_cost_usd=round(sum(r.estimated_cost_usd for r in rows), 4),
        cache_hit_rate=round(cache_hits / total_calls * 100, 1) if total_calls else 0.0,
        avg_latency_ms=round(sum(latencies) / len(latencies), 1) if latencies else 0.0,
        by_model=[
            BreakdownItem(
                label=model,
                count=len(items),
                rate=round(sum(i.estimated_cost_usd for i in items), 4),
                sample_size=len(items),
            )
            for model, items in sorted(by_model.items(), key=lambda kv: -len(kv[1]))
        ],
        by_operation=[
            BreakdownItem(
                label=operation,
                count=len(items),
                rate=round(sum(i.estimated_cost_usd for i in items), 4),
                sample_size=len(items),
            )
            for operation, items in sorted(by_operation.items(), key=lambda kv: -len(kv[1]))
        ],
        monthly_budget_usd=settings.ai_monthly_budget_usd,
        month_to_date_usd=round(float(month_to_date), 4),
        budget_exhausted=(
            settings.ai_monthly_budget_usd > 0
            and float(month_to_date) >= settings.ai_monthly_budget_usd
        ),
    )

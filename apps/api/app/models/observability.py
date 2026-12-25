"""Observability: agent runs, AI usage/cost, audit log."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDMixin
from app.db.types import GUID, JSONBType, UTCDateTime
from app.models.enums import AgentRunStatus


class AgentRun(UUIDMixin, TimestampMixin, Base):
    """One execution of an agent node or background task, with full I/O capture."""

    __tablename__ = "agent_runs"
    __table_args__ = (Index("ix_agent_runs_user_created", "user_id", "created_at"),)

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: Groups all node runs belonging to one graph invocation.
    trace_id: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    parent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("agent_runs.id", ondelete="SET NULL")
    )

    agent: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    node: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default=AgentRunStatus.RUNNING.value, nullable=False, index=True
    )

    #: Truncated to keep rows bounded; see `services.observability.truncate_payload`.
    input_payload: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)
    output_payload: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)

    model: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    provider: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    retries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class AIUsage(UUIDMixin, TimestampMixin, Base):
    """One LLM/embedding API call. Powers the cost dashboard and budget guard."""

    __tablename__ = "ai_usage"
    __table_args__ = (Index("ix_ai_usage_created", "created_at"),)

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("agent_runs.id", ondelete="SET NULL")
    )
    provider: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    #: completion | embedding
    call_type: Mapped[str] = mapped_column(String(30), default="completion", nullable=False)
    operation: Mapped[str] = mapped_column(String(80), default="", nullable=False, index=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cache_hit: Mapped[bool] = mapped_column(default=False, nullable=False)
    success: Mapped[bool] = mapped_column(default=True, nullable=False)
    error: Mapped[str] = mapped_column(Text, default="", nullable=False)


class AuditLog(UUIDMixin, TimestampMixin, Base):
    """Records human-in-the-loop confirmations and sensitive state changes."""

    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_user_created", "user_id", "created_at"),)

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    action: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    #: True when the action required and received explicit user confirmation.
    human_confirmed: Mapped[bool] = mapped_column(default=False, nullable=False)
    detail: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)
    ip_address: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    request_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)

"""Analytics and observability schemas.

Every derived statistic carries its ``sample_size``. Insights below
``MIN_SAMPLE_SIZE`` are marked ``is_significant=False`` and the UI renders them
as "not enough data yet" rather than as findings.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class Metric(BaseModel):
    key: str
    label: str
    value: float
    #: count | percent | days | currency
    unit: str = "count"
    sample_size: int = 0
    is_significant: bool = True
    hint: str = ""


class TimeSeriesPoint(BaseModel):
    date: str
    value: float
    label: str = ""


class TimeSeries(BaseModel):
    key: str
    label: str
    points: list[TimeSeriesPoint] = Field(default_factory=list)
    total: float = 0


class Breakdown(BaseModel):
    key: str
    label: str
    items: list[BreakdownItem] = Field(default_factory=list)
    sample_size: int = 0


class BreakdownItem(BaseModel):
    label: str
    count: int = 0
    #: Secondary rate (e.g. response rate for this segment), 0..100.
    rate: float | None = None
    sample_size: int = 0
    is_significant: bool = True


class Insight(BaseModel):
    """A data-derived observation. Never fabricated — always references counts."""

    title: str
    detail: str
    sample_size: int
    is_significant: bool
    #: positive | negative | neutral
    sentiment: str = "neutral"
    evidence: dict = Field(default_factory=dict)


class FunnelStage(BaseModel):
    stage: str
    count: int
    #: Conversion from the previous stage, 0..100.
    conversion_from_previous: float | None = None
    conversion_from_applied: float | None = None


class AnalyticsOverview(BaseModel):
    metrics: list[Metric] = Field(default_factory=list)
    funnel: list[FunnelStage] = Field(default_factory=list)
    applications_over_time: TimeSeries
    applications_by_role: Breakdown
    applications_by_company: Breakdown
    applications_by_location: Breakdown
    applications_by_source: Breakdown
    match_score_distribution: Breakdown
    match_score_vs_response: Breakdown
    skill_gaps: Breakdown
    insights: list[Insight] = Field(default_factory=list)
    min_sample_size: int = 8
    generated_at: datetime


class DashboardCard(BaseModel):
    key: str
    label: str
    value: float
    unit: str = "count"
    delta: float | None = None
    hint: str = ""


class DashboardSummary(BaseModel):
    cards: list[DashboardCard] = Field(default_factory=list)
    top_jobs_today: list[dict] = Field(default_factory=list)
    today_actions_summary: list[str] = Field(default_factory=list)
    recent_events: list[dict] = Field(default_factory=list)
    profile_completeness: int = 0
    last_ingestion_at: datetime | None = None
    generated_at: datetime


# ------------------------------------------------------------ observability
class AgentRunOut(BaseModel):
    id: uuid.UUID
    trace_id: str = ""
    agent: str
    node: str = ""
    status: str
    input_payload: dict = Field(default_factory=dict)
    output_payload: dict = Field(default_factory=dict)
    model: str = ""
    provider: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    duration_ms: int = 0
    retries: int = 0
    error: str = ""
    created_at: datetime
    finished_at: datetime | None = None

    model_config = {"from_attributes": True, "protected_namespaces": ()}


class AIUsageOut(BaseModel):
    id: uuid.UUID
    provider: str
    model: str
    call_type: str
    operation: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: int = 0
    cache_hit: bool = False
    success: bool = True
    error: str = ""
    created_at: datetime

    model_config = {"from_attributes": True, "protected_namespaces": ()}


class AIUsageSummary(BaseModel):
    total_calls: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost_usd: float = 0.0
    cache_hit_rate: float = 0.0
    avg_latency_ms: float = 0.0
    by_model: list[BreakdownItem] = Field(default_factory=list)
    by_operation: list[BreakdownItem] = Field(default_factory=list)
    monthly_budget_usd: float = 0.0
    month_to_date_usd: float = 0.0
    budget_exhausted: bool = False


class SystemStatus(BaseModel):
    database_ok: bool
    redis_ok: bool
    queue_mode: str
    llm_provider: str
    llm_configured: bool
    embedding_provider: str
    sources: list[dict] = Field(default_factory=list)
    version: str = "1.0.0"


Breakdown.model_rebuild()

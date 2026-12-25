"""Job discovery domain: sources, jobs, duplicates, analysis, matches, searches."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.config import settings
from app.db.base import Base, TimestampMixin, UUIDMixin
from app.db.types import GUID, Embedding, JSONBType, UTCDateTime
from app.models.enums import EmploymentType, RemoteType, Seniority

if TYPE_CHECKING:
    from app.models.application import Application


class JobSource(UUIDMixin, TimestampMixin, Base):
    """Registry row for a connector; lets the user enable/disable each source."""

    __tablename__ = "job_sources"

    slug: Mapped[str] = mapped_column(String(60), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    homepage: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    requires_api_key: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_configured: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    #: Rolling health signal updated by `health_check()`.
    last_health_ok: Mapped[bool | None] = mapped_column(Boolean)
    last_health_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    total_jobs_ingested: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    #: Consecutive failures; the circuit breaker opens past a threshold.
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Job(UUIDMixin, TimestampMixin, Base):
    """A normalized job posting.

    Jobs are global (not per-user): the same posting is shared across users and
    only `JobMatch` / `SavedJob` rows are user-scoped.
    """

    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_job_source_external"),
        Index("ix_jobs_company_title", "company_normalized", "title_normalized"),
        Index("ix_jobs_posting_date", "posting_date"),
        Index("ix_jobs_active_posting", "is_active", "posting_date"),
    )

    external_id: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    source_url: Mapped[str] = mapped_column(String(1000), default="", nullable=False)
    application_url: Mapped[str] = mapped_column(String(1000), default="", nullable=False)
    #: Scheme/host/path-normalised URL used as a cross-source dedup key.
    canonical_url: Mapped[str] = mapped_column(String(1000), default="", nullable=False, index=True)

    company: Mapped[str] = mapped_column(String(300), nullable=False)
    company_normalized: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    company_logo: Mapped[str] = mapped_column(String(1000), default="", nullable=False)
    company_url: Mapped[str] = mapped_column(String(1000), default="", nullable=False)

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    title_normalized: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    #: Stable hash of the normalized description, for near-duplicate shortcuts.
    description_hash: Mapped[str] = mapped_column(
        String(64), default="", nullable=False, index=True
    )

    location: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    location_normalized: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    country: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    remote_type: Mapped[str] = mapped_column(
        String(20), default=RemoteType.UNKNOWN.value, nullable=False
    )
    employment_type: Mapped[str] = mapped_column(
        String(30), default=EmploymentType.UNKNOWN.value, nullable=False
    )
    seniority: Mapped[str] = mapped_column(
        String(20), default=Seniority.UNKNOWN.value, nullable=False
    )

    experience_min: Mapped[float | None] = mapped_column(Float)
    experience_max: Mapped[float | None] = mapped_column(Float)
    salary_min: Mapped[int | None] = mapped_column(Integer)
    salary_max: Mapped[int | None] = mapped_column(Integer)
    salary_currency: Mapped[str] = mapped_column(String(8), default="", nullable=False)
    salary_period: Mapped[str] = mapped_column(String(16), default="YEAR", nullable=False)

    skills: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    education_requirements: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    graduation_years: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)

    posting_date: Mapped[datetime | None] = mapped_column(UTCDateTime())
    closing_date: Mapped[datetime | None] = mapped_column(UTCDateTime())
    scraped_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    job_type: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    department: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    industry: Mapped[str] = mapped_column(String(200), default="", nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    #: Set when this job is folded into a duplicate group as a non-canonical member.
    duplicate_of_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )

    raw_job_data: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)
    normalized_job_data: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)

    embedding: Mapped[list | None] = mapped_column(Embedding(settings.embedding_dimensions))

    analysis: Mapped[JobAnalysis | None] = relationship(
        back_populates="job", cascade="all, delete-orphan", uselist=False
    )
    matches: Mapped[list[JobMatch]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )
    applications: Mapped[list[Application]] = relationship(back_populates="job")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Job {self.company} — {self.title} [{self.source}]>"


class JobDuplicateGroup(UUIDMixin, TimestampMixin, Base):
    """Links a canonical job to the duplicates found on other sources."""

    __tablename__ = "job_duplicate_groups"

    canonical_job_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    duplicate_job_ids: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    #: Human-readable explanation, e.g. "canonical URL match; title similarity 0.97".
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    sources: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)


class JobAnalysis(UUIDMixin, TimestampMixin, Base):
    """Structured JD analysis. Cached per job so the LLM runs at most once."""

    __tablename__ = "job_analyses"

    job_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("jobs.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    role_type: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    seniority: Mapped[str] = mapped_column(
        String(20), default=Seniority.UNKNOWN.value, nullable=False
    )
    required_skills: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    preferred_skills: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    required_experience: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    education_requirements: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    responsibilities: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    nice_to_have: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    technical_keywords: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    soft_skills: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    location_requirements: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    salary_information: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    graduation_requirements: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    application_deadline: Mapped[date | None] = mapped_column(Date)

    #: "llm" or "heuristic" — surfaced in the UI so the user knows what produced this.
    analyzer: Mapped[str] = mapped_column(String(20), default="heuristic", nullable=False)
    model: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(20), default="v1", nullable=False)

    job: Mapped[Job] = relationship(back_populates="analysis")


class JobMatch(UUIDMixin, TimestampMixin, Base):
    """Per-user match score with a full breakdown and explanation."""

    __tablename__ = "job_matches"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_match_user_job"),
        Index("ix_matches_user_score", "user_id", "match_score"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )

    match_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    #: Score after ranking boosts (freshness, salary, outcome learning).
    rank_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    recommendation: Mapped[str] = mapped_column(String(20), default="MAYBE", nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    #: {"skills": 0.82, "experience": 1.0, ...} — every component, 0..1.
    component_scores: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)
    weights_used: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)

    strengths: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    missing_requirements: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    concerns: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    matched_skills: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, default="", nullable=False)

    scorer: Mapped[str] = mapped_column(String(20), default="hybrid", nullable=False)
    model: Mapped[str] = mapped_column(String(120), default="", nullable=False)

    job: Mapped[Job] = relationship(back_populates="matches")


class SavedJob(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "saved_jobs"
    __table_args__ = (UniqueConstraint("user_id", "job_id", name="uq_saved_user_job"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)

    job: Mapped[Job] = relationship()


class SavedSearch(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "saved_searches"

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    #: The original natural-language query, if the search came from one.
    query_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    #: Structured `JobSearchFilters` payload.
    filters: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)
    #: Run this search automatically during scheduled discovery.
    is_alert: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_result_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class IngestionRun(UUIDMixin, TimestampMixin, Base):
    """Audit record for one discovery/ingestion execution."""

    __tablename__ = "ingestion_runs"

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    source: Mapped[str] = mapped_column(String(60), default="", nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), default="RUNNING", nullable=False)
    queries: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    jobs_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    jobs_created: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    jobs_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duplicates_found: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    matches_scored: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

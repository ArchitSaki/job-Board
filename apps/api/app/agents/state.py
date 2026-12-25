"""Graph state definitions."""

from __future__ import annotations

import uuid
from typing import Any, TypedDict


class DiscoveryState(TypedDict, total=False):
    """State threaded through the job-discovery graph."""

    user_id: uuid.UUID | None
    trace_id: str
    source_slugs: list[str]
    queries: list[str]
    locations: list[str]
    max_per_source: int | None
    score_matches: bool
    use_llm: bool

    # Populated as the graph runs.
    job_ids: list[uuid.UUID]
    stats: dict[str, int]
    errors: list[str]
    ingestion_run_id: uuid.UUID | None
    #: Set when the graph pauses for human review.
    awaiting_review: bool


class ResumeState(TypedDict, total=False):
    """State threaded through the resume tailoring graph."""

    user_id: uuid.UUID
    job_id: uuid.UUID
    resume_id: uuid.UUID | None
    trace_id: str
    use_llm: bool
    include_projects: bool
    max_bullets_per_experience: int

    # Populated as the graph runs.
    analysis_id: uuid.UUID | None
    document: dict[str, Any]
    plain_text: str
    provenance: dict[str, Any]
    rejected_claims: list[dict[str, Any]]
    changes: list[str]
    ats_report: dict[str, Any]
    ats_score: float | None
    resume_version_id: uuid.UUID | None
    generator: str
    model: str
    #: Always True at the end — export requires explicit human approval.
    awaiting_approval: bool
    errors: list[str]

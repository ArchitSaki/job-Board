"""Job, search, analysis and match schemas."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field

from app.models.enums import EmploymentType, Recommendation, RemoteType, Seniority
from app.schemas.common import ORMModel


class NormalizedJob(BaseModel):
    """Connector output — the contract every ``JobSource`` must satisfy."""

    external_id: str
    source: str
    source_url: str = ""
    application_url: str = ""
    company: str
    company_logo: str = ""
    company_url: str = ""
    title: str
    description: str = ""
    location: str = ""
    country: str = ""
    remote_type: RemoteType = RemoteType.UNKNOWN
    employment_type: EmploymentType = EmploymentType.UNKNOWN
    seniority: Seniority = Seniority.UNKNOWN
    experience_min: float | None = None
    experience_max: float | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str = ""
    salary_period: str = "YEAR"
    skills: list[str] = Field(default_factory=list)
    education_requirements: list[str] = Field(default_factory=list)
    graduation_years: list[int] = Field(default_factory=list)
    posting_date: datetime | None = None
    closing_date: datetime | None = None
    job_type: str = ""
    department: str = ""
    industry: str = ""
    raw_job_data: dict = Field(default_factory=dict)


class JobAnalysisOut(ORMModel):
    id: uuid.UUID
    role_type: list[str] = Field(default_factory=list)
    seniority: Seniority = Seniority.UNKNOWN
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    required_experience: list[str] = Field(default_factory=list)
    education_requirements: list[str] = Field(default_factory=list)
    responsibilities: list[str] = Field(default_factory=list)
    nice_to_have: list[str] = Field(default_factory=list)
    technical_keywords: list[str] = Field(default_factory=list)
    soft_skills: list[str] = Field(default_factory=list)
    location_requirements: list[str] = Field(default_factory=list)
    salary_information: list[str] = Field(default_factory=list)
    graduation_requirements: list[str] = Field(default_factory=list)
    application_deadline: date | None = None
    analyzer: str = "heuristic"
    model: str = ""
    updated_at: datetime


class JobMatchOut(ORMModel):
    id: uuid.UUID
    match_score: float
    rank_score: float
    recommendation: Recommendation
    confidence: float
    component_scores: dict[str, float] = Field(default_factory=dict)
    weights_used: dict[str, float] = Field(default_factory=dict)
    strengths: list[str] = Field(default_factory=list)
    missing_requirements: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)
    matched_skills: list[str] = Field(default_factory=list)
    explanation: str = ""
    scorer: str = "hybrid"
    updated_at: datetime


class DuplicateInfo(BaseModel):
    source_count: int = 1
    sources: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    reason: str = ""


class JobSummary(ORMModel):
    """Compact job representation for list views."""

    id: uuid.UUID
    external_id: str
    source: str
    source_url: str = ""
    application_url: str = ""
    company: str
    company_logo: str = ""
    title: str
    location: str = ""
    country: str = ""
    remote_type: RemoteType = RemoteType.UNKNOWN
    employment_type: EmploymentType = EmploymentType.UNKNOWN
    seniority: Seniority = Seniority.UNKNOWN
    experience_min: float | None = None
    experience_max: float | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str = ""
    salary_period: str = "YEAR"
    skills: list[str] = Field(default_factory=list)
    posting_date: datetime | None = None
    closing_date: datetime | None = None
    is_active: bool = True
    created_at: datetime

    # Enriched per-user fields (populated by the service layer).
    match: JobMatchOut | None = None
    duplicates: DuplicateInfo | None = None
    is_saved: bool = False
    application_id: uuid.UUID | None = None
    application_status: str | None = None


class JobDetail(JobSummary):
    description: str = ""
    company_url: str = ""
    department: str = ""
    industry: str = ""
    job_type: str = ""
    education_requirements: list[str] = Field(default_factory=list)
    graduation_years: list[int] = Field(default_factory=list)
    normalized_job_data: dict = Field(default_factory=dict)
    analysis: JobAnalysisOut | None = None


class JobSearchFilters(BaseModel):
    """Structured filters. Natural-language queries are compiled into this."""

    query: str = ""
    roles: list[str] = Field(default_factory=list)
    companies: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    remote_types: list[RemoteType] = Field(default_factory=list)
    employment_types: list[EmploymentType] = Field(default_factory=list)
    seniorities: list[Seniority] = Field(default_factory=list)
    min_salary: int | None = Field(default=None, ge=0)
    max_experience_years: float | None = Field(default=None, ge=0, le=60)
    graduation_year: int | None = Field(default=None, ge=1950, le=2100)
    posted_within_days: int | None = Field(default=None, ge=0, le=3650)
    min_match_score: float | None = Field(default=None, ge=0, le=100)
    only_saved: bool = False
    include_inactive: bool = False
    #: rank | match | date | salary
    sort_by: str = "rank"
    sort_dir: str = "desc"
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class NaturalLanguageSearch(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class ParsedQuery(BaseModel):
    """Result of compiling a natural-language query into filters."""

    filters: JobSearchFilters
    #: "llm" or "rules" — shown to the user for transparency.
    parser: str = "rules"
    interpretation: str = ""
    unparsed_terms: list[str] = Field(default_factory=list)


class SavedSearchCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    query_text: str = ""
    filters: JobSearchFilters = Field(default_factory=JobSearchFilters)
    is_alert: bool = False


class SavedSearchOut(ORMModel):
    id: uuid.UUID
    name: str
    query_text: str
    filters: dict
    is_alert: bool
    last_run_at: datetime | None = None
    last_result_count: int = 0
    created_at: datetime


class JobSourceOut(ORMModel):
    id: uuid.UUID
    slug: str
    name: str
    description: str = ""
    homepage: str = ""
    is_enabled: bool = True
    requires_api_key: bool = False
    is_configured: bool = True
    last_health_ok: bool | None = None
    last_health_checked_at: datetime | None = None
    last_run_at: datetime | None = None
    last_error: str = ""
    total_jobs_ingested: int = 0


class JobSourceUpdate(BaseModel):
    is_enabled: bool


class DiscoveryRequest(BaseModel):
    """Kicks off the discovery → match pipeline."""

    sources: list[str] = Field(default_factory=list)
    queries: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    max_per_source: int | None = Field(default=None, ge=1, le=1000)
    #: Run JD analysis + matching after ingestion.
    score_matches: bool = True


class IngestionRunOut(ORMModel):
    id: uuid.UUID
    source: str
    status: str
    queries: list[str] = Field(default_factory=list)
    jobs_fetched: int = 0
    jobs_created: int = 0
    jobs_updated: int = 0
    duplicates_found: int = 0
    matches_scored: int = 0
    duration_ms: int = 0
    error: str = ""
    created_at: datetime
    finished_at: datetime | None = None

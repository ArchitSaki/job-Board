"""Job search: natural-language query compilation and filtered retrieval."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.llm.client import get_llm_client
from app.models.application import Application
from app.models.enums import EmploymentType, RemoteType
from app.models.job import Job, JobMatch, SavedJob
from app.schemas.job import JobSearchFilters, ParsedQuery
from app.services.taxonomy import (
    ROLE_TAXONOMY,
    extract_locations,
    extract_roles,
    extract_skills,
)
from app.services.text import normalize_text

log = get_logger(__name__)

# --------------------------------------------------------------- NL parsing
_LPA_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:\+)?\s*lpa|(\d+(?:\.\d+)?)\s*lakhs?", re.IGNORECASE)
_SALARY_RE = re.compile(
    r"(?:at\s*least|minimum|min|above|over|more than|paying)"
    r"\D{0,12}(\d+(?:\.\d+)?)\s*(lpa|lakhs?|k|lac)?",
    re.IGNORECASE,
)
_YEARS_RE = re.compile(
    r"(?:under|less than|max(?:imum)?|up to)\s*(\d{1,2})\s*(?:years?|yrs?)", re.IGNORECASE
)
_GRAD_RE = re.compile(
    r"\b(20[23]\d)\s*(?:batch|graduat\w*|pass\s*out)|(?:batch|graduat\w*)\D{0,10}(20[23]\d)",
    re.IGNORECASE,
)
_DAYS_RE = re.compile(r"(?:last|past|within)\s*(\d{1,3})\s*(day|week|month)", re.IGNORECASE)

#: Abbreviations people type in searches. Expanded only for queries, never when
#: tagging job postings, where a bare "ai"/"ml" token would be too noisy.
_QUERY_ROLE_ABBREVIATIONS: dict[str, tuple[str, ...]] = {
    "ai ml": ("AI Engineer", "ML Engineer"),
    "ai/ml": ("AI Engineer", "ML Engineer"),
    "ml ai": ("ML Engineer", "AI Engineer"),
    "ai": ("AI Engineer",),
    "ml": ("ML Engineer",),
    "genai": ("GenAI Engineer",),
    "gen ai": ("GenAI Engineer",),
    "llm": ("LLM Engineer",),
    "sde": ("Software Engineer",),
    "swe": ("Software Engineer",),
    "sre": ("DevOps Engineer",),
    "ds": ("Data Scientist",),
    "de": ("Data Engineer",),
    "qa": ("QA Engineer",),
}

_FRESHER_TERMS = ("fresher", "entry level", "entry-level", "graduate", "no experience", "0 years")
_INTERNSHIP_TERMS = ("internship", "intern ", "summer intern")
_REMOTE_TERMS = ("remote", "work from home", "wfh")
_HYBRID_TERMS = ("hybrid",)
_ONSITE_TERMS = ("onsite", "on-site", "in office", "work from office")


def parse_query_rules(query: str) -> ParsedQuery:
    """Compile a natural-language query into structured filters, deterministically.

    Handles the phrasings this product actually receives, e.g.
    "AI/ML fresher jobs in Pune and Bangalore paying at least 8 LPA".
    """
    filters = JobSearchFilters(query=query)
    normalized = normalize_text(query)
    consumed: list[str] = []

    roles = list(extract_roles(query))
    padded = f" {normalized} "
    for abbreviation, expanded in _QUERY_ROLE_ABBREVIATIONS.items():
        if f" {abbreviation} " in padded or f" {abbreviation}/" in f" {query.lower()} ":
            roles.extend(r for r in expanded if r not in roles)
            consumed.append(abbreviation)
    if roles:
        filters.roles = roles
        consumed.extend(roles)

    locations = extract_locations(query)
    if locations:
        filters.locations = locations
        consumed.extend(locations)

    skills = extract_skills(query)
    if skills:
        filters.skills = skills
        consumed.extend(skills)

    # Salary — Indian postings are quoted in LPA.
    salary_match = _SALARY_RE.search(query) or _LPA_RE.search(query)
    if salary_match:
        raw = next((g for g in salary_match.groups() if g and g[0].isdigit()), None)
        unit = ""
        if salary_match.re is _SALARY_RE and salary_match.group(2):
            unit = salary_match.group(2).lower()
        if raw:
            amount = float(raw)
            if unit in ("lpa", "lakh", "lakhs", "lac", "") and amount <= 200:
                filters.min_salary = int(amount * 100_000)
            elif unit == "k":
                filters.min_salary = int(amount * 1_000)
            consumed.append(salary_match.group(0))

    years_match = _YEARS_RE.search(query)
    if years_match:
        filters.max_experience_years = float(years_match.group(1))
        consumed.append(years_match.group(0))
    elif any(term in normalized for term in _FRESHER_TERMS):
        filters.max_experience_years = 1.0
        consumed.append("fresher")

    grad_match = _GRAD_RE.search(query)
    if grad_match:
        year = next((g for g in grad_match.groups() if g), None)
        if year:
            filters.graduation_year = int(year)
            consumed.append(grad_match.group(0))

    if any(term in normalized for term in _INTERNSHIP_TERMS):
        filters.employment_types = [EmploymentType.INTERNSHIP]
        consumed.append("internship")
    elif "full time" in normalized or "full-time" in normalized:
        filters.employment_types = [EmploymentType.FULL_TIME]

    if any(term in normalized for term in _REMOTE_TERMS):
        filters.remote_types = [RemoteType.REMOTE]
        consumed.append("remote")
    elif any(term in normalized for term in _HYBRID_TERMS):
        filters.remote_types = [RemoteType.HYBRID]
    elif any(term in normalized for term in _ONSITE_TERMS):
        filters.remote_types = [RemoteType.ONSITE]

    days_match = _DAYS_RE.search(query)
    if days_match:
        amount = int(days_match.group(1))
        multiplier = {"day": 1, "week": 7, "month": 30}[days_match.group(2).lower()]
        filters.posted_within_days = amount * multiplier
        consumed.append(days_match.group(0))

    consumed_tokens = {t for phrase in consumed for t in normalize_text(phrase).split()}
    unparsed = [
        token
        for token in normalized.split()
        if token not in consumed_tokens and len(token) > 2 and not token.isdigit()
    ]

    return ParsedQuery(
        filters=filters,
        parser="rules",
        interpretation=describe_filters(filters),
        unparsed_terms=unparsed[:12],
    )


NL_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "roles": {"type": "array", "items": {"type": "string"}},
        "locations": {"type": "array", "items": {"type": "string"}},
        "skills": {"type": "array", "items": {"type": "string"}},
        "companies": {"type": "array", "items": {"type": "string"}},
        "min_salary_lpa": {"type": ["number", "null"]},
        "max_experience_years": {"type": ["number", "null"]},
        "graduation_year": {"type": ["integer", "null"]},
        "remote": {"type": ["string", "null"], "enum": ["REMOTE", "HYBRID", "ONSITE", None]},
        "employment_type": {
            "type": ["string", "null"],
            "enum": ["FULL_TIME", "PART_TIME", "INTERNSHIP", "CONTRACT", None],
        },
        "posted_within_days": {"type": ["integer", "null"]},
    },
    "required": ["roles", "locations", "skills"],
    "additionalProperties": False,
}

NL_SYSTEM_PROMPT = """Convert a job-search request into structured filters.

Only extract what the user actually asked for; leave everything else null or an
empty array. Salaries in Indian job searches are usually quoted in LPA (lakhs
per annum) — return the number of lakhs in min_salary_lpa.
"""


def parse_query_llm(query: str, user_id: uuid.UUID | None = None) -> ParsedQuery | None:
    """LLM query compilation. Returns None when no model is available."""
    client = get_llm_client()
    if not client.available:
        return None

    result = client.structured(
        operation="query_parse",
        system=NL_SYSTEM_PROMPT,
        user=query,
        json_schema=NL_SCHEMA,
        tier="fast",
        user_id=user_id,
    )
    if not result.ok or not result.data:
        return None

    data = result.data
    filters = JobSearchFilters(query=query)
    filters.roles = [str(r) for r in (data.get("roles") or [])][:8]
    filters.locations = [str(loc) for loc in (data.get("locations") or [])][:8]
    filters.skills = [str(s) for s in (data.get("skills") or [])][:15]
    filters.companies = [str(c) for c in (data.get("companies") or [])][:10]

    if data.get("min_salary_lpa"):
        filters.min_salary = int(float(data["min_salary_lpa"]) * 100_000)
    if data.get("max_experience_years") is not None:
        filters.max_experience_years = float(data["max_experience_years"])
    if data.get("graduation_year"):
        filters.graduation_year = int(data["graduation_year"])
    if data.get("remote"):
        filters.remote_types = [RemoteType(data["remote"])]
    if data.get("employment_type"):
        filters.employment_types = [EmploymentType(data["employment_type"])]
    if data.get("posted_within_days"):
        filters.posted_within_days = int(data["posted_within_days"])

    return ParsedQuery(filters=filters, parser="llm", interpretation=describe_filters(filters))


def parse_query(query: str, user_id: uuid.UUID | None = None) -> ParsedQuery:
    """Compile a natural-language query, merging LLM output over the rule parser.

    The rule parser always runs, so search works with no LLM configured; the LLM
    only adds terms the rules missed.
    """
    rules = parse_query_rules(query)
    llm = parse_query_llm(query, user_id)
    if llm is None:
        return rules

    merged = rules.filters
    for field_name in ("roles", "locations", "skills", "companies"):
        combined = list(
            dict.fromkeys([*getattr(merged, field_name), *getattr(llm.filters, field_name)])
        )
        setattr(merged, field_name, combined)

    merged.min_salary = merged.min_salary or llm.filters.min_salary
    merged.graduation_year = merged.graduation_year or llm.filters.graduation_year
    merged.posted_within_days = merged.posted_within_days or llm.filters.posted_within_days
    if merged.max_experience_years is None:
        merged.max_experience_years = llm.filters.max_experience_years
    merged.remote_types = merged.remote_types or llm.filters.remote_types
    merged.employment_types = merged.employment_types or llm.filters.employment_types

    return ParsedQuery(
        filters=merged,
        parser="llm+rules",
        interpretation=describe_filters(merged),
        unparsed_terms=rules.unparsed_terms,
    )


def describe_filters(filters: JobSearchFilters) -> str:
    """Human-readable summary of what the search will actually do."""
    parts: list[str] = []
    if filters.roles:
        parts.append(f"roles: {', '.join(filters.roles)}")
    if filters.skills:
        parts.append(f"skills: {', '.join(filters.skills)}")
    if filters.locations:
        parts.append(f"locations: {', '.join(filters.locations)}")
    if filters.remote_types:
        parts.append(f"work mode: {', '.join(r.value.title() for r in filters.remote_types)}")
    if filters.employment_types:
        parts.append(
            "type: "
            + ", ".join(t.value.replace("_", " ").title() for t in filters.employment_types)
        )
    if filters.min_salary:
        parts.append(f"minimum pay: {filters.min_salary / 100_000:g} LPA")
    if filters.max_experience_years is not None:
        parts.append(f"experience up to {filters.max_experience_years:g} years")
    if filters.graduation_year:
        parts.append(f"{filters.graduation_year} batch")
    if filters.posted_within_days:
        parts.append(f"posted in the last {filters.posted_within_days} days")
    if filters.companies:
        parts.append(f"companies: {', '.join(filters.companies)}")
    return "Searching " + ("; ".join(parts) if parts else "all active jobs") + "."


# ------------------------------------------------------------------- querying
def _expand_role_terms(roles: list[str]) -> list[str]:
    """Expand a canonical role into the phrasings employers actually post.

    Without this, a "ML Engineer" filter would miss a posting titled
    "Machine Learning Engineer".
    """
    terms: list[str] = []
    for role in roles:
        terms.append(role)
        terms.extend(ROLE_TAXONOMY.get(role, ()))
    return list(dict.fromkeys(terms))


def _text_condition(filters: JobSearchFilters):
    """Free-text conditions from role/skill/company terms."""
    terms: list[str] = [*_expand_role_terms(filters.roles), *filters.skills]
    conditions = []
    for term in terms:
        pattern = f"%{term.lower()}%"
        conditions.append(
            or_(
                func.lower(Job.title).like(pattern),
                func.lower(Job.description).like(pattern),
            )
        )
    if filters.companies:
        conditions.append(
            or_(*[func.lower(Job.company).like(f"%{c.lower()}%") for c in filters.companies])
        )
    return conditions


def build_job_query(filters: JobSearchFilters, user_id: uuid.UUID) -> Select:
    """Compose the SQLAlchemy query for a filtered job search."""
    statement = select(Job).outerjoin(
        JobMatch, and_(JobMatch.job_id == Job.id, JobMatch.user_id == user_id)
    )

    conditions = []
    if not filters.include_inactive:
        conditions.append(Job.is_active.is_(True))

    text_conditions = _text_condition(filters)
    if text_conditions:
        # OR across terms: a job matching any target role/skill is a candidate.
        conditions.append(or_(*text_conditions))

    if filters.locations:
        location_conditions = []
        for location in filters.locations:
            pattern = f"%{location.lower()}%"
            location_conditions.append(func.lower(Job.location).like(pattern))
            location_conditions.append(func.lower(Job.location_normalized).like(pattern))
            if location.lower() == "remote":
                location_conditions.append(Job.remote_type == RemoteType.REMOTE.value)
        conditions.append(or_(*location_conditions))

    if filters.sources:
        conditions.append(Job.source.in_(filters.sources))
    if filters.remote_types:
        conditions.append(Job.remote_type.in_([r.value for r in filters.remote_types]))
    if filters.employment_types:
        conditions.append(Job.employment_type.in_([e.value for e in filters.employment_types]))
    if filters.seniorities:
        conditions.append(Job.seniority.in_([s.value for s in filters.seniorities]))

    if filters.min_salary:
        # Keep postings that meet the floor, plus those that disclose nothing —
        # hiding undisclosed-salary jobs would remove most of the market.
        conditions.append(
            or_(
                Job.salary_max >= filters.min_salary,
                Job.salary_min >= filters.min_salary,
                and_(Job.salary_min.is_(None), Job.salary_max.is_(None)),
            )
        )

    if filters.max_experience_years is not None:
        conditions.append(
            or_(Job.experience_min.is_(None), Job.experience_min <= filters.max_experience_years)
        )

    if filters.graduation_year:
        # SQLite has no JSON containment operator, so year filtering happens in
        # Python after retrieval (see `apply_python_filters`).
        pass

    if filters.posted_within_days is not None:
        cutoff = datetime.now(UTC) - timedelta(days=filters.posted_within_days)
        conditions.append(or_(Job.posting_date >= cutoff, Job.created_at >= cutoff))

    if filters.min_match_score is not None:
        conditions.append(JobMatch.match_score >= filters.min_match_score)

    if filters.only_saved:
        saved_subquery = select(SavedJob.job_id).where(SavedJob.user_id == user_id)
        conditions.append(Job.id.in_(saved_subquery))

    if conditions:
        statement = statement.where(and_(*conditions))

    descending = filters.sort_dir.lower() != "asc"
    sort_columns = {
        "rank": JobMatch.rank_score,
        "match": JobMatch.match_score,
        "date": func.coalesce(Job.posting_date, Job.created_at),
        "salary": func.coalesce(Job.salary_max, Job.salary_min),
    }
    column = sort_columns.get(filters.sort_by, JobMatch.rank_score)
    order = column.desc().nullslast() if descending else column.asc().nullsfirst()

    return statement.order_by(order, Job.created_at.desc())


def apply_python_filters(jobs: list[Job], filters: JobSearchFilters) -> list[Job]:
    """Filters that are impractical in SQL across both PostgreSQL and SQLite."""
    if filters.graduation_year is None:
        return jobs
    year = filters.graduation_year
    return [
        job
        for job in jobs
        if not job.graduation_years or year in [int(y) for y in job.graduation_years]
    ]


def search_jobs(
    session: Session, filters: JobSearchFilters, user_id: uuid.UUID
) -> tuple[list[Job], int]:
    """Execute a search. Returns ``(page_of_jobs, total_count)``."""
    statement = build_job_query(filters, user_id)

    count_statement = select(func.count()).select_from(statement.subquery())
    total = session.execute(count_statement).scalar_one()

    needs_python_filter = filters.graduation_year is not None
    offset = (filters.page - 1) * filters.page_size

    if needs_python_filter:
        # Over-fetch, filter, then page — correct on both backends.
        candidates = list(session.execute(statement.limit(1000)).scalars().unique())
        filtered = apply_python_filters(candidates, filters)
        total = len(filtered)
        return filtered[offset : offset + filters.page_size], total

    page = list(
        session.execute(statement.offset(offset).limit(filters.page_size)).scalars().unique()
    )
    return page, total


def load_user_job_context(
    session: Session, job_ids: list[uuid.UUID], user_id: uuid.UUID
) -> tuple[dict[uuid.UUID, JobMatch], set[uuid.UUID], dict[uuid.UUID, Application]]:
    """Batch-load per-user match / saved / application state for a page of jobs."""
    if not job_ids:
        return {}, set(), {}

    matches = {
        match.job_id: match
        for match in session.execute(
            select(JobMatch).where(JobMatch.user_id == user_id, JobMatch.job_id.in_(job_ids))
        ).scalars()
    }
    saved = set(
        session.execute(
            select(SavedJob.job_id).where(SavedJob.user_id == user_id, SavedJob.job_id.in_(job_ids))
        ).scalars()
    )
    applications = {
        application.job_id: application
        for application in session.execute(
            select(Application).where(
                Application.user_id == user_id, Application.job_id.in_(job_ids)
            )
        ).scalars()
    }
    return matches, saved, applications

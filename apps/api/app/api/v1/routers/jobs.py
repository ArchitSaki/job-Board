"""Job discovery, search and detail endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, DbSession
from app.core.errors import NotFoundError
from app.models.job import (
    IngestionRun,
    Job,
    JobDuplicateGroup,
    JobSource,
    SavedJob,
    SavedSearch,
)
from app.models.profile import CandidateProfile
from app.schemas.common import MessageResponse, Page, TaskAccepted
from app.schemas.job import (
    DiscoveryRequest,
    DuplicateInfo,
    IngestionRunOut,
    JobAnalysisOut,
    JobDetail,
    JobMatchOut,
    JobSearchFilters,
    JobSourceOut,
    JobSourceUpdate,
    JobSummary,
    NaturalLanguageSearch,
    ParsedQuery,
    SavedSearchCreate,
    SavedSearchOut,
)
from app.services.dedup import duplicate_info_map
from app.services.ingestion import check_source_health, sync_source_registry
from app.services.jd_analysis import analyze_job
from app.services.matching import build_candidate_snapshot, upsert_match
from app.services.observability import record_audit
from app.services.search import load_user_job_context, parse_query, search_jobs
from app.workers.queue import enqueue

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _get_job(session: Session, job_id: uuid.UUID) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise NotFoundError("Job not found.")
    return job


def _enrich(
    session: Session, jobs: list[Job], user_id: uuid.UUID, *, detail: bool = False
) -> list[JobSummary]:
    """Attach per-user match/saved/application state and duplicate info."""
    job_ids = [job.id for job in jobs]
    matches, saved, applications = load_user_job_context(session, job_ids, user_id)
    duplicates = duplicate_info_map(session, job_ids)

    results: list[JobSummary] = []
    for job in jobs:
        model = JobDetail if detail else JobSummary
        item = model.model_validate(job)

        match = matches.get(job.id)
        if match is not None:
            item.match = JobMatchOut.model_validate(match)

        group = duplicates.get(job.id)
        if group is not None:
            item.duplicates = DuplicateInfo(
                source_count=len(group.sources) or 1,
                sources=list(group.sources),
                confidence=group.confidence,
                reason=group.reason,
            )

        item.is_saved = job.id in saved
        application = applications.get(job.id)
        if application is not None:
            item.application_id = application.id
            item.application_status = application.status

        if detail and isinstance(item, JobDetail) and job.analysis is not None:
            item.analysis = JobAnalysisOut.model_validate(job.analysis)

        results.append(item)
    return results


# ------------------------------------------------------------------- search
@router.get("", response_model=Page[JobSummary])
def list_jobs(
    session: DbSession,
    user: CurrentUser,
    q: str = Query(default="", description="Free-text term matched against title and description"),
    location: str = "",
    source: str = "",
    remote: str = "",
    employment_type: str = "",
    min_match_score: float | None = None,
    min_salary: int | None = None,
    max_experience_years: float | None = None,
    graduation_year: int | None = None,
    posted_within_days: int | None = None,
    only_saved: bool = False,
    sort_by: str = "rank",
    sort_dir: str = "desc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> Page[JobSummary]:
    """Filtered job list. All filters are optional and combine with AND."""
    filters = JobSearchFilters(
        query=q,
        skills=[q] if q else [],
        locations=[location] if location else [],
        sources=[source] if source else [],
        remote_types=[remote] if remote else [],
        employment_types=[employment_type] if employment_type else [],
        min_match_score=min_match_score,
        min_salary=min_salary,
        max_experience_years=max_experience_years,
        graduation_year=graduation_year,
        posted_within_days=posted_within_days,
        only_saved=only_saved,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )
    jobs, total = search_jobs(session, filters, user.id)
    return Page(items=_enrich(session, jobs, user.id), total=total, page=page, page_size=page_size)


@router.post("/search", response_model=Page[JobSummary])
def search(filters: JobSearchFilters, session: DbSession, user: CurrentUser) -> Page[JobSummary]:
    """Structured search using the full filter object."""
    jobs, total = search_jobs(session, filters, user.id)
    return Page(
        items=_enrich(session, jobs, user.id),
        total=total,
        page=filters.page,
        page_size=filters.page_size,
    )


@router.post("/search/natural", response_model=dict)
def natural_language_search(
    payload: NaturalLanguageSearch, session: DbSession, user: CurrentUser
) -> dict:
    """Compile a natural-language query into filters, then run it.

    The parsed filters and a plain-English interpretation are returned alongside
    the results so the user can see exactly how their query was understood.
    """
    parsed: ParsedQuery = parse_query(payload.query, user.id)
    parsed.filters.page = payload.page
    parsed.filters.page_size = payload.page_size

    jobs, total = search_jobs(session, parsed.filters, user.id)
    return {
        "parsed": parsed.model_dump(mode="json"),
        "results": Page(
            items=_enrich(session, jobs, user.id),
            total=total,
            page=payload.page,
            page_size=payload.page_size,
        ).model_dump(mode="json"),
    }


@router.post("/search/parse", response_model=ParsedQuery)
def parse_natural_query(payload: NaturalLanguageSearch, user: CurrentUser) -> ParsedQuery:
    """Preview how a natural-language query will be interpreted."""
    return parse_query(payload.query, user.id)


# --------------------------------------------------------------- discovery
@router.post("/discover", response_model=TaskAccepted, status_code=status.HTTP_202_ACCEPTED)
def discover(
    payload: DiscoveryRequest, session: DbSession, user: CurrentUser, request: Request
) -> TaskAccepted:
    """Kick off a discovery run in the background."""
    sync_source_registry(session)
    record_audit(
        session,
        user_id=user.id,
        action="jobs.discover",
        entity_type="ingestion",
        detail=payload.model_dump(mode="json"),
        request_id=getattr(request.state, "request_id", ""),
    )
    session.commit()

    task_id, inline = enqueue(
        "discover_jobs",
        user_id=str(user.id),
        source_slugs=payload.sources or None,
        queries=payload.queries or None,
        locations=payload.locations or None,
        max_per_source=payload.max_per_source,
        score_matches=payload.score_matches,
    )
    return TaskAccepted(
        task_id=task_id,
        executed_inline=inline,
        message="Discovery started. New jobs will appear as sources respond.",
    )


@router.get("/ingestion-runs", response_model=list[IngestionRunOut])
def list_ingestion_runs(
    session: DbSession, user: CurrentUser, limit: int = Query(default=20, ge=1, le=100)
) -> list[IngestionRunOut]:
    runs = session.execute(
        select(IngestionRun)
        .where(IngestionRun.user_id == user.id)
        .order_by(IngestionRun.created_at.desc())
        .limit(limit)
    ).scalars()
    return [IngestionRunOut.model_validate(run) for run in runs]


# ----------------------------------------------------------------- sources
@router.get("/sources", response_model=list[JobSourceOut])
def list_sources(session: DbSession, user: CurrentUser) -> list[JobSourceOut]:
    sync_source_registry(session)
    session.commit()
    sources = session.execute(select(JobSource).order_by(JobSource.name)).scalars()
    return [JobSourceOut.model_validate(s) for s in sources]


@router.patch("/sources/{slug}", response_model=JobSourceOut)
def update_source(
    slug: str, payload: JobSourceUpdate, session: DbSession, user: CurrentUser
) -> JobSourceOut:
    """Enable or disable a source."""
    source = session.execute(select(JobSource).where(JobSource.slug == slug)).scalar_one_or_none()
    if source is None:
        raise NotFoundError("Job source not found.")
    source.is_enabled = payload.is_enabled
    session.commit()
    return JobSourceOut.model_validate(source)


@router.post("/sources/health", response_model=list[dict])
def source_health(session: DbSession, user: CurrentUser) -> list[dict]:
    """Ping every connector and report reachability."""
    return check_source_health(session)


# ------------------------------------------------------------ saved searches
@router.get("/saved-searches", response_model=list[SavedSearchOut])
def list_saved_searches(session: DbSession, user: CurrentUser) -> list[SavedSearchOut]:
    searches = session.execute(
        select(SavedSearch)
        .where(SavedSearch.user_id == user.id)
        .order_by(SavedSearch.created_at.desc())
    ).scalars()
    return [SavedSearchOut.model_validate(s) for s in searches]


@router.post("/saved-searches", response_model=SavedSearchOut, status_code=status.HTTP_201_CREATED)
def create_saved_search(
    payload: SavedSearchCreate, session: DbSession, user: CurrentUser
) -> SavedSearchOut:
    saved = SavedSearch(
        user_id=user.id,
        name=payload.name,
        query_text=payload.query_text,
        filters=payload.filters.model_dump(mode="json"),
        is_alert=payload.is_alert,
    )
    session.add(saved)
    session.commit()
    return SavedSearchOut.model_validate(saved)


@router.delete("/saved-searches/{search_id}", response_model=MessageResponse)
def delete_saved_search(
    search_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> MessageResponse:
    saved = session.get(SavedSearch, search_id)
    if saved is None or saved.user_id != user.id:
        raise NotFoundError("Saved search not found.")
    session.delete(saved)
    session.commit()
    return MessageResponse(message="Saved search removed.")


# -------------------------------------------------------------------- saved
@router.get("/saved", response_model=Page[JobSummary])
def list_saved_jobs(
    session: DbSession,
    user: CurrentUser,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> Page[JobSummary]:
    filters = JobSearchFilters(only_saved=True, page=page, page_size=page_size)
    jobs, total = search_jobs(session, filters, user.id)
    return Page(items=_enrich(session, jobs, user.id), total=total, page=page, page_size=page_size)


# ---------------------------------------------------------------- job detail
@router.get("/{job_id}", response_model=JobDetail)
def get_job(job_id: uuid.UUID, session: DbSession, user: CurrentUser) -> JobDetail:
    job = _get_job(session, job_id)
    enriched = _enrich(session, [job], user.id, detail=True)
    return enriched[0]  # type: ignore[return-value]


@router.post("/{job_id}/analyze", response_model=JobAnalysisOut)
def analyze(
    job_id: uuid.UUID,
    session: DbSession,
    user: CurrentUser,
    force: bool = Query(default=False, description="Re-run even if a cached analysis exists"),
) -> JobAnalysisOut:
    """Run (or return the cached) JD analysis."""
    job = _get_job(session, job_id)
    analysis = analyze_job(session, job, user_id=user.id, force=force)
    session.commit()
    return JobAnalysisOut.model_validate(analysis)


@router.post("/{job_id}/match", response_model=JobMatchOut)
def match(job_id: uuid.UUID, session: DbSession, user: CurrentUser) -> JobMatchOut:
    """Score this job against the candidate profile."""
    job = _get_job(session, job_id)
    profile = session.execute(
        select(CandidateProfile).where(CandidateProfile.user_id == user.id)
    ).scalar_one_or_none()
    if profile is None:
        raise NotFoundError("Create your candidate profile first.")

    analysis = analyze_job(session, job, user_id=user.id)
    snapshot = build_candidate_snapshot(profile)
    result = upsert_match(session, snapshot, job, analysis)
    session.commit()
    return JobMatchOut.model_validate(result)


@router.get("/{job_id}/duplicates", response_model=DuplicateInfo)
def get_duplicates(job_id: uuid.UUID, session: DbSession, user: CurrentUser) -> DuplicateInfo:
    group = session.execute(
        select(JobDuplicateGroup).where(JobDuplicateGroup.canonical_job_id == job_id)
    ).scalar_one_or_none()
    if group is None:
        job = _get_job(session, job_id)
        return DuplicateInfo(source_count=1, sources=[job.source])
    return DuplicateInfo(
        source_count=len(group.sources) or 1,
        sources=list(group.sources),
        confidence=group.confidence,
        reason=group.reason,
    )


@router.post("/{job_id}/save", response_model=MessageResponse)
def save_job(job_id: uuid.UUID, session: DbSession, user: CurrentUser) -> MessageResponse:
    job = _get_job(session, job_id)
    existing = session.execute(
        select(SavedJob).where(SavedJob.user_id == user.id, SavedJob.job_id == job.id)
    ).scalar_one_or_none()
    if existing is not None:
        return MessageResponse(message="Job already saved.")
    session.add(SavedJob(user_id=user.id, job_id=job.id))
    session.commit()
    return MessageResponse(message="Job saved.")


@router.delete("/{job_id}/save", response_model=MessageResponse)
def unsave_job(job_id: uuid.UUID, session: DbSession, user: CurrentUser) -> MessageResponse:
    saved = session.execute(
        select(SavedJob).where(SavedJob.user_id == user.id, SavedJob.job_id == job_id)
    ).scalar_one_or_none()
    if saved is not None:
        session.delete(saved)
        session.commit()
    return MessageResponse(message="Job removed from saved.")

"""Job ingestion pipeline.

discover → normalize → persist → deduplicate → embed → analyze → match

Every stage is fault-isolated: a failing source, a malformed posting or an
unavailable LLM degrades that item only, never the run.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.llm.embeddings import get_embedder
from app.models.job import IngestionRun, Job, JobSource
from app.models.profile import CandidateProfile
from app.models.user import User
from app.schemas.job import NormalizedJob
from app.services.dedup import deduplicate_job
from app.services.jd_analysis import analyze_job
from app.services.matching import CandidateSnapshot, build_candidate_snapshot, upsert_match
from app.services.normalization import build_job_fields, enrich_job
from app.services.text import truncate
from app.sources.base import JobSource as Connector
from app.sources.base import SourceError
from app.sources.registry import available_sources, enabled_sources, get_source

log = get_logger(__name__)

#: Queries used when the candidate has set no target roles.
DEFAULT_QUERIES = ("python developer", "machine learning engineer", "software engineer")


@dataclass
class IngestionStats:
    fetched: int = 0
    created: int = 0
    updated: int = 0
    duplicates: int = 0
    matched: int = 0
    errors: list[str] = field(default_factory=list)

    def merge(self, other: IngestionStats) -> None:
        self.fetched += other.fetched
        self.created += other.created
        self.updated += other.updated
        self.duplicates += other.duplicates
        self.matched += other.matched
        self.errors.extend(other.errors)


def sync_source_registry(session: Session) -> None:
    """Ensure every registered connector has a ``job_sources`` row."""
    existing = {row.slug: row for row in session.execute(select(JobSource)).scalars()}
    for connector in available_sources():
        row = existing.get(connector.slug)
        if row is None:
            session.add(
                JobSource(
                    slug=connector.slug,
                    name=connector.name,
                    description=connector.description,
                    homepage=connector.homepage,
                    requires_api_key=connector.requires_api_key,
                    is_configured=connector.is_configured,
                    is_enabled=connector.slug in settings.job_sources_enabled,
                )
            )
        else:
            row.name = connector.name
            row.description = connector.description
            row.homepage = connector.homepage
            row.requires_api_key = connector.requires_api_key
            row.is_configured = connector.is_configured
    session.flush()


def build_queries(profile: CandidateProfile | None) -> list[str]:
    """Derive discovery queries from the candidate's target roles."""
    if profile is None or profile.preference is None:
        return list(DEFAULT_QUERIES)
    roles = [str(r).strip() for r in (profile.preference.target_roles or []) if str(r).strip()]
    return roles[:5] or list(DEFAULT_QUERIES)


def build_locations(profile: CandidateProfile | None) -> list[str]:
    if profile is None or profile.preference is None:
        return [""]
    locations = [
        str(loc).strip() for loc in (profile.preference.locations or []) if str(loc).strip()
    ]
    # An empty string means "no location filter", which most APIs handle best.
    return locations[:2] or [""]


def upsert_job(session: Session, normalized: NormalizedJob) -> tuple[Job, bool]:
    """Insert or update one posting. Returns ``(job, created)``."""
    normalized = enrich_job(normalized)
    derived = build_job_fields(normalized)

    existing = session.execute(
        select(Job).where(
            Job.source == normalized.source, Job.external_id == normalized.external_id
        )
    ).scalar_one_or_none()

    payload = normalized.model_dump(mode="json")
    fields = {
        "source_url": normalized.source_url,
        "application_url": normalized.application_url,
        "company": normalized.company,
        "company_logo": normalized.company_logo,
        "company_url": normalized.company_url,
        "title": normalized.title,
        "description": normalized.description,
        "location": normalized.location,
        "country": normalized.country,
        "remote_type": normalized.remote_type.value,
        "employment_type": normalized.employment_type.value,
        "seniority": normalized.seniority.value,
        "experience_min": normalized.experience_min,
        "experience_max": normalized.experience_max,
        "salary_min": normalized.salary_min,
        "salary_max": normalized.salary_max,
        "salary_currency": normalized.salary_currency,
        "salary_period": normalized.salary_period,
        "skills": normalized.skills,
        "education_requirements": normalized.education_requirements,
        "graduation_years": normalized.graduation_years,
        "posting_date": normalized.posting_date,
        "closing_date": normalized.closing_date,
        "job_type": normalized.job_type,
        "department": normalized.department,
        "industry": normalized.industry,
        "scraped_at": datetime.now(UTC),
        "raw_job_data": normalized.raw_job_data,
        "normalized_job_data": payload,
        **derived,
    }

    if existing is None:
        job = Job(source=normalized.source, external_id=normalized.external_id, **fields)
        session.add(job)
        session.flush()
        return job, True

    for key, value in fields.items():
        setattr(existing, key, value)
    session.flush()
    return existing, False


def embed_job(job: Job) -> None:
    """Attach an embedding, ignoring failures (matching degrades gracefully)."""
    if job.embedding is not None:
        return
    try:
        text = f"{job.title}\n{job.company}\n{job.location}\n{truncate(job.description, 6000)}"
        job.embedding = get_embedder().embed_one(text)
    except Exception as exc:  # noqa: BLE001
        log.warning("job_embedding_failed", job_id=str(job.id), error=str(exc))


def ingest_from_source(
    session: Session,
    connector: Connector,
    queries: list[str],
    locations: list[str],
    *,
    max_jobs: int,
) -> tuple[IngestionStats, list[Job]]:
    """Fetch and persist postings from a single connector."""
    stats = IngestionStats()
    jobs: list[Job] = []
    seen_external_ids: set[str] = set()

    per_query = max(5, max_jobs // max(1, len(queries) * len(locations)))

    for query in queries:
        for location in locations:
            if stats.fetched >= max_jobs:
                break
            try:
                results = connector.search_jobs(query=query, location=location, limit=per_query)
            except SourceError as exc:
                stats.errors.append(str(exc))
                log.warning("source_search_failed", source=connector.slug, error=str(exc))
                continue
            except Exception as exc:  # noqa: BLE001
                stats.errors.append(f"{connector.slug}: {exc}")
                log.exception("source_search_error", source=connector.slug)
                continue

            for normalized in results:
                if normalized.external_id in seen_external_ids:
                    continue
                seen_external_ids.add(normalized.external_id)
                stats.fetched += 1
                try:
                    job, created = upsert_job(session, normalized)
                except Exception as exc:  # noqa: BLE001
                    stats.errors.append(f"{connector.slug}: upsert failed — {exc}")
                    log.warning("job_upsert_failed", source=connector.slug, error=str(exc))
                    session.rollback()
                    continue

                stats.created += int(created)
                stats.updated += int(not created)
                jobs.append(job)

            if results:
                session.commit()

    return stats, jobs


def post_process_jobs(
    session: Session,
    jobs: list[Job],
    snapshot: CandidateSnapshot | None,
    *,
    use_llm: bool,
    score_matches: bool,
) -> IngestionStats:
    """Deduplicate, embed, analyse and score a batch of newly ingested jobs."""
    stats = IngestionStats()

    for job in jobs:
        try:
            if deduplicate_job(session, job) is not None:
                stats.duplicates += 1
        except Exception as exc:  # noqa: BLE001
            log.warning("dedup_failed", job_id=str(job.id), error=str(exc))

    session.flush()

    for job in jobs:
        if not job.is_active:
            continue  # folded into another posting as a duplicate
        try:
            embed_job(job)
            analysis = analyze_job(
                session,
                job,
                user_id=snapshot.user_id if snapshot else None,
                use_llm=use_llm,
            )
            if score_matches and snapshot is not None:
                upsert_match(session, snapshot, job, analysis, use_llm=use_llm)
                stats.matched += 1
        except Exception as exc:  # noqa: BLE001
            stats.errors.append(f"post-process {job.id}: {exc}")
            log.warning("job_post_process_failed", job_id=str(job.id), error=str(exc))

    session.flush()
    return stats


def run_discovery(
    session: Session,
    user_id: uuid.UUID | None,
    *,
    source_slugs: list[str] | None = None,
    queries: list[str] | None = None,
    locations: list[str] | None = None,
    max_per_source: int | None = None,
    score_matches: bool = True,
    use_llm: bool = True,
) -> IngestionRun:
    """Run one full discovery pass and record it in ``ingestion_runs``."""
    started = time.perf_counter()
    sync_source_registry(session)

    profile: CandidateProfile | None = None
    snapshot: CandidateSnapshot | None = None
    if user_id is None:
        first_user = session.execute(select(User).order_by(User.created_at)).scalars().first()
        if first_user is not None:
            user_id = first_user.id

    if user_id is not None:
        profile = session.execute(
            select(CandidateProfile).where(CandidateProfile.user_id == user_id)
        ).scalar_one_or_none()
        if profile is not None:
            snapshot = build_candidate_snapshot(profile)

    effective_queries = queries or build_queries(profile)
    effective_locations = locations or build_locations(profile)
    limit = max_per_source or settings.ingestion_max_jobs_per_source

    disabled = list(profile.preference.disabled_sources) if profile and profile.preference else []
    db_disabled = [
        row.slug
        for row in session.execute(
            select(JobSource).where(JobSource.is_enabled.is_(False))
        ).scalars()
    ]
    disabled = list({*disabled, *db_disabled})

    if source_slugs:
        connectors = [c for slug in source_slugs if (c := get_source(slug)) and c.is_configured]
    else:
        connectors = enabled_sources(disabled)

    run = IngestionRun(
        user_id=user_id,
        source=",".join(c.slug for c in connectors)[:60],
        status="RUNNING",
        queries=effective_queries,
    )
    session.add(run)
    session.commit()

    total = IngestionStats()

    for connector in connectors:
        source_row = session.execute(
            select(JobSource).where(JobSource.slug == connector.slug)
        ).scalar_one_or_none()

        stats, jobs = ingest_from_source(
            session, connector, effective_queries, effective_locations, max_jobs=limit
        )
        total.merge(stats)

        if source_row is not None:
            source_row.last_run_at = datetime.now(UTC)
            source_row.total_jobs_ingested += stats.created
            if stats.errors:
                source_row.consecutive_failures += 1
                source_row.last_error = truncate(stats.errors[-1], 900)
            else:
                source_row.consecutive_failures = 0
                source_row.last_error = ""

        session.commit()

        post_stats = post_process_jobs(
            session, jobs, snapshot, use_llm=use_llm, score_matches=score_matches
        )
        total.merge(post_stats)
        session.commit()

        log.info(
            "source_ingested",
            source=connector.slug,
            fetched=stats.fetched,
            created=stats.created,
            updated=stats.updated,
        )

    run.jobs_fetched = total.fetched
    run.jobs_created = total.created
    run.jobs_updated = total.updated
    run.duplicates_found = total.duplicates
    run.matches_scored = total.matched
    run.duration_ms = int((time.perf_counter() - started) * 1000)
    run.status = "FAILED" if (total.errors and total.fetched == 0) else "SUCCESS"
    run.error = truncate(" | ".join(total.errors[:10]), 4000)
    run.finished_at = datetime.now(UTC)
    session.commit()

    log.info(
        "discovery_complete",
        run_id=str(run.id),
        fetched=total.fetched,
        created=total.created,
        duplicates=total.duplicates,
        matched=total.matched,
        duration_ms=run.duration_ms,
    )
    return run


def rescore_user_matches(
    session: Session, user_id: uuid.UUID, *, limit: int = 500, use_llm: bool = False
) -> int:
    """Re-score active jobs for a user, e.g. after preferences change."""
    profile = session.execute(
        select(CandidateProfile).where(CandidateProfile.user_id == user_id)
    ).scalar_one_or_none()
    if profile is None:
        return 0

    snapshot = build_candidate_snapshot(profile)
    jobs = list(
        session.execute(
            select(Job)
            .where(Job.is_active.is_(True))
            .order_by(Job.posting_date.desc().nullslast(), Job.created_at.desc())
            .limit(limit)
        ).scalars()
    )

    scored = 0
    for job in jobs:
        try:
            analysis = analyze_job(session, job, user_id=user_id, use_llm=False)
            upsert_match(session, snapshot, job, analysis, use_llm=use_llm)
            scored += 1
        except Exception as exc:  # noqa: BLE001
            log.warning("rescore_failed", job_id=str(job.id), error=str(exc))

    session.commit()
    log.info("matches_rescored", user_id=str(user_id), count=scored)
    return scored


def check_source_health(session: Session) -> list[dict]:
    """Ping every connector and persist the outcome."""
    sync_source_registry(session)
    results: list[dict] = []

    for connector in available_sources():
        ok, message = connector.health_check()
        row = session.execute(
            select(JobSource).where(JobSource.slug == connector.slug)
        ).scalar_one_or_none()
        if row is not None:
            row.last_health_ok = ok
            row.last_health_checked_at = datetime.now(UTC)
            row.is_configured = connector.is_configured
            if not ok:
                row.last_error = truncate(message, 900)
        results.append(
            {
                "slug": connector.slug,
                "name": connector.name,
                "ok": ok,
                "configured": connector.is_configured,
                "message": message,
            }
        )

    session.commit()
    return results

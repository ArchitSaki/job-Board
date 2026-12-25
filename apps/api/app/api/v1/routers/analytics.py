"""Dashboard, analytics, notifications and AI/agent observability."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession
from app.core.errors import NotFoundError
from app.models.application import Application, Interview, Notification
from app.models.enums import (
    INTERVIEW_STAGE_STATUSES,
    ApplicationStatus,
)
from app.models.job import IngestionRun, Job, JobMatch
from app.models.observability import AgentRun, AIUsage
from app.models.profile import CandidateProfile
from app.schemas.analytics import (
    AgentRunOut,
    AIUsageOut,
    AIUsageSummary,
    AnalyticsOverview,
    DashboardCard,
    DashboardSummary,
)
from app.schemas.application import NotificationOut
from app.schemas.common import MessageResponse
from app.services.analytics import build_overview, interview_stats
from app.services.dedup import duplicate_info_map
from app.services.observability import ai_usage_summary
from app.services.search import load_user_job_context

router = APIRouter(tags=["analytics"])

STRONG_MATCH_THRESHOLD = 80.0
TOP_JOBS_LIMIT = 8


@router.get("/analytics", response_model=AnalyticsOverview)
def analytics(session: DbSession, user: CurrentUser) -> AnalyticsOverview:
    """Full analytics payload. Every rate carries its sample size."""
    return build_overview(session, user.id)


@router.get("/dashboard", response_model=DashboardSummary)
def dashboard(session: DbSession, user: CurrentUser) -> DashboardSummary:
    """Headline cards plus today's best-matching jobs."""
    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    def count(statement) -> int:  # noqa: ANN001
        return session.execute(select(func.count()).select_from(statement.subquery())).scalar_one()

    jobs_today = count(select(Job.id).where(Job.created_at >= today_start, Job.is_active.is_(True)))
    strong_matches = count(
        select(JobMatch.id).where(
            JobMatch.user_id == user.id, JobMatch.match_score >= STRONG_MATCH_THRESHOLD
        )
    )

    applications = list(
        session.execute(select(Application).where(Application.user_id == user.id)).scalars()
    )
    applied = [a for a in applications if a.applied_at is not None]
    responded = [a for a in applied if a.first_response_at is not None]

    def status_count(value: ApplicationStatus) -> int:
        return sum(1 for a in applications if a.status == value.value)

    interviews_count = sum(
        1 for a in applications if ApplicationStatus(a.status) in INTERVIEW_STAGE_STATUSES
    )

    cards = [
        DashboardCard(key="jobs_today", label="Jobs found today", value=jobs_today),
        DashboardCard(
            key="strong_matches",
            label="Strong matches",
            value=strong_matches,
            hint=f"Score {STRONG_MATCH_THRESHOLD:.0f}+",
        ),
        DashboardCard(key="applications", label="Applications", value=len(applied)),
        DashboardCard(
            key="oa", label="Online assessments", value=status_count(ApplicationStatus.OA)
        ),
        DashboardCard(key="interviews", label="Interviews", value=interviews_count),
        DashboardCard(key="offers", label="Offers", value=status_count(ApplicationStatus.OFFER)),
        DashboardCard(
            key="rejections", label="Rejections", value=status_count(ApplicationStatus.REJECTED)
        ),
        DashboardCard(
            key="response_rate",
            label="Response rate",
            value=round(len(responded) / len(applied) * 100, 1) if applied else 0.0,
            unit="percent",
            hint=f"n={len(applied)}",
        ),
    ]

    # Top jobs today — ranked, excluding anything already tracked.
    tracked_job_ids = {a.job_id for a in applications}
    top_rows = session.execute(
        select(Job, JobMatch)
        .join(JobMatch, JobMatch.job_id == Job.id)
        .where(
            JobMatch.user_id == user.id,
            Job.is_active.is_(True),
            JobMatch.recommendation != "NOT_ELIGIBLE",
        )
        .order_by(JobMatch.rank_score.desc())
        .limit(TOP_JOBS_LIMIT * 3)
    ).all()

    top_jobs: list[dict] = []
    job_ids = [job.id for job, _ in top_rows]
    duplicates = duplicate_info_map(session, job_ids)
    _, saved_ids, _ = load_user_job_context(session, job_ids, user.id)

    for job, match in top_rows:
        if job.id in tracked_job_ids:
            continue
        group = duplicates.get(job.id)
        top_jobs.append(
            {
                "id": str(job.id),
                "company": job.company,
                "company_logo": job.company_logo,
                "title": job.title,
                "location": job.location,
                "remote_type": job.remote_type,
                "salary_min": job.salary_min,
                "salary_max": job.salary_max,
                "salary_currency": job.salary_currency,
                "source": job.source,
                "application_url": job.application_url or job.source_url,
                "posting_date": job.posting_date.isoformat() if job.posting_date else None,
                "match_score": match.match_score,
                "recommendation": match.recommendation,
                "strengths": match.strengths[:4],
                "missing_requirements": match.missing_requirements[:4],
                "explanation": match.explanation,
                "is_saved": job.id in saved_ids,
                "source_count": len(group.sources) if group else 1,
            }
        )
        if len(top_jobs) >= TOP_JOBS_LIMIT:
            break

    # Today's actions summary (kept in sync with /applications/today).
    week_ahead = now + timedelta(days=7)
    upcoming_interviews = session.execute(
        select(func.count())
        .select_from(Interview)
        .where(
            Interview.user_id == user.id,
            Interview.scheduled_at.is_not(None),
            Interview.scheduled_at.between(now, week_ahead),
        )
    ).scalar_one()

    from app.services.applications import applications_needing_follow_up  # noqa: PLC0415

    follow_ups = applications_needing_follow_up(session, user.id)

    summary: list[str] = []
    if follow_ups:
        summary.append(f"{len(follow_ups)} application(s) need follow-up")
    if upcoming_interviews:
        summary.append(f"{upcoming_interviews} interview(s) this week")
    if not summary:
        summary.append("No pending actions")

    profile = session.execute(
        select(CandidateProfile).where(CandidateProfile.user_id == user.id)
    ).scalar_one_or_none()

    completeness = 0
    if profile is not None:
        checks = [
            bool(profile.full_name and profile.email),
            bool(profile.educations),
            len(profile.skills) >= 5,
            bool(profile.experiences or profile.projects),
            bool(profile.preference and profile.preference.target_roles),
            bool(profile.summary),
        ]
        completeness = int(sum(checks) / len(checks) * 100)

    last_run = session.execute(
        select(IngestionRun)
        .where(IngestionRun.user_id == user.id)
        .order_by(IngestionRun.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    recent_events = [
        {
            "id": str(a.id),
            "job_id": str(a.job_id),
            "status": a.status,
            "updated_at": a.updated_at.isoformat(),
        }
        for a in sorted(applications, key=lambda x: x.updated_at, reverse=True)[:5]
    ]

    return DashboardSummary(
        cards=cards,
        top_jobs_today=top_jobs,
        today_actions_summary=summary,
        recent_events=recent_events,
        profile_completeness=completeness,
        last_ingestion_at=last_run.created_at if last_run else None,
        generated_at=now,
    )


@router.get("/analytics/interviews", response_model=dict)
def interviews_summary(session: DbSession, user: CurrentUser) -> dict:
    return interview_stats(session, user.id)


# ------------------------------------------------------------ notifications
@router.get("/notifications", response_model=list[NotificationOut])
def list_notifications(
    session: DbSession,
    user: CurrentUser,
    unread_only: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[NotificationOut]:
    statement = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        statement = statement.where(Notification.is_read.is_(False))
    rows = session.execute(
        statement.order_by(Notification.created_at.desc()).limit(limit)
    ).scalars()
    return [NotificationOut.model_validate(n) for n in rows]


@router.post("/notifications/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: uuid.UUID, session: DbSession, user: CurrentUser) -> NotificationOut:
    notification = session.get(Notification, notification_id)
    if notification is None or notification.user_id != user.id:
        raise NotFoundError("Notification not found.")
    notification.is_read = True
    notification.read_at = datetime.now(UTC)
    session.commit()
    return NotificationOut.model_validate(notification)


@router.post("/notifications/read-all", response_model=MessageResponse)
def mark_all_read(session: DbSession, user: CurrentUser) -> MessageResponse:
    rows = session.execute(
        select(Notification).where(Notification.user_id == user.id, Notification.is_read.is_(False))
    ).scalars()
    count = 0
    for notification in rows:
        notification.is_read = True
        notification.read_at = datetime.now(UTC)
        count += 1
    session.commit()
    return MessageResponse(message=f"{count} notification(s) marked as read.")


# ------------------------------------------------------------ observability
@router.get("/observability/agent-runs", response_model=list[AgentRunOut])
def list_agent_runs(
    session: DbSession,
    user: CurrentUser,
    agent: str | None = None,
    trace_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[AgentRunOut]:
    """Inspect every agent execution: inputs, outputs, tokens, latency, errors."""
    statement = select(AgentRun).where(AgentRun.user_id == user.id)
    if agent:
        statement = statement.where(AgentRun.agent == agent)
    if trace_id:
        statement = statement.where(AgentRun.trace_id == trace_id)
    rows = session.execute(statement.order_by(AgentRun.created_at.desc()).limit(limit)).scalars()
    return [AgentRunOut.model_validate(r) for r in rows]


@router.get("/observability/agent-runs/{run_id}", response_model=AgentRunOut)
def get_agent_run(run_id: uuid.UUID, session: DbSession, user: CurrentUser) -> AgentRunOut:
    run = session.get(AgentRun, run_id)
    if run is None or (run.user_id is not None and run.user_id != user.id):
        raise NotFoundError("Agent run not found.")
    return AgentRunOut.model_validate(run)


@router.get("/observability/ai-usage", response_model=AIUsageSummary)
def usage_summary(
    session: DbSession, user: CurrentUser, days: int = Query(default=30, ge=1, le=365)
) -> AIUsageSummary:
    """AI cost/latency dashboard."""
    return ai_usage_summary(session, user.id, days=days)


@router.get("/observability/ai-usage/calls", response_model=list[AIUsageOut])
def usage_calls(
    session: DbSession, user: CurrentUser, limit: int = Query(default=50, ge=1, le=200)
) -> list[AIUsageOut]:
    rows = session.execute(
        select(AIUsage)
        .where(AIUsage.user_id == user.id)
        .order_by(AIUsage.created_at.desc())
        .limit(limit)
    ).scalars()
    return [AIUsageOut.model_validate(r) for r in rows]

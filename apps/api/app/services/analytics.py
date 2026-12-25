"""Job-search analytics.

Every rate is reported with the sample size it was computed from, and any
segment below ``MIN_SAMPLE_SIZE`` is flagged ``is_significant=False``. Insights
are generated from the data only — nothing here is written by a model, so no
insight can be fabricated.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.application import Application, Interview
from app.models.enums import (
    INTERVIEW_STAGE_STATUSES,
    ApplicationStatus,
    InterviewResult,
)
from app.models.job import Job, JobMatch
from app.schemas.analytics import (
    AnalyticsOverview,
    Breakdown,
    BreakdownItem,
    FunnelStage,
    Insight,
    Metric,
    TimeSeries,
    TimeSeriesPoint,
)
from app.services.taxonomy import canonical_location, extract_roles

#: Minimum applications before a percentage is presented as meaningful.
MIN_SAMPLE = settings.min_sample_size


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator * 100, 1) if denominator else 0.0


def _significant(sample_size: int) -> bool:
    return sample_size >= MIN_SAMPLE


def _load_applications(
    session: Session, user_id: uuid.UUID
) -> list[tuple[Application, Job | None]]:
    rows = session.execute(
        select(Application, Job)
        .outerjoin(Job, Job.id == Application.job_id)
        .where(Application.user_id == user_id)
        .order_by(Application.created_at.asc())
    ).all()
    return [(row[0], row[1]) for row in rows]


def _reached(application: Application, statuses: frozenset[ApplicationStatus]) -> bool:
    """True when the application is currently at, or has passed through, ``statuses``.

    ``first_response_at``/``applied_at`` make the historical part reliable even
    after the application later moves to REJECTED.
    """
    current = ApplicationStatus(application.status)
    if current in statuses:
        return True
    # An application that was rejected after an interview still counts as having
    # reached the interview stage; the event timeline records that.
    return any(
        ApplicationStatus(event.to_status) in statuses
        for event in application.events
        if event.to_status
    )


def compute_funnel(applications: list[Application]) -> list[FunnelStage]:
    total = len(applications)
    applied = sum(1 for a in applications if a.applied_at is not None)
    responded = sum(1 for a in applications if a.first_response_at is not None)
    oa = sum(1 for a in applications if _reached(a, frozenset({ApplicationStatus.OA})))
    interview = sum(1 for a in applications if _reached(a, INTERVIEW_STAGE_STATUSES))
    offer = sum(1 for a in applications if _reached(a, frozenset({ApplicationStatus.OFFER})))

    stages = [
        ("Tracked", total),
        ("Applied", applied),
        ("Responded", responded),
        ("Online assessment", oa),
        ("Interview", interview),
        ("Offer", offer),
    ]

    result: list[FunnelStage] = []
    previous = None
    for name, count in stages:
        result.append(
            FunnelStage(
                stage=name,
                count=count,
                conversion_from_previous=_rate(count, previous) if previous else None,
                conversion_from_applied=_rate(count, applied) if applied else None,
            )
        )
        previous = count
    return result


def compute_metrics(applications: list[Application]) -> list[Metric]:
    total = len(applications)
    applied = [a for a in applications if a.applied_at is not None]
    applied_count = len(applied)
    responded = [a for a in applied if a.first_response_at is not None]
    oa = [a for a in applied if _reached(a, frozenset({ApplicationStatus.OA}))]
    interview = [a for a in applied if _reached(a, INTERVIEW_STAGE_STATUSES)]
    offer = [a for a in applied if _reached(a, frozenset({ApplicationStatus.OFFER}))]
    rejected = [a for a in applications if a.status == ApplicationStatus.REJECTED.value]

    response_times = [
        (a.first_response_at - a.applied_at).total_seconds() / 86400
        for a in responded
        if a.applied_at and a.first_response_at
    ]
    average_response_days = (
        round(sum(response_times) / len(response_times), 1) if response_times else 0.0
    )

    week_ago = datetime.now(UTC) - timedelta(days=7)
    this_week = sum(1 for a in applied if a.applied_at and a.applied_at >= week_ago)

    hint = "" if _significant(applied_count) else f"Based on only {applied_count} applications."

    return [
        Metric(key="total_tracked", label="Jobs tracked", value=total, sample_size=total),
        Metric(key="applied", label="Applications sent", value=applied_count, sample_size=total),
        Metric(
            key="response_rate",
            label="Response rate",
            value=_rate(len(responded), applied_count),
            unit="percent",
            sample_size=applied_count,
            is_significant=_significant(applied_count),
            hint=hint,
        ),
        Metric(
            key="oa_rate",
            label="OA conversion",
            value=_rate(len(oa), applied_count),
            unit="percent",
            sample_size=applied_count,
            is_significant=_significant(applied_count),
            hint=hint,
        ),
        Metric(
            key="interview_rate",
            label="Interview conversion",
            value=_rate(len(interview), applied_count),
            unit="percent",
            sample_size=applied_count,
            is_significant=_significant(applied_count),
            hint=hint,
        ),
        Metric(
            key="offer_rate",
            label="Offer conversion",
            value=_rate(len(offer), applied_count),
            unit="percent",
            sample_size=applied_count,
            is_significant=_significant(applied_count),
            hint=hint,
        ),
        Metric(
            key="rejections",
            label="Rejections",
            value=len(rejected),
            sample_size=applied_count,
        ),
        Metric(
            key="avg_response_days",
            label="Avg. time to response",
            value=average_response_days,
            unit="days",
            sample_size=len(response_times),
            is_significant=_significant(len(response_times)),
        ),
        Metric(
            key="applications_this_week",
            label="Applications this week",
            value=this_week,
            sample_size=applied_count,
        ),
    ]


def applications_over_time(applications: list[Application], *, days: int = 90) -> TimeSeries:
    cutoff = (datetime.now(UTC) - timedelta(days=days)).date()
    counts: Counter[str] = Counter()
    for application in applications:
        reference = application.applied_at or application.created_at
        if reference and reference.date() >= cutoff:
            counts[reference.date().isoformat()] += 1

    points = [
        TimeSeriesPoint(date=day, value=counts.get(day, 0))
        for day in sorted(
            {
                (datetime.now(UTC).date() - timedelta(days=offset)).isoformat()
                for offset in range(days)
            }
        )
    ]
    return TimeSeries(
        key="applications_over_time",
        label="Applications over time",
        points=points,
        total=sum(counts.values()),
    )


def _segment_breakdown(
    key: str,
    label: str,
    pairs: list[tuple[str, Application]],
    *,
    limit: int = 12,
) -> Breakdown:
    """Group applications by a label and compute per-segment response rates."""
    grouped: dict[str, list[Application]] = defaultdict(list)
    for segment, application in pairs:
        if segment:
            grouped[segment].append(application)

    items: list[BreakdownItem] = []
    for segment, group in grouped.items():
        applied = [a for a in group if a.applied_at is not None]
        responded = [a for a in applied if a.first_response_at is not None]
        items.append(
            BreakdownItem(
                label=segment,
                count=len(group),
                rate=_rate(len(responded), len(applied)) if applied else None,
                sample_size=len(applied),
                is_significant=_significant(len(applied)),
            )
        )

    items.sort(key=lambda i: -i.count)
    return Breakdown(key=key, label=label, items=items[:limit], sample_size=len(pairs))


def match_score_distribution(session: Session, user_id: uuid.UUID) -> Breakdown:
    buckets = [
        (0, 40, "0-40"),
        (40, 55, "40-55"),
        (55, 70, "55-70"),
        (70, 85, "70-85"),
        (85, 101, "85-100"),
    ]
    scores = list(
        session.execute(select(JobMatch.match_score).where(JobMatch.user_id == user_id)).scalars()
    )
    items = [
        BreakdownItem(
            label=label,
            count=sum(1 for s in scores if low <= s < high),
            sample_size=len(scores),
            is_significant=_significant(len(scores)),
        )
        for low, high, label in buckets
    ]
    return Breakdown(
        key="match_score_distribution",
        label="Match score distribution",
        items=items,
        sample_size=len(scores),
    )


def match_score_vs_response(applications: list[Application]) -> Breakdown:
    """Does applying to higher-scoring jobs actually produce more responses?"""
    buckets = [(0, 55, "Below 55"), (55, 70, "55-70"), (70, 85, "70-85"), (85, 101, "85-100")]
    scored = [a for a in applications if a.match_score_at_apply is not None and a.applied_at]

    items: list[BreakdownItem] = []
    for low, high, label in buckets:
        group = [a for a in scored if low <= (a.match_score_at_apply or 0) < high]
        responded = [a for a in group if a.first_response_at is not None]
        items.append(
            BreakdownItem(
                label=label,
                count=len(group),
                rate=_rate(len(responded), len(group)) if group else None,
                sample_size=len(group),
                is_significant=_significant(len(group)),
            )
        )
    return Breakdown(
        key="match_score_vs_response",
        label="Match score vs response rate",
        items=items,
        sample_size=len(scored),
    )


def skill_gap_breakdown(
    session: Session, applications: list[tuple[Application, Job | None]], user_id: uuid.UUID
) -> Breakdown:
    """Which missing skills appear most often on applications that were rejected?"""
    rejected_job_ids = [
        application.job_id
        for application, _ in applications
        if application.status == ApplicationStatus.REJECTED.value
    ]
    if not rejected_job_ids:
        return Breakdown(key="skill_gaps", label="Skill gaps in rejected applications", items=[])

    matches = session.execute(
        select(JobMatch).where(JobMatch.user_id == user_id, JobMatch.job_id.in_(rejected_job_ids))
    ).scalars()

    counter: Counter[str] = Counter()
    for match in matches:
        counter.update(str(skill) for skill in (match.missing_requirements or []))

    sample = len(rejected_job_ids)
    items = [
        BreakdownItem(
            label=skill, count=count, sample_size=sample, is_significant=_significant(sample)
        )
        for skill, count in counter.most_common(12)
    ]
    return Breakdown(
        key="skill_gaps",
        label="Skill gaps in rejected applications",
        items=items,
        sample_size=sample,
    )


def generate_insights(
    metrics: list[Metric],
    by_role: Breakdown,
    by_source: Breakdown,
    score_vs_response: Breakdown,
    skill_gaps: Breakdown,
) -> list[Insight]:
    """Derive observations strictly from the computed data."""
    insights: list[Insight] = []
    metric_map = {m.key: m for m in metrics}

    applied = metric_map.get("applied")
    if applied is None or applied.value < 1:
        return [
            Insight(
                title="No applications tracked yet",
                detail=(
                    "Mark jobs as applied to start building your analytics. "
                    f"Rates become meaningful from about {MIN_SAMPLE} applications."
                ),
                sample_size=0,
                is_significant=False,
            )
        ]

    applied_count = int(applied.value)

    if applied_count < MIN_SAMPLE:
        insights.append(
            Insight(
                title="Too early for reliable rates",
                detail=(
                    f"You have {applied_count} tracked application(s). "
                    f"Percentages are shown but should not be trusted below {MIN_SAMPLE}."
                ),
                sample_size=applied_count,
                is_significant=False,
            )
        )

    # Role comparison — only when both segments are large enough.
    significant_roles = [i for i in by_role.items if i.is_significant and i.rate is not None]
    if len(significant_roles) >= 2:
        best, worst = significant_roles[0], significant_roles[-1]
        for item in significant_roles:
            if item.rate is not None and best.rate is not None and item.rate > best.rate:
                best = item
            if item.rate is not None and worst.rate is not None and item.rate < worst.rate:
                worst = item
        if best.label != worst.label and (best.rate or 0) - (worst.rate or 0) >= 10:
            insights.append(
                Insight(
                    title=f"{best.label} applications respond better",
                    detail=(
                        f"{best.label}: {best.rate:.0f}% response rate over {best.sample_size} "
                        f"applications, compared with {worst.rate:.0f}% for {worst.label} "
                        f"over {worst.sample_size}."
                    ),
                    sample_size=best.sample_size + worst.sample_size,
                    is_significant=True,
                    sentiment="positive",
                    evidence={"best": best.model_dump(), "worst": worst.model_dump()},
                )
            )

    significant_sources = [i for i in by_source.items if i.is_significant and i.rate is not None]
    if significant_sources:
        best_source = max(significant_sources, key=lambda i: i.rate or 0)
        insights.append(
            Insight(
                title=f"Best performing source: {best_source.label}",
                detail=(
                    f"{best_source.rate:.0f}% response rate across {best_source.sample_size} "
                    "applications from this source."
                ),
                sample_size=best_source.sample_size,
                is_significant=True,
                sentiment="positive",
            )
        )

    high = next(
        (i for i in score_vs_response.items if i.label == "85-100" and i.is_significant), None
    )
    low = next(
        (i for i in score_vs_response.items if i.label == "Below 55" and i.is_significant), None
    )
    if high and low and high.rate is not None and low.rate is not None and high.rate > low.rate:
        insights.append(
            Insight(
                title="Higher match scores are converting better",
                detail=(
                    f"Jobs scored 85-100 responded {high.rate:.0f}% of the time "
                    f"({high.sample_size} applications) versus {low.rate:.0f}% for those "
                    f"below 55 ({low.sample_size} applications)."
                ),
                sample_size=high.sample_size + low.sample_size,
                is_significant=True,
                sentiment="positive",
            )
        )

    if skill_gaps.items and skill_gaps.sample_size >= 3:
        top = skill_gaps.items[:3]
        insights.append(
            Insight(
                title="Most common gaps on rejected applications",
                detail=(
                    ", ".join(f"{i.label} ({i.count}×)" for i in top)
                    + f". Based on {skill_gaps.sample_size} rejected application(s) — "
                    "this is a correlation, not a stated reason for rejection."
                ),
                sample_size=skill_gaps.sample_size,
                is_significant=_significant(skill_gaps.sample_size),
                sentiment="negative",
            )
        )

    response = metric_map.get("response_rate")
    if response and response.is_significant:
        if response.value >= 20:
            insights.append(
                Insight(
                    title="Healthy response rate",
                    detail=(
                        f"{response.value:.0f}% of your {response.sample_size} applications got a "
                        "response, which is above the typical fresher benchmark."
                    ),
                    sample_size=response.sample_size,
                    is_significant=True,
                    sentiment="positive",
                )
            )
        elif response.value < 5:
            insights.append(
                Insight(
                    title="Low response rate",
                    detail=(
                        f"Only {response.value:.0f}% of {response.sample_size} applications got a "
                        "response. Consider targeting higher-match roles or seeking referrals."
                    ),
                    sample_size=response.sample_size,
                    is_significant=True,
                    sentiment="negative",
                )
            )

    return insights


def build_overview(session: Session, user_id: uuid.UUID) -> AnalyticsOverview:
    """Compute the full analytics payload for one user."""
    pairs = _load_applications(session, user_id)
    applications = [application for application, _ in pairs]

    role_pairs = [
        (role, application)
        for application, job in pairs
        if job
        for role in (extract_roles(job.title)[:1] or ["Other"])
    ]
    company_pairs = [(job.company, application) for application, job in pairs if job]
    location_pairs = [
        (canonical_location(job.location) or "Unspecified", application)
        for application, job in pairs
        if job
    ]
    source_pairs = [
        (application.source or (job.source if job else "manual"), application)
        for application, job in pairs
    ]

    metrics = compute_metrics(applications)
    by_role = _segment_breakdown("applications_by_role", "Applications by role", role_pairs)
    by_company = _segment_breakdown(
        "applications_by_company", "Applications by company", company_pairs
    )
    by_location = _segment_breakdown(
        "applications_by_location", "Applications by location", location_pairs
    )
    by_source = _segment_breakdown("applications_by_source", "Applications by source", source_pairs)
    score_vs_response = match_score_vs_response(applications)
    skill_gaps = skill_gap_breakdown(session, pairs, user_id)

    return AnalyticsOverview(
        metrics=metrics,
        funnel=compute_funnel(applications),
        applications_over_time=applications_over_time(applications),
        applications_by_role=by_role,
        applications_by_company=by_company,
        applications_by_location=by_location,
        applications_by_source=by_source,
        match_score_distribution=match_score_distribution(session, user_id),
        match_score_vs_response=score_vs_response,
        skill_gaps=skill_gaps,
        insights=generate_insights(metrics, by_role, by_source, score_vs_response, skill_gaps),
        min_sample_size=MIN_SAMPLE,
        generated_at=datetime.now(UTC),
    )


def interview_stats(session: Session, user_id: uuid.UUID) -> dict:
    """Counts used by the interviews page header."""
    total = session.execute(
        select(func.count()).select_from(Interview).where(Interview.user_id == user_id)
    ).scalar_one()
    upcoming = session.execute(
        select(func.count())
        .select_from(Interview)
        .where(
            Interview.user_id == user_id,
            Interview.scheduled_at.is_not(None),
            Interview.scheduled_at >= datetime.now(UTC),
        )
    ).scalar_one()
    passed = session.execute(
        select(func.count())
        .select_from(Interview)
        .where(Interview.user_id == user_id, Interview.result == InterviewResult.PASSED.value)
    ).scalar_one()
    return {"total": total, "upcoming": upcoming, "passed": passed}

"""Background task implementations.

Each task opens its own session and is safe to run from Celery or from an
inline thread. Tasks never raise into the caller: failures are logged and
recorded on the relevant run row.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select

from app.core.config import settings
from app.core.logging import get_logger
from app.db.session import session_scope
from app.models.application import Notification, Reminder
from app.models.enums import NotificationType, ReminderStatus
from app.models.job import Job, JobMatch, SavedSearch
from app.services.ingestion import check_source_health, rescore_user_matches, run_discovery
from app.workers.queue import register_task

log = get_logger(__name__)

STRONG_MATCH_THRESHOLD = 80.0

# ---------------------------------------------------------------------------
# Instant push-alert helpers (Telegram / Discord)
# ---------------------------------------------------------------------------
_INDIA_CITIES = [
    "Bangalore", "Bengaluru", "Pune", "Hyderabad", "Mumbai",
    "Delhi", "Noida", "Gurgaon", "Gurugram", "Chennai",
    "Kolkata", "Ahmedabad", "Kochi", "Jaipur", "Indore",
    "Chandigarh", "Coimbatore", "Visakhapatnam", "Bhubaneswar",
    "Nagpur", "Mysore", "India",
]


def _format_job_alert(job: Job, score: float | None = None) -> str:
    """Compose a clean HTML Telegram/Discord message for one job."""
    import html as html_lib
    score_str = f" — <b>{score:.0f}% Match</b>" if score is not None else ""
    salary = ""
    if job.salary_min or job.salary_max:
        lo = f"{job.salary_min / 100_000:.0f}" if job.salary_min else "?"
        hi = f"{job.salary_max / 100_000:.0f}" if job.salary_max else "?"
        currency = job.salary_currency or "INR"
        salary = f"\n💰 <b>{lo}–{hi} LPA ({currency})</b>"
    grad = ""
    if job.graduation_years:
        grad = f"\n🎓 Batch: {', '.join(str(y) for y in sorted(job.graduation_years))}"
    remote_icon = {"REMOTE": "🌐", "HYBRID": "🔀", "ONSITE": "🏢"}.get(
        str(job.remote_type or "").upper(), "📍"
    )
    apply_url = job.application_url or job.source_url or ""
    link = f"\n🔗 <a href='{apply_url}'>Apply Now</a>" if apply_url else ""
    comp = html_lib.escape(job.company or "Company")
    title = html_lib.escape(job.title or "Job")
    loc = html_lib.escape(job.location or "India")
    return (
        f"🔥 <b>New Role{score_str}</b>\n"
        f"🏢 <b>{comp}</b>\n"
        f"💼 {title}\n"
        f"{remote_icon} {loc}"
        f"{salary}{grad}{link}"
    )


def _send_telegram(text: str, parse_mode: str = "HTML") -> None:
    """POST one message to Telegram. Safely falls back to plain text if markup fails."""
    token = settings.telegram_bot_token
    chat_id = settings.telegram_chat_id
    if not token or not chat_id:
        return
    try:
        r = httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": parse_mode},
            timeout=10.0,
        )
        if r.status_code != 200:
            log.warning("telegram_alert_http_error", status=r.status_code, body=r.text[:200])
            if "can't parse" in r.text or "parse_mode" in r.text:
                httpx.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={"chat_id": chat_id, "text": text},
                    timeout=10.0,
                )
    except Exception as exc:  # noqa: BLE001
        log.warning("telegram_alert_failed", chat_id=chat_id, error=str(exc))


def _send_discord(text: str) -> None:
    """POST one message to a Discord webhook. Silently swallows errors."""
    webhook = settings.discord_webhook_url
    if not webhook:
        return
    try:
        httpx.post(webhook, json={"content": text}, timeout=10.0)
    except Exception:  # noqa: BLE001
        log.warning("discord_alert_failed")


def push_job_alerts(
    uid: uuid.UUID | None,
    run_created_at: datetime,
    session: Any,
) -> int:
    """Send Telegram/Discord notifications for matches or newly discovered postings."""
    from app.models.user import User  # noqa: PLC0415
    if uid is None:
        user = session.execute(select(User).order_by(User.created_at)).scalars().first()
        if user is not None:
            uid = user.id

    threshold = settings.alert_match_threshold
    sent = 0

    if uid is not None:
        matches = (
            session.execute(
                select(JobMatch)
                .join(Job, Job.id == JobMatch.job_id)
                .where(
                    JobMatch.user_id == uid,
                    JobMatch.match_score >= threshold,
                    Job.is_active.is_(True),
                    JobMatch.updated_at >= run_created_at,
                )
            )
            .scalars()
            .all()
        )

        for match in matches:
            text = _format_job_alert(match.job, score=match.match_score)
            _send_telegram(text)
            _send_discord(text)
            sent += 1
            log.info(
                "job_alert_dispatched",
                job_id=str(match.job_id),
                score=match.match_score,
            )

    # If no matched alerts were sent (e.g. no profile/preference, or low threshold),
    # push newly created active jobs from this run (capped at 10 to avoid spamming)
    if sent == 0:
        new_jobs = (
            session.execute(
                select(Job)
                .where(
                    Job.is_active.is_(True),
                    Job.duplicate_of_id.is_(None),
                    Job.created_at >= run_created_at,
                )
                .order_by(Job.created_at.desc())
                .limit(10)
            )
            .scalars()
            .all()
        )
        for job in new_jobs:
            text = _format_job_alert(job)
            _send_telegram(text)
            _send_discord(text)
            sent += 1

    return sent


@register_task("discover_jobs")
def task_discover_jobs(
    user_id: str | None = None,
    source_slugs: list[str] | None = None,
    queries: list[str] | None = None,
    locations: list[str] | None = None,
    max_per_source: int | None = None,
    score_matches: bool = True,
    use_llm: bool = True,
) -> dict:
    """Run the discovery pipeline and notify the user about strong new matches."""
    uid = uuid.UUID(user_id) if user_id else None

    with session_scope() as session:
        run = run_discovery(
            session,
            uid,
            source_slugs=source_slugs,
            queries=queries,
            locations=locations,
            max_per_source=max_per_source,
            score_matches=score_matches,
            use_llm=use_llm,
        )
        result = {
            "ingestion_run_id": str(run.id),
            "fetched": run.jobs_fetched,
            "created": run.jobs_created,
            "duplicates": run.duplicates_found,
            "matched": run.matches_scored,
        }

        if uid is not None:
            strong = (
                session.execute(
                    select(JobMatch)
                    .join(Job, Job.id == JobMatch.job_id)
                    .where(
                        JobMatch.user_id == uid,
                        JobMatch.match_score >= STRONG_MATCH_THRESHOLD,
                        Job.is_active.is_(True),
                        JobMatch.updated_at >= run.created_at,
                    )
                )
                .scalars()
                .all()
            )

            session.add(
                Notification(
                    user_id=uid,
                    notification_type=NotificationType.INGESTION_COMPLETE.value,
                    title=f"Discovery finished — {run.jobs_created} new job(s)",
                    body=(
                        f"Fetched {run.jobs_fetched}, added {run.jobs_created}, "
                        f"merged {run.duplicates_found} duplicate(s), "
                        f"scored {run.matches_scored}."
                    ),
                    link="/jobs",
                    payload=result,
                )
            )

            if strong:
                session.add(
                    Notification(
                        user_id=uid,
                        notification_type=NotificationType.NEW_MATCHES.value,
                        title=f"{len(strong)} strong match(es) found",
                        body="New roles scoring 80+ are waiting for your review.",
                        link="/jobs?min_match_score=80",
                        payload={"count": len(strong)},
                    )
                )
            result["strong_matches"] = len(strong)

        # ---- instant push alerts (Telegram / Discord) ----
        alerts_sent = push_job_alerts(uid, run.created_at, session)
        result["alerts_sent"] = alerts_sent

        # Send instant discovery summary to Telegram
        summary_msg = (
            f"🚀 <b>JobPilot Discovery Completed</b>\n\n"
            f"📥 Fetched: <b>{run.jobs_fetched}</b> postings\n"
            f"✨ Added: <b>{run.jobs_created}</b> new roles\n"
            f"🔄 Duplicates merged: <b>{run.duplicates_found}</b>\n"
            f"🎯 Matches scored: <b>{run.matches_scored}</b>\n"
            f"🔔 Instant alerts sent: <b>{alerts_sent}</b>"
        )
        _send_telegram(summary_msg)

    return result


@register_task("rescore_matches")
def task_rescore_matches(user_id: str, limit: int = 500, use_llm: bool = False) -> dict:
    """Re-score a user's jobs, e.g. after their profile or preferences change."""
    with session_scope() as session:
        count = rescore_user_matches(session, uuid.UUID(user_id), limit=limit, use_llm=use_llm)
    return {"rescored": count}


@register_task("tailor_resume")
def task_tailor_resume(
    user_id: str,
    job_id: str,
    resume_id: str | None = None,
    use_llm: bool = True,
    include_projects: bool = True,
    max_bullets_per_experience: int = 5,
) -> dict:
    """Run the resume tailoring graph in the background."""
    from app.agents.resume_graph import run_resume_graph  # noqa: PLC0415 - avoids import cycle

    state = run_resume_graph(
        uuid.UUID(user_id),
        uuid.UUID(job_id),
        resume_id=uuid.UUID(resume_id) if resume_id else None,
        use_llm=use_llm,
        include_projects=include_projects,
        max_bullets_per_experience=max_bullets_per_experience,
    )

    version_id = state.get("resume_version_id")
    with session_scope() as session:
        session.add(
            Notification(
                user_id=uuid.UUID(user_id),
                notification_type=NotificationType.RESUME_READY.value,
                title="Tailored resume ready for review",
                body=(
                    f"Compatibility score {state.get('ats_score', 0):.0f}/100. "
                    f"{len(state.get('rejected_claims', []))} unverifiable claim(s) removed."
                ),
                link=f"/resumes/{version_id}" if version_id else "/resumes",
                payload={"resume_version_id": str(version_id) if version_id else ""},
            )
        )

    return {
        "resume_version_id": str(version_id) if version_id else "",
        "ats_score": state.get("ats_score"),
        "rejected_claims": len(state.get("rejected_claims", [])),
    }


@register_task("check_sources")
def task_check_sources() -> dict:
    """Health-check every connector."""
    with session_scope() as session:
        results = check_source_health(session)
    return {"sources": results}


@register_task("dispatch_reminders")
def task_dispatch_reminders() -> dict:
    """Turn due reminders into notifications."""
    now = datetime.now(UTC)
    created = 0

    with session_scope() as session:
        due = list(
            session.execute(
                select(Reminder).where(
                    Reminder.status == ReminderStatus.PENDING.value, Reminder.due_at <= now
                )
            ).scalars()
        )

        # Load existing reminder notifications once and dedupe in Python — JSON
        # containment operators differ between PostgreSQL and SQLite.
        already_notified = {
            str((notification.payload or {}).get("reminder_id", ""))
            for notification in session.execute(
                select(Notification).where(
                    Notification.notification_type == NotificationType.REMINDER_DUE.value
                )
            ).scalars()
        }

        for reminder in due:
            if str(reminder.id) in already_notified:
                continue

            session.add(
                Notification(
                    user_id=reminder.user_id,
                    notification_type=NotificationType.REMINDER_DUE.value,
                    title=reminder.title,
                    body=reminder.notes,
                    link=(
                        f"/applications/{reminder.application_id}"
                        if reminder.application_id
                        else "/applications"
                    ),
                    payload={"reminder_id": str(reminder.id)},
                )
            )
            created += 1

    return {"notifications_created": created}


@register_task("run_saved_search_alerts")
def task_run_saved_search_alerts() -> dict:
    """Run discovery for every saved search marked as an alert."""
    ran = 0
    with session_scope() as session:
        alerts = list(
            session.execute(select(SavedSearch).where(SavedSearch.is_alert.is_(True))).scalars()
        )

    for alert in alerts:
        filters = alert.filters or {}
        queries = [*(filters.get("roles") or []), *(filters.get("skills") or [])][:5]
        try:
            task_discover_jobs(
                user_id=str(alert.user_id),
                queries=queries or None,
                locations=filters.get("locations") or None,
                score_matches=True,
                use_llm=False,
            )
            ran += 1
        except Exception:  # noqa: BLE001
            log.exception("saved_search_alert_failed", saved_search_id=str(alert.id))

        with session_scope() as session:
            refreshed = session.get(SavedSearch, alert.id)
            if refreshed is not None:
                refreshed.last_run_at = datetime.now(UTC)

    return {"alerts_run": ran}


@register_task("expire_stale_jobs")
def task_expire_stale_jobs(days: int = 60) -> dict:
    """Deactivate postings that are past their closing date or very old."""
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=days)
    expired = 0

    with session_scope() as session:
        stale = session.execute(
            select(Job).where(
                Job.is_active.is_(True),
                Job.duplicate_of_id.is_(None),
            )
        ).scalars()

        for job in stale:
            closed = job.closing_date is not None and job.closing_date < now
            reference = job.posting_date or job.created_at
            if reference is not None and reference.tzinfo is None:
                reference = reference.replace(tzinfo=UTC)
            old = reference is not None and reference < cutoff
            if closed or old:
                job.is_active = False
                expired += 1

    log.info("stale_jobs_expired", count=expired)
    return {"expired": expired}


# ---------------------------------------------------------------------------
# Convenience: discover ALL India with every enabled source
# ---------------------------------------------------------------------------

#: Broad queries that catch AI/SDE postings across companies regardless of
#: title wording — used when the user's profile has no target roles set.
_INDIA_QUERIES = [
    "software engineer",
    "machine learning engineer",
    "data scientist",
    "backend engineer",
    "AI engineer",
    "generative AI",
    "data engineer",
    "MLOps",
    "full stack engineer",
    "python developer",
]

#: All cities passed as location filters — sources that support city-level
#: filtering (Adzuna, SmartRecruiters) will narrow results; others ignore it.
_INDIA_LOCATIONS = [
    "Bangalore",
    "Pune",
    "Hyderabad",
    "Mumbai",
    "Delhi",
    "Noida",
    "Gurgaon",
    "Chennai",
    "Kolkata",
    "Ahmedabad",
    "Kochi",
    "Jaipur",
    "Indore",
    "Chandigarh",
    "India",
]


@register_task("discover_all_india")
def task_discover_all_india(
    user_id: str | None = None,
    max_per_source: int | None = None,
) -> dict:
    """Run a comprehensive pan-India discovery pass across every enabled source.

    This fires all connectors (Workday, Greenhouse, Lever, Ashby,
    SmartRecruiters, Adzuna, + open aggregators) with a broad query set
    and a full city list.  Suitable for a nightly cron or a manual
    "Find all India jobs" button.
    """
    return task_discover_jobs(
        user_id=user_id,
        queries=_INDIA_QUERIES,
        locations=_INDIA_LOCATIONS,
        max_per_source=max_per_source,
        score_matches=True,
        use_llm=False,  # keep it fast; LLM is not needed for discovery
    )

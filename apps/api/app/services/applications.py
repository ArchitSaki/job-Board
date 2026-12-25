"""Application lifecycle: status transitions, timeline events and reminders.

Status changes are funnelled through :func:`change_status` so that the event
timeline, response timestamps and follow-up reminders can never drift out of
sync with the application row.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.application import Application, ApplicationEvent, Interview, Reminder
from app.models.enums import (
    INTERVIEW_STAGE_STATUSES,
    RESPONDED_STATUSES,
    TERMINAL_STATUSES,
    ApplicationEventType,
    ApplicationStatus,
    InterviewType,
    ReminderStatus,
    ReminderType,
)
from app.models.job import Job, JobMatch

log = get_logger(__name__)

#: Days after applying before a follow-up reminder is suggested.
FOLLOW_UP_DAYS = 7

#: Allowed transitions. Kept permissive — the user is the source of truth about
#: their own process — but backwards moves out of terminal states are blocked
#: unless explicitly reopened.
_TERMINAL = set(TERMINAL_STATUSES)

_EVENT_FOR_STATUS: dict[ApplicationStatus, ApplicationEventType] = {
    ApplicationStatus.APPLIED: ApplicationEventType.STATUS_CHANGED,
    ApplicationStatus.OA: ApplicationEventType.OA_RECEIVED,
    ApplicationStatus.INTERVIEW: ApplicationEventType.INTERVIEW_SCHEDULED,
    ApplicationStatus.TECHNICAL_INTERVIEW: ApplicationEventType.INTERVIEW_SCHEDULED,
    ApplicationStatus.HR_INTERVIEW: ApplicationEventType.INTERVIEW_SCHEDULED,
    ApplicationStatus.OFFER: ApplicationEventType.OFFER_RECEIVED,
    ApplicationStatus.REJECTED: ApplicationEventType.REJECTED,
}

_INTERVIEW_TYPE_FOR_STATUS: dict[ApplicationStatus, InterviewType] = {
    ApplicationStatus.TECHNICAL_INTERVIEW: InterviewType.TECHNICAL,
    ApplicationStatus.HR_INTERVIEW: InterviewType.HR,
    ApplicationStatus.INTERVIEW: InterviewType.TECHNICAL,
}


class TransitionError(ValueError):
    """Raised for an invalid application status transition."""


def can_transition(current: ApplicationStatus, target: ApplicationStatus) -> bool:
    if current == target:
        return True
    if current in _TERMINAL and target not in _TERMINAL:
        # Reopening is allowed only back into the active pipeline.
        return target in (
            ApplicationStatus.SAVED,
            ApplicationStatus.SHORTLISTED,
            ApplicationStatus.APPLIED,
            ApplicationStatus.ON_HOLD,
        )
    return True


def record_event(
    session: Session,
    application: Application,
    *,
    event_type: ApplicationEventType,
    title: str = "",
    body: str = "",
    from_status: str = "",
    to_status: str = "",
    payload: dict | None = None,
    occurred_at: datetime | None = None,
) -> ApplicationEvent:
    event = ApplicationEvent(
        application_id=application.id,
        user_id=application.user_id,
        event_type=event_type.value,
        from_status=from_status,
        to_status=to_status,
        title=title[:300],
        body=body,
        payload=payload or {},
        occurred_at=occurred_at or datetime.now(UTC),
    )
    session.add(event)
    return event


def _clear_pending_reminders(
    session: Session, application: Application, kind: ReminderType
) -> None:
    reminders = session.execute(
        select(Reminder).where(
            Reminder.application_id == application.id,
            Reminder.reminder_type == kind.value,
            Reminder.status == ReminderStatus.PENDING.value,
        )
    ).scalars()
    for reminder in reminders:
        reminder.status = ReminderStatus.DISMISSED.value


def schedule_follow_up(
    session: Session, application: Application, job: Job | None = None
) -> Reminder | None:
    """Create a follow-up reminder a week after applying, if none is pending."""
    existing = session.execute(
        select(Reminder).where(
            Reminder.application_id == application.id,
            Reminder.reminder_type == ReminderType.APPLICATION_FOLLOW_UP.value,
            Reminder.status == ReminderStatus.PENDING.value,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    label = f"{job.title} at {job.company}" if job else "your application"
    reminder = Reminder(
        user_id=application.user_id,
        application_id=application.id,
        reminder_type=ReminderType.APPLICATION_FOLLOW_UP.value,
        title=f"Follow up on {label}",
        notes="No response yet — consider a polite follow-up or a referral.",
        due_at=(application.applied_at or datetime.now(UTC)) + timedelta(days=FOLLOW_UP_DAYS),
    )
    session.add(reminder)
    return reminder


def change_status(
    session: Session,
    application: Application,
    target: ApplicationStatus,
    *,
    note: str = "",
    occurred_at: datetime | None = None,
) -> Application:
    """Move an application to a new status and keep all derived state consistent."""
    current = ApplicationStatus(application.status)
    if not can_transition(current, target):
        raise TransitionError(f"Cannot move an application from {current.value} to {target.value}.")

    if current == target:
        return application

    now = occurred_at or datetime.now(UTC)
    application.status = target.value

    if target == ApplicationStatus.APPLIED and application.applied_at is None:
        application.applied_at = now

    # The first status proving the employer replied fixes the response time.
    if target in RESPONDED_STATUSES and application.first_response_at is None:
        application.first_response_at = now

    if target in _TERMINAL:
        application.closed_at = now
        _clear_pending_reminders(session, application, ReminderType.APPLICATION_FOLLOW_UP)
    else:
        application.closed_at = None

    record_event(
        session,
        application,
        event_type=_EVENT_FOR_STATUS.get(target, ApplicationEventType.STATUS_CHANGED),
        title=(
            f"{current.value.replace('_', ' ').title()}"
            f" → {target.value.replace('_', ' ').title()}"
        ),
        body=note,
        from_status=current.value,
        to_status=target.value,
        occurred_at=now,
    )

    job = session.get(Job, application.job_id)

    if target == ApplicationStatus.APPLIED:
        schedule_follow_up(session, application, job)
        application.next_action = "Wait for a response"
        application.next_action_date = now + timedelta(days=FOLLOW_UP_DAYS)

    if target in INTERVIEW_STAGE_STATUSES and target != ApplicationStatus.OFFER:
        _ensure_interview_record(session, application, target, job)

    if target == ApplicationStatus.OA:
        application.next_action = "Complete the online assessment"

    session.flush()
    log.info(
        "application_status_changed",
        application_id=str(application.id),
        from_status=current.value,
        to_status=target.value,
    )
    return application


def _ensure_interview_record(
    session: Session,
    application: Application,
    status: ApplicationStatus,
    job: Job | None,
) -> Interview:
    """Create a placeholder interview row so the user can fill in the details."""
    interview_type = _INTERVIEW_TYPE_FOR_STATUS.get(status, InterviewType.TECHNICAL)
    existing = session.execute(
        select(Interview).where(
            Interview.application_id == application.id,
            Interview.interview_type == interview_type.value,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    round_number = (
        session.query(Interview).filter(Interview.application_id == application.id).count() + 1
    )
    interview = Interview(
        user_id=application.user_id,
        application_id=application.id,
        company=job.company if job else "",
        role=job.title if job else "",
        interview_type=interview_type.value,
        round_number=round_number,
    )
    session.add(interview)
    return interview


def create_application(
    session: Session,
    user_id: uuid.UUID,
    job: Job,
    *,
    status: ApplicationStatus = ApplicationStatus.SAVED,
    **fields: object,
) -> Application:
    """Create (or return) the application record for a job."""
    existing = session.execute(
        select(Application).where(Application.user_id == user_id, Application.job_id == job.id)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    match = session.execute(
        select(JobMatch).where(JobMatch.user_id == user_id, JobMatch.job_id == job.id)
    ).scalar_one_or_none()

    application = Application(
        user_id=user_id,
        job_id=job.id,
        status=ApplicationStatus.SAVED.value,
        application_url=str(
            fields.pop("application_url", "") or job.application_url or job.source_url
        ),
        source=str(fields.pop("source", "") or job.source),
        match_score_at_apply=match.match_score if match else None,
        **fields,
    )
    session.add(application)
    session.flush()

    record_event(
        session,
        application,
        event_type=ApplicationEventType.STATUS_CHANGED,
        title="Application created",
        to_status=ApplicationStatus.SAVED.value,
    )

    if status != ApplicationStatus.SAVED:
        change_status(session, application, status)

    return application


def mark_applied(
    session: Session,
    application: Application,
    *,
    applied_at: datetime | None = None,
    resume_version_id: uuid.UUID | None = None,
    application_url: str = "",
    notes: str = "",
) -> Application:
    """Record that the **user** submitted this application themselves.

    JobPilot never submits applications. This is purely a bookkeeping action
    that the user triggers after applying on the employer's site.
    """
    if resume_version_id is not None:
        application.resume_version_id = resume_version_id
    if application_url:
        application.application_url = application_url
    if notes:
        application.notes = f"{application.notes}\n{notes}".strip()

    application.applied_at = applied_at or datetime.now(UTC)
    return change_status(
        session,
        application,
        ApplicationStatus.APPLIED,
        note=notes or "Marked as applied by the user.",
        occurred_at=application.applied_at,
    )


def reorder_board(
    session: Session, user_id: uuid.UUID, status: ApplicationStatus, ordered_ids: list[uuid.UUID]
) -> None:
    """Persist Kanban card ordering within a lane."""
    applications = {
        application.id: application
        for application in session.execute(
            select(Application).where(
                Application.user_id == user_id, Application.id.in_(ordered_ids)
            )
        ).scalars()
    }
    for position, application_id in enumerate(ordered_ids):
        application = applications.get(application_id)
        if application is not None:
            application.board_position = position
            application.status = status.value
    session.flush()


def applications_needing_follow_up(
    session: Session, user_id: uuid.UUID, *, days: int = FOLLOW_UP_DAYS
) -> list[Application]:
    """Applied applications with no employer response after ``days``."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    return list(
        session.execute(
            select(Application)
            .where(
                Application.user_id == user_id,
                Application.status == ApplicationStatus.APPLIED.value,
                Application.applied_at.is_not(None),
                Application.applied_at <= cutoff,
                Application.first_response_at.is_(None),
            )
            .order_by(Application.applied_at.asc())
        ).scalars()
    )

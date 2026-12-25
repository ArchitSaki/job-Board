"""Application tracking: pipeline, kanban board, events, interviews, reminders."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, DbSession
from app.core.errors import NotFoundError, ValidationError
from app.models.application import Application, Interview, Reminder
from app.models.enums import (
    PIPELINE_STATUSES,
    TERMINAL_STATUSES,
    ApplicationEventType,
    ApplicationStatus,
    ReminderStatus,
)
from app.models.job import Job
from app.schemas.application import (
    ApplicationCreate,
    ApplicationDetail,
    ApplicationEventCreate,
    ApplicationEventOut,
    ApplicationOut,
    ApplicationUpdate,
    InterviewCreate,
    InterviewOut,
    InterviewUpdate,
    KanbanBoard,
    KanbanColumn,
    MarkAppliedRequest,
    ReminderCreate,
    ReminderOut,
    ReminderUpdate,
    TodayActions,
)
from app.schemas.common import MessageResponse, Page
from app.schemas.job import JobSummary
from app.services.applications import (
    TransitionError,
    applications_needing_follow_up,
    change_status,
    create_application,
    mark_applied,
    record_event,
    reorder_board,
)
from app.services.observability import record_audit

router = APIRouter(tags=["applications"])


def _get_application(
    session: Session, application_id: uuid.UUID, user_id: uuid.UUID
) -> Application:
    application = session.get(Application, application_id)
    if application is None or application.user_id != user_id:
        raise NotFoundError("Application not found.")
    return application


def _to_out(session: Session, application: Application) -> ApplicationOut:
    out = ApplicationOut.model_validate(application)
    job = session.get(Job, application.job_id)
    if job is not None:
        out.job = JobSummary.model_validate(job)
    return out


# ------------------------------------------------------------- applications
@router.get("/applications", response_model=Page[ApplicationOut])
def list_applications(
    session: DbSession,
    user: CurrentUser,
    status_filter: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
) -> Page[ApplicationOut]:
    statement = select(Application).where(Application.user_id == user.id)
    if status_filter:
        statement = statement.where(Application.status == status_filter)

    from sqlalchemy import func  # noqa: PLC0415

    total = session.execute(select(func.count()).select_from(statement.subquery())).scalar_one()

    rows = session.execute(
        statement.order_by(Application.updated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars()

    return Page(
        items=[_to_out(session, a) for a in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/applications", response_model=ApplicationOut, status_code=status.HTTP_201_CREATED)
def create(payload: ApplicationCreate, session: DbSession, user: CurrentUser) -> ApplicationOut:
    """Start tracking a job."""
    job = session.get(Job, payload.job_id)
    if job is None:
        raise NotFoundError("Job not found.")

    data = payload.model_dump(exclude={"job_id", "status"})
    application = create_application(session, user.id, job, status=payload.status, **data)
    session.commit()
    return _to_out(session, application)


@router.get("/applications/board", response_model=KanbanBoard)
def board(session: DbSession, user: CurrentUser) -> KanbanBoard:
    """Kanban view: pipeline lanes plus separate terminal lanes."""
    applications = list(
        session.execute(
            select(Application)
            .where(Application.user_id == user.id)
            .order_by(Application.board_position.asc(), Application.updated_at.desc())
        ).scalars()
    )

    grouped: dict[str, list[ApplicationOut]] = {}
    for application in applications:
        grouped.setdefault(application.status, []).append(_to_out(session, application))

    def column(value: ApplicationStatus) -> KanbanColumn:
        items = grouped.get(value.value, [])
        return KanbanColumn(
            status=value,
            label=value.value.replace("_", " ").title(),
            applications=items,
            count=len(items),
        )

    return KanbanBoard(
        columns=[column(s) for s in PIPELINE_STATUSES],
        terminal=[column(s) for s in TERMINAL_STATUSES],
        total=len(applications),
    )


@router.get("/applications/today", response_model=TodayActions)
def today(session: DbSession, user: CurrentUser) -> TodayActions:
    """The 'Today's actions' widget."""
    now = datetime.now(UTC)
    end_of_day = now.replace(hour=23, minute=59, second=59)
    week_ahead = now + timedelta(days=7)

    reminders = list(
        session.execute(
            select(Reminder)
            .where(
                Reminder.user_id == user.id,
                Reminder.status == ReminderStatus.PENDING.value,
                Reminder.due_at <= week_ahead,
            )
            .order_by(Reminder.due_at.asc())
        ).scalars()
    )

    overdue = [ReminderOut.model_validate(r) for r in reminders if r.due_at < now]
    due_today = [ReminderOut.model_validate(r) for r in reminders if now <= r.due_at <= end_of_day]
    upcoming = [ReminderOut.model_validate(r) for r in reminders if r.due_at > end_of_day]

    interviews = list(
        session.execute(
            select(Interview)
            .where(
                Interview.user_id == user.id,
                Interview.scheduled_at.is_not(None),
                Interview.scheduled_at >= now,
                Interview.scheduled_at <= week_ahead,
            )
            .order_by(Interview.scheduled_at.asc())
        ).scalars()
    )

    follow_ups = applications_needing_follow_up(session, user.id)

    summary: list[str] = []
    if follow_ups:
        summary.append(f"{len(follow_ups)} application(s) need follow-up")
    if overdue:
        summary.append(f"{len(overdue)} overdue reminder(s)")
    if due_today:
        summary.append(f"{len(due_today)} reminder(s) due today")
    if interviews:
        summary.append(f"{len(interviews)} interview(s) this week")
    if not summary:
        summary.append("Nothing needs your attention today")

    return TodayActions(
        overdue=overdue,
        due_today=due_today,
        upcoming=upcoming,
        interviews_this_week=[InterviewOut.model_validate(i) for i in interviews],
        applications_needing_follow_up=[_to_out(session, a) for a in follow_ups],
        summary=summary,
    )


@router.post("/applications/board/reorder", response_model=MessageResponse)
def reorder(payload: dict, session: DbSession, user: CurrentUser) -> MessageResponse:
    """Persist drag-and-drop ordering. Body: ``{status, application_ids: []}``."""
    try:
        target = ApplicationStatus(payload["status"])
        ids = [uuid.UUID(str(i)) for i in payload["application_ids"]]
    except (KeyError, ValueError) as exc:
        raise ValidationError("Body must be {status, application_ids: [...]}") from exc

    reorder_board(session, user.id, target, ids)
    session.commit()
    return MessageResponse(message="Board updated.")


@router.get("/applications/{application_id}", response_model=ApplicationDetail)
def get_application(
    application_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> ApplicationDetail:
    application = _get_application(session, application_id, user.id)
    detail = ApplicationDetail.model_validate(application)
    job = session.get(Job, application.job_id)
    if job is not None:
        detail.job = JobSummary.model_validate(job)
    detail.events = [ApplicationEventOut.model_validate(e) for e in application.events]
    detail.interviews = [InterviewOut.model_validate(i) for i in application.interviews]
    return detail


@router.patch("/applications/{application_id}", response_model=ApplicationOut)
def update_application(
    application_id: uuid.UUID,
    payload: ApplicationUpdate,
    session: DbSession,
    user: CurrentUser,
) -> ApplicationOut:
    application = _get_application(session, application_id, user.id)
    data = payload.model_dump(exclude_unset=True)
    new_status = data.pop("status", None)

    for field, value in data.items():
        setattr(application, field, value)

    if new_status is not None:
        try:
            change_status(session, application, ApplicationStatus(new_status))
        except TransitionError as exc:
            raise ValidationError(str(exc)) from exc

    session.commit()
    return _to_out(session, application)


@router.post("/applications/{application_id}/applied", response_model=ApplicationOut)
def mark_as_applied(
    application_id: uuid.UUID,
    payload: MarkAppliedRequest,
    session: DbSession,
    user: CurrentUser,
    request: Request,
) -> ApplicationOut:
    """Record that **you** submitted this application.

    JobPilot never submits applications on your behalf; this endpoint only
    records that you did it yourself.
    """
    if not payload.confirm:
        raise ValidationError(
            "Confirmation required. JobPilot does not submit applications for you — "
            "apply on the employer's site, then confirm here."
        )

    application = _get_application(session, application_id, user.id)
    mark_applied(
        session,
        application,
        applied_at=payload.applied_at,
        resume_version_id=payload.resume_version_id,
        application_url=payload.application_url,
        notes=payload.notes,
    )
    record_audit(
        session,
        user_id=user.id,
        action="application.mark_applied",
        entity_type="application",
        entity_id=str(application.id),
        human_confirmed=True,
        request_id=getattr(request.state, "request_id", ""),
    )
    session.commit()
    return _to_out(session, application)


@router.delete("/applications/{application_id}", response_model=MessageResponse)
def delete_application(
    application_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> MessageResponse:
    session.delete(_get_application(session, application_id, user.id))
    session.commit()
    return MessageResponse(message="Application removed.")


# -------------------------------------------------------------------- events
@router.get("/applications/{application_id}/events", response_model=list[ApplicationEventOut])
def list_events(
    application_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> list[ApplicationEventOut]:
    application = _get_application(session, application_id, user.id)
    return [ApplicationEventOut.model_validate(e) for e in application.events]


@router.post(
    "/applications/{application_id}/events",
    response_model=ApplicationEventOut,
    status_code=status.HTTP_201_CREATED,
)
def add_event(
    application_id: uuid.UUID,
    payload: ApplicationEventCreate,
    session: DbSession,
    user: CurrentUser,
) -> ApplicationEventOut:
    application = _get_application(session, application_id, user.id)
    event = record_event(
        session,
        application,
        event_type=payload.event_type,
        title=payload.title,
        body=payload.body,
        payload=payload.payload,
        occurred_at=payload.occurred_at,
    )
    session.commit()
    return ApplicationEventOut.model_validate(event)


@router.post("/applications/{application_id}/notes", response_model=ApplicationEventOut)
def add_note(
    application_id: uuid.UUID, payload: dict, session: DbSession, user: CurrentUser
) -> ApplicationEventOut:
    """Append a note to the timeline. Body: ``{"body": "..."}``."""
    application = _get_application(session, application_id, user.id)
    body = str(payload.get("body", "")).strip()
    if not body:
        raise ValidationError("Note body cannot be empty.")

    event = record_event(
        session,
        application,
        event_type=ApplicationEventType.NOTE_ADDED,
        title="Note",
        body=body,
    )
    application.notes = f"{application.notes}\n{body}".strip()
    session.commit()
    return ApplicationEventOut.model_validate(event)


# ---------------------------------------------------------------- interviews
@router.get("/interviews", response_model=list[InterviewOut])
def list_interviews(
    session: DbSession,
    user: CurrentUser,
    upcoming_only: bool = False,
) -> list[InterviewOut]:
    statement = select(Interview).where(Interview.user_id == user.id)
    if upcoming_only:
        statement = statement.where(
            Interview.scheduled_at.is_not(None), Interview.scheduled_at >= datetime.now(UTC)
        )
    interviews = session.execute(
        statement.order_by(Interview.scheduled_at.desc().nullslast())
    ).scalars()
    return [InterviewOut.model_validate(i) for i in interviews]


@router.post("/interviews", response_model=InterviewOut, status_code=status.HTTP_201_CREATED)
def create_interview(
    payload: InterviewCreate, session: DbSession, user: CurrentUser
) -> InterviewOut:
    if payload.application_id is not None:
        _get_application(session, payload.application_id, user.id)

    data = payload.model_dump()
    data["interview_type"] = str(data["interview_type"])
    data["result"] = str(data["result"])
    interview = Interview(user_id=user.id, **data)
    session.add(interview)
    session.commit()
    return InterviewOut.model_validate(interview)


@router.patch("/interviews/{interview_id}", response_model=InterviewOut)
def update_interview(
    interview_id: uuid.UUID,
    payload: InterviewUpdate,
    session: DbSession,
    user: CurrentUser,
) -> InterviewOut:
    interview = session.get(Interview, interview_id)
    if interview is None or interview.user_id != user.id:
        raise NotFoundError("Interview not found.")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(interview, field, str(value) if field in ("interview_type", "result") else value)

    session.commit()
    return InterviewOut.model_validate(interview)


@router.delete("/interviews/{interview_id}", response_model=MessageResponse)
def delete_interview(
    interview_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> MessageResponse:
    interview = session.get(Interview, interview_id)
    if interview is None or interview.user_id != user.id:
        raise NotFoundError("Interview not found.")
    session.delete(interview)
    session.commit()
    return MessageResponse(message="Interview removed.")


# ----------------------------------------------------------------- reminders
@router.get("/reminders", response_model=list[ReminderOut])
def list_reminders(
    session: DbSession,
    user: CurrentUser,
    include_done: bool = False,
) -> list[ReminderOut]:
    statement = select(Reminder).where(Reminder.user_id == user.id)
    if not include_done:
        statement = statement.where(Reminder.status == ReminderStatus.PENDING.value)
    reminders = session.execute(statement.order_by(Reminder.due_at.asc())).scalars()
    return [ReminderOut.model_validate(r) for r in reminders]


@router.post("/reminders", response_model=ReminderOut, status_code=status.HTTP_201_CREATED)
def create_reminder(payload: ReminderCreate, session: DbSession, user: CurrentUser) -> ReminderOut:
    if payload.application_id is not None:
        _get_application(session, payload.application_id, user.id)

    data = payload.model_dump()
    data["reminder_type"] = str(data["reminder_type"])
    reminder = Reminder(user_id=user.id, **data)
    session.add(reminder)
    session.commit()
    return ReminderOut.model_validate(reminder)


@router.patch("/reminders/{reminder_id}", response_model=ReminderOut)
def update_reminder(
    reminder_id: uuid.UUID,
    payload: ReminderUpdate,
    session: DbSession,
    user: CurrentUser,
) -> ReminderOut:
    reminder = session.get(Reminder, reminder_id)
    if reminder is None or reminder.user_id != user.id:
        raise NotFoundError("Reminder not found.")

    data = payload.model_dump(exclude_unset=True)
    if "status" in data:
        data["status"] = str(data["status"])
        if data["status"] == ReminderStatus.DONE.value:
            reminder.completed_at = datetime.now(UTC)
    if "reminder_type" in data:
        data["reminder_type"] = str(data["reminder_type"])

    for field, value in data.items():
        setattr(reminder, field, value)

    session.commit()
    return ReminderOut.model_validate(reminder)


@router.delete("/reminders/{reminder_id}", response_model=MessageResponse)
def delete_reminder(
    reminder_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> MessageResponse:
    reminder = session.get(Reminder, reminder_id)
    if reminder is None or reminder.user_id != user.id:
        raise NotFoundError("Reminder not found.")
    session.delete(reminder)
    session.commit()
    return MessageResponse(message="Reminder removed.")

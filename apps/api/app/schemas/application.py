"""Application tracking schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import (
    ApplicationEventType,
    ApplicationStatus,
    InterviewResult,
    InterviewType,
    NotificationType,
    ReminderStatus,
    ReminderType,
)
from app.schemas.common import ORMModel
from app.schemas.job import JobSummary


class ApplicationCreate(BaseModel):
    job_id: uuid.UUID
    status: ApplicationStatus = ApplicationStatus.SAVED
    resume_version_id: uuid.UUID | None = None
    application_url: str = Field(default="", max_length=1000)
    source: str = Field(default="", max_length=120)
    referral_name: str = Field(default="", max_length=200)
    referral_contact: str = Field(default="", max_length=300)
    notes: str = ""
    next_action: str = Field(default="", max_length=300)
    next_action_date: datetime | None = None


class ApplicationUpdate(BaseModel):
    status: ApplicationStatus | None = None
    resume_version_id: uuid.UUID | None = None
    cover_letter: str | None = None
    application_url: str | None = Field(default=None, max_length=1000)
    source: str | None = Field(default=None, max_length=120)
    referral_name: str | None = Field(default=None, max_length=200)
    referral_contact: str | None = Field(default=None, max_length=300)
    notes: str | None = None
    next_action: str | None = Field(default=None, max_length=300)
    next_action_date: datetime | None = None
    board_position: int | None = None
    applied_at: datetime | None = None


class MarkAppliedRequest(BaseModel):
    """Explicit human confirmation that the user submitted the application.

    The platform never submits applications itself.
    """

    confirm: bool = Field(description="Must be true; the user applied manually.")
    applied_at: datetime | None = None
    resume_version_id: uuid.UUID | None = None
    application_url: str = Field(default="", max_length=1000)
    notes: str = ""


class ApplicationEventCreate(BaseModel):
    event_type: ApplicationEventType = ApplicationEventType.OTHER
    title: str = Field(default="", max_length=300)
    body: str = ""
    occurred_at: datetime | None = None
    payload: dict = Field(default_factory=dict)


class ApplicationEventOut(ORMModel):
    id: uuid.UUID
    event_type: ApplicationEventType
    from_status: str = ""
    to_status: str = ""
    title: str = ""
    body: str = ""
    payload: dict = Field(default_factory=dict)
    occurred_at: datetime
    created_at: datetime


class ApplicationOut(ORMModel):
    id: uuid.UUID
    job_id: uuid.UUID
    resume_version_id: uuid.UUID | None = None
    status: ApplicationStatus
    board_position: int = 0
    applied_at: datetime | None = None
    first_response_at: datetime | None = None
    closed_at: datetime | None = None
    cover_letter: str = ""
    application_url: str = ""
    source: str = ""
    referral_name: str = ""
    referral_contact: str = ""
    notes: str = ""
    next_action: str = ""
    next_action_date: datetime | None = None
    match_score_at_apply: float | None = None
    created_at: datetime
    updated_at: datetime
    job: JobSummary | None = None


class ApplicationDetail(ApplicationOut):
    events: list[ApplicationEventOut] = Field(default_factory=list)
    interviews: list[InterviewOut] = Field(default_factory=list)


class KanbanColumn(BaseModel):
    status: ApplicationStatus
    label: str
    applications: list[ApplicationOut] = Field(default_factory=list)
    count: int = 0


class KanbanBoard(BaseModel):
    columns: list[KanbanColumn] = Field(default_factory=list)
    terminal: list[KanbanColumn] = Field(default_factory=list)
    total: int = 0


class InterviewCreate(BaseModel):
    application_id: uuid.UUID | None = None
    company: str = Field(default="", max_length=300)
    role: str = Field(default="", max_length=300)
    interview_type: InterviewType = InterviewType.TECHNICAL
    round_number: int = Field(default=1, ge=1, le=20)
    scheduled_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=0, le=1440)
    mode: str = Field(default="", max_length=40)
    interviewer: str = Field(default="", max_length=300)
    questions: list[dict] = Field(default_factory=list)
    feedback: str = ""
    preparation_notes: str = ""
    result: InterviewResult = InterviewResult.PENDING


class InterviewUpdate(BaseModel):
    company: str | None = None
    role: str | None = None
    interview_type: InterviewType | None = None
    round_number: int | None = Field(default=None, ge=1, le=20)
    scheduled_at: datetime | None = None
    duration_minutes: int | None = None
    mode: str | None = None
    interviewer: str | None = None
    questions: list[dict] | None = None
    feedback: str | None = None
    preparation_notes: str | None = None
    result: InterviewResult | None = None


class InterviewOut(ORMModel):
    id: uuid.UUID
    application_id: uuid.UUID | None = None
    company: str = ""
    role: str = ""
    interview_type: InterviewType
    round_number: int = 1
    scheduled_at: datetime | None = None
    duration_minutes: int | None = None
    mode: str = ""
    interviewer: str = ""
    questions: list[dict] = Field(default_factory=list)
    feedback: str = ""
    preparation_notes: str = ""
    result: InterviewResult
    created_at: datetime


class ReminderCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    due_at: datetime
    reminder_type: ReminderType = ReminderType.CUSTOM
    application_id: uuid.UUID | None = None
    interview_id: uuid.UUID | None = None
    notes: str = ""


class ReminderUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    due_at: datetime | None = None
    reminder_type: ReminderType | None = None
    notes: str | None = None
    status: ReminderStatus | None = None


class ReminderOut(ORMModel):
    id: uuid.UUID
    application_id: uuid.UUID | None = None
    interview_id: uuid.UUID | None = None
    reminder_type: ReminderType
    title: str
    notes: str = ""
    due_at: datetime
    status: ReminderStatus
    completed_at: datetime | None = None
    created_at: datetime


class TodayActions(BaseModel):
    """The 'Today's actions' widget."""

    overdue: list[ReminderOut] = Field(default_factory=list)
    due_today: list[ReminderOut] = Field(default_factory=list)
    upcoming: list[ReminderOut] = Field(default_factory=list)
    interviews_this_week: list[InterviewOut] = Field(default_factory=list)
    applications_needing_follow_up: list[ApplicationOut] = Field(default_factory=list)
    summary: list[str] = Field(default_factory=list)


class NotificationOut(ORMModel):
    id: uuid.UUID
    notification_type: NotificationType
    title: str
    body: str = ""
    link: str = ""
    payload: dict = Field(default_factory=dict)
    is_read: bool = False
    created_at: datetime


ApplicationDetail.model_rebuild()

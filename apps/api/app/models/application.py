"""Application tracking: applications, events, interviews, reminders, notifications."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin
from app.db.types import GUID, JSONBType, UTCDateTime
from app.models.enums import (
    ApplicationEventType,
    ApplicationStatus,
    InterviewResult,
    InterviewType,
    NotificationType,
    ReminderStatus,
    ReminderType,
)

if TYPE_CHECKING:
    from app.models.job import Job


class Application(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "applications"
    __table_args__ = (
        Index("ix_applications_user_status", "user_id", "status"),
        Index("ix_applications_user_job", "user_id", "job_id", unique=True),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    resume_version_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("resume_versions.id", ondelete="SET NULL")
    )

    status: Mapped[str] = mapped_column(
        String(30), default=ApplicationStatus.SAVED.value, nullable=False, index=True
    )
    #: Board column ordering within a status lane.
    board_position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    applied_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    first_response_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    cover_letter: Mapped[str] = mapped_column(Text, default="", nullable=False)
    application_url: Mapped[str] = mapped_column(String(1000), default="", nullable=False)
    source: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    referral_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    referral_contact: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)

    next_action: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    next_action_date: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)

    #: Snapshot of the match score at application time, so analytics stay stable
    #: even if the job is later re-scored.
    match_score_at_apply: Mapped[float | None] = mapped_column(Float)

    job: Mapped[Job] = relationship(back_populates="applications")
    events: Mapped[list[ApplicationEvent]] = relationship(
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="ApplicationEvent.occurred_at",
    )
    interviews: Mapped[list[Interview]] = relationship(
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="Interview.scheduled_at",
    )


class ApplicationEvent(UUIDMixin, TimestampMixin, Base):
    """Append-only timeline for an application."""

    __tablename__ = "application_events"

    application_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(
        String(40), default=ApplicationEventType.OTHER.value, nullable=False
    )
    from_status: Mapped[str] = mapped_column(String(30), default="", nullable=False)
    to_status: Mapped[str] = mapped_column(String(30), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    payload: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)

    application: Mapped[Application] = relationship(back_populates="events")


class Interview(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "interviews"

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    #: Denormalised so an interview can exist without a tracked application.
    company: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    role: Mapped[str] = mapped_column(String(300), default="", nullable=False)

    interview_type: Mapped[str] = mapped_column(
        String(30), default=InterviewType.TECHNICAL.value, nullable=False
    )
    round_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    duration_minutes: Mapped[int | None] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    interviewer: Mapped[str] = mapped_column(String(300), default="", nullable=False)

    #: [{"question": ..., "topic": ..., "answered_well": bool}]
    questions: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    feedback: Mapped[str] = mapped_column(Text, default="", nullable=False)
    preparation_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    result: Mapped[str] = mapped_column(
        String(20), default=InterviewResult.PENDING.value, nullable=False
    )

    application: Mapped[Application | None] = relationship(back_populates="interviews")


class Reminder(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "reminders"
    __table_args__ = (Index("ix_reminders_user_due", "user_id", "due_at", "status"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    interview_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("interviews.id", ondelete="CASCADE")
    )
    reminder_type: Mapped[str] = mapped_column(
        String(40), default=ReminderType.CUSTOM.value, nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    due_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(20), default=ReminderStatus.PENDING.value, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class Notification(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "notifications"

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    notification_type: Mapped[str] = mapped_column(
        String(40), default=NotificationType.SYSTEM.value, nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    link: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    payload: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

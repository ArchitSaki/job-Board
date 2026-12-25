"""Master resume and per-job tailored versions."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.config import settings
from app.db.base import Base, TimestampMixin, UUIDMixin
from app.db.types import GUID, Embedding, JSONBType, UTCDateTime
from app.models.enums import ResumeVersionStatus


class Resume(UUIDMixin, TimestampMixin, Base):
    """The master resume — one per user (additional ones allowed for variants)."""

    __tablename__ = "resumes"

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), default="Master Resume", nullable=False)
    is_master: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    #: Structured resume document (see `schemas.resume.ResumeDocument`).
    content: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)
    #: Flattened plain text, used for ATS analysis and embeddings.
    plain_text: Mapped[str] = mapped_column(Text, default="", nullable=False)

    source_filename: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    source_file_path: Mapped[str] = mapped_column(String(1000), default="", nullable=False)
    embedding: Mapped[list | None] = mapped_column(Embedding(settings.embedding_dimensions))

    versions: Mapped[list[ResumeVersion]] = relationship(
        back_populates="resume", cascade="all, delete-orphan", order_by="ResumeVersion.created_at"
    )


class ResumeVersion(UUIDMixin, TimestampMixin, Base):
    """A tailored resume generated for one job, with provenance and ATS results."""

    __tablename__ = "resume_versions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    resume_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )

    label: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default=ResumeVersionStatus.DRAFT.value, nullable=False, index=True
    )

    content: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)
    plain_text: Mapped[str] = mapped_column(Text, default="", nullable=False)

    #: [{"text": ..., "source_type": "experience", "source_id": "...", "verified": true}, ...]
    provenance: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    #: Claims the provenance guard removed because they were untraceable.
    rejected_claims: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    #: Summary of what the tailoring changed vs. the master resume.
    changes: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)

    ats_score: Mapped[float | None] = mapped_column(Float)
    ats_report: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)

    generator: Mapped[str] = mapped_column(String(20), default="heuristic", nullable=False)
    model: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(20), default="v1", nullable=False)

    #: Human-in-the-loop gate: nothing is exportable until the user approves.
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    exported_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    export_paths: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)

    resume: Mapped[Resume] = relationship(back_populates="versions")

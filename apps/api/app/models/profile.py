"""Candidate profile — the single source of truth for every resume claim.

Nothing may appear in a generated resume unless it can be traced back to a row in
one of these tables. See :mod:`app.services.provenance`.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Date, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin
from app.db.types import GUID, JSONBType
from app.models.enums import EmploymentType, ProficiencyLevel, RemoteType, SkillCategory

if TYPE_CHECKING:
    from app.models.user import User


class CandidateProfile(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "candidate_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )

    # Personal
    full_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    email: Mapped[str] = mapped_column(String(320), default="", nullable=False)
    phone: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    linkedin_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    github_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    portfolio_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    location: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    country: Mapped[str] = mapped_column(String(100), default="India", nullable=False)
    headline: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)

    #: Total professional experience in years, derived from `experiences` but
    #: overridable by the candidate.
    years_of_experience: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    user: Mapped[User] = relationship(back_populates="profile")
    educations: Mapped[list[Education]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", order_by="Education.sort_order"
    )
    experiences: Mapped[list[Experience]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", order_by="Experience.sort_order"
    )
    skills: Mapped[list[Skill]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", order_by="Skill.name"
    )
    projects: Mapped[list[Project]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", order_by="Project.sort_order"
    )
    certifications: Mapped[list[Certification]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", order_by="Certification.sort_order"
    )
    achievements: Mapped[list[Achievement]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", order_by="Achievement.sort_order"
    )
    preference: Mapped[Preference | None] = relationship(
        back_populates="profile", cascade="all, delete-orphan", uselist=False
    )


class _ProfileChild(UUIDMixin, TimestampMixin):
    """Shared id/timestamp/ordering columns for profile sub-records."""

    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Education(_ProfileChild, Base):
    __tablename__ = "education"

    profile_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    degree: Mapped[str] = mapped_column(String(200), nullable=False)
    branch: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    college: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    university: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    graduation_year: Mapped[int | None] = mapped_column(Integer)
    start_year: Mapped[int | None] = mapped_column(Integer)
    cgpa: Mapped[float | None] = mapped_column(Float)
    cgpa_scale: Mapped[float] = mapped_column(Float, default=10.0, nullable=False)
    percentage: Mapped[float | None] = mapped_column(Float)
    location: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    coursework: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)

    profile: Mapped[CandidateProfile] = relationship(back_populates="educations")


class Experience(_ProfileChild, Base):
    __tablename__ = "experiences"

    profile_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    company: Mapped[str] = mapped_column(String(300), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    location: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    employment_type: Mapped[str] = mapped_column(
        String(30), default=EmploymentType.INTERNSHIP.value, nullable=False
    )
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    is_current: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    #: Verified, candidate-confirmed statements. The AI may rewrite the wording of
    #: these but may never introduce a new one.
    responsibilities: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    achievements: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    technologies: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)

    profile: Mapped[CandidateProfile] = relationship(back_populates="experiences")


class Skill(_ProfileChild, Base):
    __tablename__ = "skills"
    __table_args__ = (UniqueConstraint("profile_id", "name", name="uq_skill_profile_name"),)

    profile_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    #: Lowercased, punctuation-stripped form used for deterministic matching.
    normalized_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    category: Mapped[str] = mapped_column(
        String(40), default=SkillCategory.OTHER.value, nullable=False
    )
    proficiency: Mapped[str] = mapped_column(
        String(20), default=ProficiencyLevel.INTERMEDIATE.value, nullable=False
    )
    years: Mapped[float | None] = mapped_column(Float)
    #: False for skills the candidate is learning; excluded from resume claims.
    is_verified: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    profile: Mapped[CandidateProfile] = relationship(back_populates="skills")


class Project(_ProfileChild, Base):
    __tablename__ = "projects"

    profile_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    architecture: Mapped[str] = mapped_column(Text, default="", nullable=False)
    technologies: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    responsibilities: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    outcomes: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    github_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    demo_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)

    profile: Mapped[CandidateProfile] = relationship(back_populates="projects")


class Certification(_ProfileChild, Base):
    __tablename__ = "certifications"

    profile_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    issuer: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    issue_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    credential_id: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    url: Mapped[str] = mapped_column(String(500), default="", nullable=False)

    profile: Mapped[CandidateProfile] = relationship(back_populates="certifications")


class Achievement(_ProfileChild, Base):
    __tablename__ = "achievements"

    profile_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: coding | hackathon | academic | award
    category: Mapped[str] = mapped_column(String(40), default="award", nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    date_awarded: Mapped[date | None] = mapped_column(Date)
    url: Mapped[str] = mapped_column(String(500), default="", nullable=False)

    profile: Mapped[CandidateProfile] = relationship(back_populates="achievements")


class Preference(UUIDMixin, TimestampMixin, Base):
    """Job-search preferences. Drives discovery queries, filtering and scoring."""

    __tablename__ = "preferences"

    profile_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("candidate_profiles.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    target_roles: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    locations: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    remote_preference: Mapped[str] = mapped_column(
        String(20), default=RemoteType.UNKNOWN.value, nullable=False
    )
    #: Annual gross in `salary_currency`.
    min_salary: Mapped[int | None] = mapped_column(Integer)
    salary_currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    #: Reject postings demanding more than this many years of experience.
    max_experience_years: Mapped[float] = mapped_column(Float, default=2.0, nullable=False)
    employment_types: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    company_sizes: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    industries: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    excluded_companies: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)
    graduation_year: Mapped[int | None] = mapped_column(Integer)
    #: Per-component weights for the matching engine (see MatchWeights).
    match_weights: Mapped[dict] = mapped_column(JSONBType, default=dict, nullable=False)
    #: Source slugs the user has switched off.
    disabled_sources: Mapped[list] = mapped_column(JSONBType, default=list, nullable=False)

    profile: Mapped[CandidateProfile] = relationship(back_populates="preference")

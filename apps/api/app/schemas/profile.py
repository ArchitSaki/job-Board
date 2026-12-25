"""Candidate profile schemas."""

from __future__ import annotations

import uuid
from datetime import date

from pydantic import BaseModel, Field, field_validator

from app.models.enums import EmploymentType, ProficiencyLevel, RemoteType, SkillCategory
from app.schemas.common import ORMModel


# --------------------------------------------------------------- education
class EducationBase(BaseModel):
    degree: str = Field(min_length=1, max_length=200)
    branch: str = Field(default="", max_length=200)
    college: str = Field(default="", max_length=300)
    university: str = Field(default="", max_length=300)
    graduation_year: int | None = Field(default=None, ge=1950, le=2100)
    start_year: int | None = Field(default=None, ge=1950, le=2100)
    cgpa: float | None = Field(default=None, ge=0, le=100)
    cgpa_scale: float = Field(default=10.0, gt=0, le=100)
    percentage: float | None = Field(default=None, ge=0, le=100)
    location: str = Field(default="", max_length=200)
    coursework: list[str] = Field(default_factory=list)
    sort_order: int = 0


class EducationCreate(EducationBase):
    pass


class EducationOut(EducationBase, ORMModel):
    id: uuid.UUID


# -------------------------------------------------------------- experience
class ExperienceBase(BaseModel):
    company: str = Field(min_length=1, max_length=300)
    title: str = Field(min_length=1, max_length=300)
    location: str = Field(default="", max_length=200)
    employment_type: EmploymentType = EmploymentType.INTERNSHIP
    start_date: date | None = None
    end_date: date | None = None
    is_current: bool = False
    responsibilities: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)
    sort_order: int = 0


class ExperienceCreate(ExperienceBase):
    pass


class ExperienceOut(ExperienceBase, ORMModel):
    id: uuid.UUID


# ------------------------------------------------------------------ skills
class SkillBase(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: SkillCategory = SkillCategory.OTHER
    proficiency: ProficiencyLevel = ProficiencyLevel.INTERMEDIATE
    years: float | None = Field(default=None, ge=0, le=60)
    is_verified: bool = True


class SkillCreate(SkillBase):
    pass


class SkillOut(SkillBase, ORMModel):
    id: uuid.UUID
    normalized_name: str


# ---------------------------------------------------------------- projects
class ProjectBase(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    description: str = ""
    architecture: str = ""
    technologies: list[str] = Field(default_factory=list)
    responsibilities: list[str] = Field(default_factory=list)
    outcomes: list[str] = Field(default_factory=list)
    github_url: str = Field(default="", max_length=500)
    demo_url: str = Field(default="", max_length=500)
    start_date: date | None = None
    end_date: date | None = None
    sort_order: int = 0


class ProjectCreate(ProjectBase):
    pass


class ProjectOut(ProjectBase, ORMModel):
    id: uuid.UUID


# ---------------------------------------------------------- certifications
class CertificationBase(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    issuer: str = Field(default="", max_length=300)
    issue_date: date | None = None
    expiry_date: date | None = None
    credential_id: str = Field(default="", max_length=200)
    url: str = Field(default="", max_length=500)
    sort_order: int = 0


class CertificationCreate(CertificationBase):
    pass


class CertificationOut(CertificationBase, ORMModel):
    id: uuid.UUID


# ------------------------------------------------------------ achievements
class AchievementBase(BaseModel):
    category: str = Field(default="award", max_length=40)
    title: str = Field(min_length=1, max_length=300)
    description: str = ""
    date_awarded: date | None = None
    url: str = Field(default="", max_length=500)
    sort_order: int = 0


class AchievementCreate(AchievementBase):
    pass


class AchievementOut(AchievementBase, ORMModel):
    id: uuid.UUID


# ------------------------------------------------------------- preferences
class PreferenceBase(BaseModel):
    target_roles: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    remote_preference: RemoteType = RemoteType.UNKNOWN
    min_salary: int | None = Field(default=None, ge=0)
    salary_currency: str = Field(default="INR", max_length=8)
    max_experience_years: float = Field(default=2.0, ge=0, le=60)
    employment_types: list[EmploymentType] = Field(default_factory=list)
    company_sizes: list[str] = Field(default_factory=list)
    industries: list[str] = Field(default_factory=list)
    excluded_companies: list[str] = Field(default_factory=list)
    graduation_year: int | None = Field(default=None, ge=1950, le=2100)
    match_weights: dict[str, float] = Field(default_factory=dict)
    disabled_sources: list[str] = Field(default_factory=list)

    @field_validator("min_salary", mode="before")
    @classmethod
    def _coerce_min_salary(cls, value: object) -> int | None:
        if value is None or value == "":
            return None
        try:
            return round(float(value))
        except (ValueError, TypeError):
            return None

    @field_validator("graduation_year", mode="before")
    @classmethod
    def _coerce_grad_year(cls, value: object) -> int | None:
        if value is None or value == "":
            return None
        try:
            val = int(value)
            if 0 < val < 100:
                return 2000 + val
            return val
        except (ValueError, TypeError):
            return None

    @field_validator("max_experience_years", mode="before")
    @classmethod
    def _coerce_exp(cls, value: object) -> float:
        if value is None or value == "":
            return 2.0
        try:
            return float(value)
        except (ValueError, TypeError):
            return 2.0


class PreferenceUpdate(PreferenceBase):
    pass


class PreferenceOut(PreferenceBase, ORMModel):
    id: uuid.UUID


# ----------------------------------------------------------------- profile
class ProfileBase(BaseModel):
    full_name: str = Field(default="", max_length=200)
    email: str = Field(default="", max_length=320)
    phone: str = Field(default="", max_length=40)
    linkedin_url: str = Field(default="", max_length=500)
    github_url: str = Field(default="", max_length=500)
    portfolio_url: str = Field(default="", max_length=500)
    location: str = Field(default="", max_length=200)
    country: str = Field(default="India", max_length=100)
    headline: str = Field(default="", max_length=300)
    summary: str = ""
    years_of_experience: float = Field(default=0.0, ge=0, le=60)


class ProfileUpdate(ProfileBase):
    """All fields optional-by-default via the base defaults; PUT semantics."""


class ProfileOut(ProfileBase, ORMModel):
    id: uuid.UUID
    educations: list[EducationOut] = Field(default_factory=list)
    experiences: list[ExperienceOut] = Field(default_factory=list)
    skills: list[SkillOut] = Field(default_factory=list)
    projects: list[ProjectOut] = Field(default_factory=list)
    certifications: list[CertificationOut] = Field(default_factory=list)
    achievements: list[AchievementOut] = Field(default_factory=list)
    preference: PreferenceOut | None = None


class ProfileCompleteness(BaseModel):
    """Drives the onboarding checklist in the UI."""

    score: int = Field(ge=0, le=100)
    missing: list[str] = Field(default_factory=list)
    ready_for_matching: bool = False
    ready_for_tailoring: bool = False

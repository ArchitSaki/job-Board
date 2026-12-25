"""Resume document schemas.

Every textual claim in a resume is a :class:`ResumeBullet` carrying provenance
back to a candidate-profile row. The provenance guard rejects anything whose
``source_type`` is ``unverified``.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import ProvenanceType, ResumeVersionStatus
from app.schemas.common import ORMModel


class ResumeBullet(BaseModel):
    text: str
    source_type: ProvenanceType = ProvenanceType.UNVERIFIED
    source_id: str = ""
    verified: bool = False
    #: 0..1 similarity to the source statement it was derived from.
    similarity: float = 0.0


class ResumeHeader(BaseModel):
    name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    linkedin_url: str = ""
    github_url: str = ""
    portfolio_url: str = ""


class ResumeSkillGroup(BaseModel):
    category: str
    skills: list[str] = Field(default_factory=list)


class ResumeExperienceItem(BaseModel):
    source_id: str = ""
    company: str
    title: str
    location: str = ""
    employment_type: str = ""
    start_date: str = ""
    end_date: str = ""
    is_current: bool = False
    bullets: list[ResumeBullet] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)


class ResumeProjectItem(BaseModel):
    source_id: str = ""
    name: str
    description: str = ""
    technologies: list[str] = Field(default_factory=list)
    bullets: list[ResumeBullet] = Field(default_factory=list)
    github_url: str = ""
    demo_url: str = ""


class ResumeEducationItem(BaseModel):
    source_id: str = ""
    degree: str
    branch: str = ""
    college: str = ""
    university: str = ""
    graduation_year: int | None = None
    cgpa: float | None = None
    cgpa_scale: float = 10.0
    location: str = ""


class ResumeCertificationItem(BaseModel):
    source_id: str = ""
    name: str
    issuer: str = ""
    issue_date: str = ""
    url: str = ""


class ResumeAchievementItem(BaseModel):
    source_id: str = ""
    title: str
    description: str = ""
    category: str = ""


class ResumeDocument(BaseModel):
    """The canonical structured resume used for rendering, ATS and export."""

    header: ResumeHeader = Field(default_factory=ResumeHeader)
    summary: ResumeBullet | None = None
    skill_groups: list[ResumeSkillGroup] = Field(default_factory=list)
    experiences: list[ResumeExperienceItem] = Field(default_factory=list)
    projects: list[ResumeProjectItem] = Field(default_factory=list)
    education: list[ResumeEducationItem] = Field(default_factory=list)
    certifications: list[ResumeCertificationItem] = Field(default_factory=list)
    achievements: list[ResumeAchievementItem] = Field(default_factory=list)
    #: Ordered list of section keys, controls render order.
    section_order: list[str] = Field(
        default_factory=lambda: [
            "summary",
            "skills",
            "experience",
            "projects",
            "education",
            "certifications",
            "achievements",
        ]
    )


class ResumeOut(ORMModel):
    id: uuid.UUID
    name: str
    is_master: bool
    content: dict
    plain_text: str = ""
    source_filename: str = ""
    created_at: datetime
    updated_at: datetime


class ResumeCreate(BaseModel):
    name: str = Field(default="Master Resume", max_length=200)
    #: When omitted, the resume is built from the candidate profile.
    content: ResumeDocument | None = None
    is_master: bool = True


class ResumeUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    content: ResumeDocument | None = None


class RejectedClaim(BaseModel):
    text: str
    reason: str
    section: str = ""
    closest_source: str = ""
    similarity: float = 0.0


class ProvenanceReport(BaseModel):
    total_claims: int = 0
    verified_claims: int = 0
    rejected_claims: list[RejectedClaim] = Field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        return not self.rejected_claims


class TailorRequest(BaseModel):
    job_id: uuid.UUID
    resume_id: uuid.UUID | None = None
    #: Regenerate even if a draft already exists for this job.
    force: bool = False
    #: Include projects section even when the JD is experience-heavy.
    include_projects: bool = True
    max_bullets_per_experience: int = Field(default=5, ge=1, le=12)


class ATSKeyword(BaseModel):
    keyword: str
    in_resume: bool
    occurrences: int = 0
    importance: float = 1.0
    #: required | preferred | contextual
    kind: str = "contextual"


class ATSIssue(BaseModel):
    severity: str  # info | warning | error
    code: str
    message: str
    suggestion: str = ""


class ATSReport(BaseModel):
    """Resume compatibility analysis.

    This is an *estimate* of how well a resume matches a job description on
    keyword, section and formatting signals. It is explicitly not a simulation
    of any specific employer's applicant tracking system.
    """

    overall_score: float = Field(ge=0, le=100)
    keyword_score: float = Field(default=0, ge=0, le=100)
    section_score: float = Field(default=0, ge=0, le=100)
    formatting_score: float = Field(default=0, ge=0, le=100)
    experience_relevance: float = Field(default=0, ge=0, le=100)
    skills_relevance: float = Field(default=0, ge=0, le=100)
    matched_keywords: list[ATSKeyword] = Field(default_factory=list)
    missing_keywords: list[ATSKeyword] = Field(default_factory=list)
    issues: list[ATSIssue] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    sections_present: list[str] = Field(default_factory=list)
    sections_missing: list[str] = Field(default_factory=list)
    word_count: int = 0
    disclaimer: str = (
        "This is a resume compatibility estimate based on keyword, section and "
        "formatting analysis. It does not reproduce any specific employer's ATS."
    )


class ATSAnalyzeRequest(BaseModel):
    job_id: uuid.UUID
    resume_id: uuid.UUID | None = None
    resume_version_id: uuid.UUID | None = None


class ResumeVersionOut(ORMModel):
    id: uuid.UUID
    resume_id: uuid.UUID
    job_id: uuid.UUID | None = None
    label: str = ""
    version_number: int = 1
    status: ResumeVersionStatus = ResumeVersionStatus.DRAFT
    content: dict
    plain_text: str = ""
    provenance: list[dict] = Field(default_factory=list)
    rejected_claims: list[dict] = Field(default_factory=list)
    changes: list[str] = Field(default_factory=list)
    ats_score: float | None = None
    ats_report: dict = Field(default_factory=dict)
    generator: str = "heuristic"
    model: str = ""
    prompt_version: str = "v1"
    approved_at: datetime | None = None
    exported_at: datetime | None = None
    export_paths: dict = Field(default_factory=dict)
    created_at: datetime


class ResumeVersionUpdate(BaseModel):
    label: str | None = None
    content: ResumeDocument | None = None


class ApproveVersionRequest(BaseModel):
    """Human-in-the-loop approval gate. ``confirm`` must be explicitly true."""

    confirm: bool = Field(description="Must be true; approval is never implicit.")


class ExportRequest(BaseModel):
    format: str = Field(default="pdf", pattern="^(pdf|docx|txt)$")

"""Domain enumerations shared by ORM models, Pydantic schemas and the frontend."""

from __future__ import annotations

from enum import StrEnum


class RemoteType(StrEnum):
    ONSITE = "ONSITE"
    HYBRID = "HYBRID"
    REMOTE = "REMOTE"
    UNKNOWN = "UNKNOWN"


class EmploymentType(StrEnum):
    FULL_TIME = "FULL_TIME"
    PART_TIME = "PART_TIME"
    INTERNSHIP = "INTERNSHIP"
    CONTRACT = "CONTRACT"
    TEMPORARY = "TEMPORARY"
    FRESHER = "FRESHER"
    UNKNOWN = "UNKNOWN"


class Seniority(StrEnum):
    INTERN = "INTERN"
    ENTRY = "ENTRY"
    MID = "MID"
    SENIOR = "SENIOR"
    LEAD = "LEAD"
    UNKNOWN = "UNKNOWN"


class SkillCategory(StrEnum):
    PROGRAMMING_LANGUAGE = "PROGRAMMING_LANGUAGE"
    FRAMEWORK = "FRAMEWORK"
    AI_ML = "AI_ML"
    DATABASE = "DATABASE"
    CLOUD = "CLOUD"
    DEVOPS = "DEVOPS"
    TOOL = "TOOL"
    SOFT_SKILL = "SOFT_SKILL"
    OTHER = "OTHER"


class ProficiencyLevel(StrEnum):
    BEGINNER = "BEGINNER"
    INTERMEDIATE = "INTERMEDIATE"
    ADVANCED = "ADVANCED"
    EXPERT = "EXPERT"


class Recommendation(StrEnum):
    STRONG_APPLY = "STRONG_APPLY"
    APPLY = "APPLY"
    MAYBE = "MAYBE"
    LOW_MATCH = "LOW_MATCH"
    NOT_ELIGIBLE = "NOT_ELIGIBLE"


class ApplicationStatus(StrEnum):
    SAVED = "SAVED"
    SHORTLISTED = "SHORTLISTED"
    RESUME_READY = "RESUME_READY"
    APPLIED = "APPLIED"
    OA = "OA"
    INTERVIEW = "INTERVIEW"
    TECHNICAL_INTERVIEW = "TECHNICAL_INTERVIEW"
    HR_INTERVIEW = "HR_INTERVIEW"
    OFFER = "OFFER"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"
    ON_HOLD = "ON_HOLD"


#: Statuses that represent an in-flight pipeline (shown on the Kanban board, in order).
PIPELINE_STATUSES: tuple[ApplicationStatus, ...] = (
    ApplicationStatus.SAVED,
    ApplicationStatus.SHORTLISTED,
    ApplicationStatus.RESUME_READY,
    ApplicationStatus.APPLIED,
    ApplicationStatus.OA,
    ApplicationStatus.INTERVIEW,
    ApplicationStatus.TECHNICAL_INTERVIEW,
    ApplicationStatus.HR_INTERVIEW,
    ApplicationStatus.OFFER,
)

#: Terminal statuses, displayed outside the pipeline.
TERMINAL_STATUSES: tuple[ApplicationStatus, ...] = (
    ApplicationStatus.REJECTED,
    ApplicationStatus.WITHDRAWN,
)

#: Statuses that prove the employer responded (used by analytics).
RESPONDED_STATUSES: frozenset[ApplicationStatus] = frozenset(
    {
        ApplicationStatus.OA,
        ApplicationStatus.INTERVIEW,
        ApplicationStatus.TECHNICAL_INTERVIEW,
        ApplicationStatus.HR_INTERVIEW,
        ApplicationStatus.OFFER,
        ApplicationStatus.REJECTED,
    }
)

#: Statuses that mean the candidate reached an interview stage.
INTERVIEW_STAGE_STATUSES: frozenset[ApplicationStatus] = frozenset(
    {
        ApplicationStatus.INTERVIEW,
        ApplicationStatus.TECHNICAL_INTERVIEW,
        ApplicationStatus.HR_INTERVIEW,
        ApplicationStatus.OFFER,
    }
)


class ApplicationEventType(StrEnum):
    STATUS_CHANGED = "STATUS_CHANGED"
    NOTE_ADDED = "NOTE_ADDED"
    RESUME_ATTACHED = "RESUME_ATTACHED"
    FOLLOW_UP_SENT = "FOLLOW_UP_SENT"
    INTERVIEW_SCHEDULED = "INTERVIEW_SCHEDULED"
    OA_RECEIVED = "OA_RECEIVED"
    OFFER_RECEIVED = "OFFER_RECEIVED"
    REJECTED = "REJECTED"
    OTHER = "OTHER"


class InterviewType(StrEnum):
    HR = "HR"
    TECHNICAL = "TECHNICAL"
    DSA = "DSA"
    SYSTEM_DESIGN = "SYSTEM_DESIGN"
    AI_ML = "AI_ML"
    MANAGERIAL = "MANAGERIAL"
    FINAL = "FINAL"


class InterviewResult(StrEnum):
    PENDING = "PENDING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    NO_SHOW = "NO_SHOW"


class ReminderType(StrEnum):
    APPLICATION_FOLLOW_UP = "APPLICATION_FOLLOW_UP"
    OA_DEADLINE = "OA_DEADLINE"
    INTERVIEW = "INTERVIEW"
    RECRUITER_FOLLOW_UP = "RECRUITER_FOLLOW_UP"
    REFERRAL_FOLLOW_UP = "REFERRAL_FOLLOW_UP"
    CUSTOM = "CUSTOM"


class ReminderStatus(StrEnum):
    PENDING = "PENDING"
    DONE = "DONE"
    DISMISSED = "DISMISSED"


class NotificationType(StrEnum):
    NEW_MATCHES = "NEW_MATCHES"
    REMINDER_DUE = "REMINDER_DUE"
    INGESTION_COMPLETE = "INGESTION_COMPLETE"
    RESUME_READY = "RESUME_READY"
    SYSTEM = "SYSTEM"


class ResumeVersionStatus(StrEnum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    EXPORTED = "EXPORTED"
    ARCHIVED = "ARCHIVED"


class AgentRunStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class ProvenanceType(StrEnum):
    EXPERIENCE = "experience"
    PROJECT = "project"
    SKILL = "skill"
    EDUCATION = "education"
    CERTIFICATION = "certification"
    ACHIEVEMENT = "achievement"
    PROFILE = "profile"
    UNVERIFIED = "unverified"

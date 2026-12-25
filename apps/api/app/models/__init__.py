"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from app.db.base import Base
from app.models.application import (
    Application,
    ApplicationEvent,
    Interview,
    Notification,
    Reminder,
)
from app.models.job import (
    IngestionRun,
    Job,
    JobAnalysis,
    JobDuplicateGroup,
    JobMatch,
    JobSource,
    SavedJob,
    SavedSearch,
)
from app.models.observability import AgentRun, AIUsage, AuditLog
from app.models.profile import (
    Achievement,
    CandidateProfile,
    Certification,
    Education,
    Experience,
    Preference,
    Project,
    Skill,
)
from app.models.resume import Resume, ResumeVersion
from app.models.user import User

__all__ = [
    "Achievement",
    "AgentRun",
    "AIUsage",
    "Application",
    "ApplicationEvent",
    "AuditLog",
    "Base",
    "CandidateProfile",
    "Certification",
    "Education",
    "Experience",
    "IngestionRun",
    "Interview",
    "Job",
    "JobAnalysis",
    "JobDuplicateGroup",
    "JobMatch",
    "JobSource",
    "Notification",
    "Preference",
    "Project",
    "Reminder",
    "Resume",
    "ResumeVersion",
    "SavedJob",
    "SavedSearch",
    "Skill",
    "User",
]

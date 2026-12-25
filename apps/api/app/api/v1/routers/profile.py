"""Candidate profile CRUD — the source of truth for every resume claim.

Profile writes are the human-in-the-loop boundary for candidate facts: they only
ever happen through these explicit endpoints, never as a side effect of an AI
operation.
"""

from __future__ import annotations

import uuid
from typing import Any, TypeVar

from fastapi import APIRouter, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import CurrentProfile, CurrentUser, DbSession
from app.core.errors import NotFoundError
from app.db.base import Base
from app.models.profile import (
    Achievement,
    Certification,
    Education,
    Experience,
    Preference,
    Project,
    Skill,
)
from app.schemas.common import MessageResponse
from app.schemas.profile import (
    AchievementCreate,
    AchievementOut,
    CertificationCreate,
    CertificationOut,
    EducationCreate,
    EducationOut,
    ExperienceCreate,
    ExperienceOut,
    PreferenceOut,
    PreferenceUpdate,
    ProfileCompleteness,
    ProfileOut,
    ProfileUpdate,
    ProjectCreate,
    ProjectOut,
    SkillCreate,
    SkillOut,
)
from app.services.observability import record_audit
from app.services.taxonomy import canonical_skill, skill_category
from app.services.text import normalize_text
from app.workers.queue import enqueue

router = APIRouter(prefix="/profile", tags=["profile"])

ModelT = TypeVar("ModelT", bound=Base)


def _owned(
    session: Session, model: type[ModelT], item_id: uuid.UUID, profile_id: uuid.UUID
) -> ModelT:
    """Fetch a child record, enforcing that it belongs to this profile."""
    item = session.get(model, item_id)
    if item is None or getattr(item, "profile_id", None) != profile_id:
        raise NotFoundError(f"{model.__name__} not found.")
    return item


def _derive_years_of_experience(profile: Any) -> float:
    """Sum non-overlapping months across experiences, in years."""
    from datetime import date  # noqa: PLC0415

    total_months = 0
    for experience in profile.experiences:
        start = experience.start_date
        end = experience.end_date or (date.today() if experience.is_current else None)
        if start and end and end >= start:
            total_months += (end.year - start.year) * 12 + (end.month - start.month)
    return round(total_months / 12, 2)


def _audit(
    session: Session, request: Request, user_id: uuid.UUID, action: str, entity: str, entity_id: Any
) -> None:
    record_audit(
        session,
        user_id=user_id,
        action=action,
        entity_type=entity,
        entity_id=str(entity_id),
        human_confirmed=True,
        request_id=getattr(request.state, "request_id", ""),
    )


# ------------------------------------------------------------------ profile
@router.get("", response_model=ProfileOut)
def get_profile(profile: CurrentProfile) -> ProfileOut:
    return ProfileOut.model_validate(profile)


@router.put("", response_model=ProfileOut)
def update_profile(
    payload: ProfileUpdate,
    profile: CurrentProfile,
    session: DbSession,
    user: CurrentUser,
    request: Request,
) -> ProfileOut:
    """Update personal details. Explicit user action — never automated."""
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(profile, field, value)
    _audit(session, request, user.id, "profile.update", "candidate_profile", profile.id)
    session.commit()
    session.refresh(profile)
    return ProfileOut.model_validate(profile)


@router.get("/completeness", response_model=ProfileCompleteness)
def completeness(profile: CurrentProfile) -> ProfileCompleteness:
    """Drives the onboarding checklist and warns before matching/tailoring."""
    checks: list[tuple[str, bool, int]] = [
        ("Add your name and contact details", bool(profile.full_name and profile.email), 10),
        ("Add your education", bool(profile.educations), 15),
        ("Add at least 5 skills", len(profile.skills) >= 5, 20),
        ("Add experience or projects", bool(profile.experiences or profile.projects), 20),
        (
            "Add bullet points to your experience/projects",
            any(e.responsibilities or e.achievements for e in profile.experiences)
            or any(p.responsibilities or p.outcomes for p in profile.projects),
            15,
        ),
        (
            "Set target roles",
            bool(profile.preference and profile.preference.target_roles),
            10,
        ),
        (
            "Set preferred locations",
            bool(profile.preference and profile.preference.locations),
            5,
        ),
        ("Write a professional summary", bool(profile.summary), 5),
    ]

    score = sum(points for _, done, points in checks if done)
    missing = [label for label, done, _ in checks if not done]

    return ProfileCompleteness(
        score=score,
        missing=missing,
        ready_for_matching=len(profile.skills) >= 3
        and bool(profile.preference and profile.preference.target_roles),
        ready_for_tailoring=bool(profile.experiences or profile.projects)
        and len(profile.skills) >= 3,
    )


# --------------------------------------------------------------- preferences
@router.get("/preferences", response_model=PreferenceOut)
def get_preferences(profile: CurrentProfile) -> PreferenceOut:
    return PreferenceOut.model_validate(profile.preference)


@router.put("/preferences", response_model=PreferenceOut)
def update_preferences(
    payload: PreferenceUpdate,
    profile: CurrentProfile,
    session: DbSession,
    user: CurrentUser,
    request: Request,
) -> PreferenceOut:
    """Update search preferences and re-score existing matches in the background."""
    preference = profile.preference
    if preference is None:
        preference = Preference(profile_id=profile.id)
        session.add(preference)
        session.flush()

    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        if field == "employment_types":
            value = [str(v) for v in value]
        setattr(preference, field, value)

    _audit(session, request, user.id, "preferences.update", "preferences", preference.id)
    session.commit()
    session.refresh(preference)

    # Preferences change scores, so refresh them without blocking the response.
    enqueue("rescore_matches", user_id=str(user.id), use_llm=False)
    return PreferenceOut.model_validate(preference)


# ----------------------------------------------------------------- education
@router.get("/education", response_model=list[EducationOut])
def list_education(profile: CurrentProfile) -> list[EducationOut]:
    return [EducationOut.model_validate(e) for e in profile.educations]


@router.post("/education", response_model=EducationOut, status_code=status.HTTP_201_CREATED)
def add_education(
    payload: EducationCreate,
    profile: CurrentProfile,
    session: DbSession,
    user: CurrentUser,
    request: Request,
) -> EducationOut:
    item = Education(profile_id=profile.id, **payload.model_dump())
    session.add(item)
    _audit(session, request, user.id, "profile.education.add", "education", item.id)
    session.commit()
    return EducationOut.model_validate(item)


@router.put("/education/{item_id}", response_model=EducationOut)
def update_education(
    item_id: uuid.UUID,
    payload: EducationCreate,
    profile: CurrentProfile,
    session: DbSession,
    user: CurrentUser,
    request: Request,
) -> EducationOut:
    item = _owned(session, Education, item_id, profile.id)
    for field, value in payload.model_dump().items():
        setattr(item, field, value)
    _audit(session, request, user.id, "profile.education.update", "education", item.id)
    session.commit()
    return EducationOut.model_validate(item)


@router.delete("/education/{item_id}", response_model=MessageResponse)
def delete_education(
    item_id: uuid.UUID, profile: CurrentProfile, session: DbSession
) -> MessageResponse:
    session.delete(_owned(session, Education, item_id, profile.id))
    session.commit()
    return MessageResponse(message="Education entry removed.")


# ---------------------------------------------------------------- experience
@router.get("/experience", response_model=list[ExperienceOut])
def list_experience(profile: CurrentProfile) -> list[ExperienceOut]:
    return [ExperienceOut.model_validate(e) for e in profile.experiences]


@router.post("/experience", response_model=ExperienceOut, status_code=status.HTTP_201_CREATED)
def add_experience(
    payload: ExperienceCreate,
    profile: CurrentProfile,
    session: DbSession,
    user: CurrentUser,
    request: Request,
) -> ExperienceOut:
    """Add verified experience. This is a candidate fact — always user-entered."""
    data = payload.model_dump()
    data["employment_type"] = str(data["employment_type"])
    item = Experience(profile_id=profile.id, **data)
    session.add(item)
    session.flush()
    session.refresh(profile)
    profile.years_of_experience = _derive_years_of_experience(profile)
    _audit(session, request, user.id, "profile.experience.add", "experience", item.id)
    session.commit()
    return ExperienceOut.model_validate(item)


@router.put("/experience/{item_id}", response_model=ExperienceOut)
def update_experience(
    item_id: uuid.UUID,
    payload: ExperienceCreate,
    profile: CurrentProfile,
    session: DbSession,
    user: CurrentUser,
    request: Request,
) -> ExperienceOut:
    item = _owned(session, Experience, item_id, profile.id)
    data = payload.model_dump()
    data["employment_type"] = str(data["employment_type"])
    for field, value in data.items():
        setattr(item, field, value)
    session.flush()
    session.refresh(profile)
    profile.years_of_experience = _derive_years_of_experience(profile)
    _audit(session, request, user.id, "profile.experience.update", "experience", item.id)
    session.commit()
    return ExperienceOut.model_validate(item)


@router.delete("/experience/{item_id}", response_model=MessageResponse)
def delete_experience(
    item_id: uuid.UUID, profile: CurrentProfile, session: DbSession
) -> MessageResponse:
    session.delete(_owned(session, Experience, item_id, profile.id))
    session.flush()
    session.refresh(profile)
    profile.years_of_experience = _derive_years_of_experience(profile)
    session.commit()
    return MessageResponse(message="Experience removed.")


# -------------------------------------------------------------------- skills
@router.get("/skills", response_model=list[SkillOut])
def list_skills(profile: CurrentProfile) -> list[SkillOut]:
    return [SkillOut.model_validate(s) for s in profile.skills]


@router.post("/skills", response_model=SkillOut, status_code=status.HTTP_201_CREATED)
def add_skill(
    payload: SkillCreate,
    profile: CurrentProfile,
    session: DbSession,
    user: CurrentUser,
    request: Request,
) -> SkillOut:
    """Add a skill. Only skills recorded here may ever appear on a resume."""
    canonical = canonical_skill(payload.name) or payload.name.strip()
    normalized = normalize_text(canonical)

    existing = session.execute(
        select(Skill).where(Skill.profile_id == profile.id, Skill.normalized_name == normalized)
    ).scalar_one_or_none()
    if existing is not None:
        existing.proficiency = str(payload.proficiency)
        existing.years = payload.years
        existing.is_verified = payload.is_verified
        session.commit()
        return SkillOut.model_validate(existing)

    category = payload.category
    detected = skill_category(canonical)
    item = Skill(
        profile_id=profile.id,
        name=canonical,
        normalized_name=normalized,
        category=str(detected if detected.value != "OTHER" else category),
        proficiency=str(payload.proficiency),
        years=payload.years,
        is_verified=payload.is_verified,
    )
    session.add(item)
    _audit(session, request, user.id, "profile.skill.add", "skill", item.id)
    session.commit()
    return SkillOut.model_validate(item)


@router.post("/skills/bulk", response_model=list[SkillOut])
def add_skills_bulk(
    payload: list[SkillCreate],
    profile: CurrentProfile,
    session: DbSession,
    user: CurrentUser,
    request: Request,
) -> list[SkillOut]:
    """Add many skills at once (used after resume upload confirmation)."""
    created: list[Skill] = []
    seen = {s.normalized_name for s in profile.skills}

    for entry in payload[:200]:
        canonical = canonical_skill(entry.name) or entry.name.strip()
        normalized = normalize_text(canonical)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        detected = skill_category(canonical)
        item = Skill(
            profile_id=profile.id,
            name=canonical,
            normalized_name=normalized,
            category=str(detected if detected.value != "OTHER" else entry.category),
            proficiency=str(entry.proficiency),
            years=entry.years,
            is_verified=entry.is_verified,
        )
        session.add(item)
        created.append(item)

    _audit(session, request, user.id, "profile.skill.bulk_add", "skill", len(created))
    session.commit()
    return [SkillOut.model_validate(s) for s in created]


@router.put("/skills/{item_id}", response_model=SkillOut)
def update_skill(
    item_id: uuid.UUID, payload: SkillCreate, profile: CurrentProfile, session: DbSession
) -> SkillOut:
    item = _owned(session, Skill, item_id, profile.id)
    canonical = canonical_skill(payload.name) or payload.name.strip()
    item.name = canonical
    item.normalized_name = normalize_text(canonical)
    item.category = str(payload.category)
    item.proficiency = str(payload.proficiency)
    item.years = payload.years
    item.is_verified = payload.is_verified
    session.commit()
    return SkillOut.model_validate(item)


@router.delete("/skills/{item_id}", response_model=MessageResponse)
def delete_skill(
    item_id: uuid.UUID, profile: CurrentProfile, session: DbSession
) -> MessageResponse:
    session.delete(_owned(session, Skill, item_id, profile.id))
    session.commit()
    return MessageResponse(message="Skill removed.")


# ------------------------------------------------------------------ projects
@router.get("/projects", response_model=list[ProjectOut])
def list_projects(profile: CurrentProfile) -> list[ProjectOut]:
    return [ProjectOut.model_validate(p) for p in profile.projects]


@router.post("/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def add_project(
    payload: ProjectCreate,
    profile: CurrentProfile,
    session: DbSession,
    user: CurrentUser,
    request: Request,
) -> ProjectOut:
    item = Project(profile_id=profile.id, **payload.model_dump())
    session.add(item)
    _audit(session, request, user.id, "profile.project.add", "project", item.id)
    session.commit()
    return ProjectOut.model_validate(item)


@router.put("/projects/{item_id}", response_model=ProjectOut)
def update_project(
    item_id: uuid.UUID, payload: ProjectCreate, profile: CurrentProfile, session: DbSession
) -> ProjectOut:
    item = _owned(session, Project, item_id, profile.id)
    for field, value in payload.model_dump().items():
        setattr(item, field, value)
    session.commit()
    return ProjectOut.model_validate(item)


@router.delete("/projects/{item_id}", response_model=MessageResponse)
def delete_project(
    item_id: uuid.UUID, profile: CurrentProfile, session: DbSession
) -> MessageResponse:
    session.delete(_owned(session, Project, item_id, profile.id))
    session.commit()
    return MessageResponse(message="Project removed.")


# ------------------------------------------------------------ certifications
@router.get("/certifications", response_model=list[CertificationOut])
def list_certifications(profile: CurrentProfile) -> list[CertificationOut]:
    return [CertificationOut.model_validate(c) for c in profile.certifications]


@router.post(
    "/certifications", response_model=CertificationOut, status_code=status.HTTP_201_CREATED
)
def add_certification(
    payload: CertificationCreate, profile: CurrentProfile, session: DbSession
) -> CertificationOut:
    item = Certification(profile_id=profile.id, **payload.model_dump())
    session.add(item)
    session.commit()
    return CertificationOut.model_validate(item)


@router.delete("/certifications/{item_id}", response_model=MessageResponse)
def delete_certification(
    item_id: uuid.UUID, profile: CurrentProfile, session: DbSession
) -> MessageResponse:
    session.delete(_owned(session, Certification, item_id, profile.id))
    session.commit()
    return MessageResponse(message="Certification removed.")


# -------------------------------------------------------------- achievements
@router.get("/achievements", response_model=list[AchievementOut])
def list_achievements(profile: CurrentProfile) -> list[AchievementOut]:
    return [AchievementOut.model_validate(a) for a in profile.achievements]


@router.post("/achievements", response_model=AchievementOut, status_code=status.HTTP_201_CREATED)
def add_achievement(
    payload: AchievementCreate, profile: CurrentProfile, session: DbSession
) -> AchievementOut:
    item = Achievement(profile_id=profile.id, **payload.model_dump())
    session.add(item)
    session.commit()
    return AchievementOut.model_validate(item)


@router.delete("/achievements/{item_id}", response_model=MessageResponse)
def delete_achievement(
    item_id: uuid.UUID, profile: CurrentProfile, session: DbSession
) -> MessageResponse:
    session.delete(_owned(session, Achievement, item_id, profile.id))
    session.commit()
    return MessageResponse(message="Achievement removed.")

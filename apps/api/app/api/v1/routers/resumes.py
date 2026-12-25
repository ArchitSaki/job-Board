"""Master resume, tailoring, ATS analysis and export.

Human-in-the-loop rules enforced here:

* a tailored version is created as ``DRAFT`` and is not exportable
* approval requires an explicit ``confirm: true`` and is audit-logged
* export is refused until the version has been approved
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, File, Query, Request, Response, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, DbSession
from app.core.config import settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.logging import get_logger
from app.models.enums import ResumeVersionStatus
from app.models.job import Job
from app.models.profile import CandidateProfile
from app.models.resume import Resume, ResumeVersion
from app.schemas.common import MessageResponse, TaskAccepted
from app.schemas.resume import (
    ApproveVersionRequest,
    ATSAnalyzeRequest,
    ATSReport,
    ExportRequest,
    ResumeCreate,
    ResumeDocument,
    ResumeOut,
    ResumeUpdate,
    ResumeVersionOut,
    ResumeVersionUpdate,
    TailorRequest,
)
from app.services.ats import analyze_resume
from app.services.jd_analysis import analyze_job
from app.services.observability import record_audit
from app.services.provenance import guard_document
from app.services.resume_builder import build_document, document_to_text
from app.services.resume_export import render, save_export
from app.services.resume_import import ResumeParseError, parse_resume
from app.workers.queue import enqueue

router = APIRouter(prefix="/resumes", tags=["resumes"])
log = get_logger(__name__)


def _get_profile(session: Session, user_id: uuid.UUID) -> CandidateProfile:
    profile = session.execute(
        select(CandidateProfile).where(CandidateProfile.user_id == user_id)
    ).scalar_one_or_none()
    if profile is None:
        raise NotFoundError("Create your candidate profile first.")
    return profile


def _get_resume(session: Session, resume_id: uuid.UUID, user_id: uuid.UUID) -> Resume:
    resume = session.get(Resume, resume_id)
    if resume is None or resume.user_id != user_id:
        raise NotFoundError("Resume not found.")
    return resume


def _get_version(session: Session, version_id: uuid.UUID, user_id: uuid.UUID) -> ResumeVersion:
    version = session.get(ResumeVersion, version_id)
    if version is None or version.user_id != user_id:
        raise NotFoundError("Resume version not found.")
    return version


def _master_resume(session: Session, user_id: uuid.UUID) -> Resume | None:
    return (
        session.execute(
            select(Resume)
            .where(Resume.user_id == user_id)
            .order_by(Resume.is_master.desc(), Resume.created_at.asc())
        )
        .scalars()
        .first()
    )


# ---------------------------------------------------------------- master CRUD
@router.get("", response_model=list[ResumeOut])
def list_resumes(session: DbSession, user: CurrentUser) -> list[ResumeOut]:
    resumes = session.execute(
        select(Resume).where(Resume.user_id == user.id).order_by(Resume.created_at.asc())
    ).scalars()
    return [ResumeOut.model_validate(r) for r in resumes]


@router.post("", response_model=ResumeOut, status_code=status.HTTP_201_CREATED)
def create_resume(payload: ResumeCreate, session: DbSession, user: CurrentUser) -> ResumeOut:
    """Create a resume. With no content supplied, it is built from the profile."""
    profile = _get_profile(session, user.id)
    document = payload.content or build_document(profile)

    # Even a user-supplied document must be traceable to the profile.
    document, report = guard_document(document, profile)

    resume = Resume(
        user_id=user.id,
        name=payload.name,
        is_master=payload.is_master,
        content=document.model_dump(mode="json"),
        plain_text=document_to_text(document),
    )
    session.add(resume)
    session.commit()

    if report.rejected_claims:
        log.info("master_resume_claims_rejected", count=len(report.rejected_claims))
    return ResumeOut.model_validate(resume)


@router.post("/generate", response_model=ResumeOut)
def generate_master(session: DbSession, user: CurrentUser) -> ResumeOut:
    """Rebuild the master resume from the current profile."""
    profile = _get_profile(session, user.id)
    document = build_document(profile)

    resume = _master_resume(session, user.id)
    if resume is None:
        resume = Resume(user_id=user.id, name="Master Resume", is_master=True)
        session.add(resume)

    resume.content = document.model_dump(mode="json")
    resume.plain_text = document_to_text(document)
    session.commit()
    return ResumeOut.model_validate(resume)


@router.get("/master", response_model=ResumeOut)
def get_master(session: DbSession, user: CurrentUser) -> ResumeOut:
    resume = _master_resume(session, user.id)
    if resume is None:
        return generate_master(session, user)
    return ResumeOut.model_validate(resume)


@router.put("/{resume_id}", response_model=ResumeOut)
def update_resume(
    resume_id: uuid.UUID, payload: ResumeUpdate, session: DbSession, user: CurrentUser
) -> ResumeOut:
    """Edit the master resume. Content is re-verified against the profile."""
    resume = _get_resume(session, resume_id, user.id)
    profile = _get_profile(session, user.id)

    if payload.name is not None:
        resume.name = payload.name
    if payload.content is not None:
        document, _ = guard_document(payload.content, profile)
        resume.content = document.model_dump(mode="json")
        resume.plain_text = document_to_text(document)

    session.commit()
    return ResumeOut.model_validate(resume)


# --------------------------------------------------------------------- upload
@router.post("/upload", response_model=dict)
async def upload_resume(
    session: DbSession,
    user: CurrentUser,
    file: UploadFile = File(..., description="PDF, DOCX or TXT resume"),
) -> dict:
    """Parse an uploaded resume into **suggestions** the user then confirms.

    Nothing is written to the candidate profile here — the profile is the source
    of truth for resume claims, so it only changes through explicit edits.
    """
    data = await file.read()

    if len(data) > settings.max_upload_bytes:
        raise ValidationError(f"File is larger than the {settings.max_upload_mb} MB limit.")
    if not data:
        raise ValidationError("The uploaded file is empty.")

    try:
        parsed = parse_resume(data, file.filename or "resume", file.content_type or "")
    except ResumeParseError as exc:
        raise ValidationError(str(exc)) from exc

    return {
        "suggestions": {
            "full_name": parsed.full_name,
            "email": parsed.email,
            "phone": parsed.phone,
            "linkedin_url": parsed.linkedin_url,
            "github_url": parsed.github_url,
            "portfolio_url": parsed.portfolio_url,
            "skills": parsed.skills,
            "graduation_year": parsed.graduation_year,
            "cgpa": parsed.cgpa,
            "cgpa_scale": parsed.cgpa_scale,
        },
        "sections": parsed.sections,
        "warnings": parsed.warnings,
        "notice": (
            "These are suggestions extracted from your file. Review and confirm "
            "them — nothing has been added to your profile yet."
        ),
    }


# -------------------------------------------------------------------- tailor
@router.post("/tailor", response_model=TaskAccepted, status_code=status.HTTP_202_ACCEPTED)
def tailor(
    payload: TailorRequest, session: DbSession, user: CurrentUser, request: Request
) -> TaskAccepted:
    """Generate a tailored resume for a job (runs in the background)."""
    _get_profile(session, user.id)
    job = session.get(Job, payload.job_id)
    if job is None:
        raise NotFoundError("Job not found.")

    if not payload.force:
        existing = (
            session.execute(
                select(ResumeVersion)
                .where(
                    ResumeVersion.user_id == user.id,
                    ResumeVersion.job_id == payload.job_id,
                    ResumeVersion.status != ResumeVersionStatus.ARCHIVED.value,
                )
                .order_by(ResumeVersion.created_at.desc())
            )
            .scalars()
            .first()
        )
        if existing is not None:
            return TaskAccepted(
                task_id="",
                agent_run_id=str(existing.id),
                status="EXISTS",
                message="A version already exists for this job. Pass force=true to regenerate.",
            )

    record_audit(
        session,
        user_id=user.id,
        action="resume.tailor",
        entity_type="job",
        entity_id=str(payload.job_id),
        request_id=getattr(request.state, "request_id", ""),
    )
    session.commit()

    task_id, inline = enqueue(
        "tailor_resume",
        user_id=str(user.id),
        job_id=str(payload.job_id),
        resume_id=str(payload.resume_id) if payload.resume_id else None,
        include_projects=payload.include_projects,
        max_bullets_per_experience=payload.max_bullets_per_experience,
    )
    return TaskAccepted(
        task_id=task_id,
        executed_inline=inline,
        message="Tailoring started. The draft will appear under Resumes for your review.",
    )


@router.post("/tailor/sync", response_model=ResumeVersionOut)
def tailor_sync(payload: TailorRequest, session: DbSession, user: CurrentUser) -> ResumeVersionOut:
    """Tailor synchronously. Useful for the UI's 'generate and show me now' flow."""
    from app.agents.resume_graph import TailoringError, run_resume_graph  # noqa: PLC0415

    _get_profile(session, user.id)
    if session.get(Job, payload.job_id) is None:
        raise NotFoundError("Job not found.")

    try:
        state = run_resume_graph(
            user.id,
            payload.job_id,
            resume_id=payload.resume_id,
            include_projects=payload.include_projects,
            max_bullets_per_experience=payload.max_bullets_per_experience,
        )
    except TailoringError as exc:
        raise ValidationError(str(exc)) from exc

    version_id = state.get("resume_version_id")
    if version_id is None:
        raise AppError("Tailoring did not produce a resume version.", code="tailoring_failed")

    return ResumeVersionOut.model_validate(_get_version(session, version_id, user.id))


# ------------------------------------------------------------------ versions
@router.get("/versions", response_model=list[ResumeVersionOut])
def list_versions(
    session: DbSession,
    user: CurrentUser,
    job_id: uuid.UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[ResumeVersionOut]:
    statement = select(ResumeVersion).where(ResumeVersion.user_id == user.id)
    if job_id is not None:
        statement = statement.where(ResumeVersion.job_id == job_id)
    versions = session.execute(
        statement.order_by(ResumeVersion.created_at.desc()).limit(limit)
    ).scalars()
    return [ResumeVersionOut.model_validate(v) for v in versions]


@router.get("/versions/{version_id}", response_model=ResumeVersionOut)
def get_version(version_id: uuid.UUID, session: DbSession, user: CurrentUser) -> ResumeVersionOut:
    return ResumeVersionOut.model_validate(_get_version(session, version_id, user.id))


@router.put("/versions/{version_id}", response_model=ResumeVersionOut)
def update_version(
    version_id: uuid.UUID,
    payload: ResumeVersionUpdate,
    session: DbSession,
    user: CurrentUser,
) -> ResumeVersionOut:
    """Edit a draft. Approval is reset because the content changed."""
    version = _get_version(session, version_id, user.id)
    profile = _get_profile(session, user.id)

    if payload.label is not None:
        version.label = payload.label

    if payload.content is not None:
        document, report = guard_document(payload.content, profile)
        version.content = document.model_dump(mode="json")
        version.plain_text = document_to_text(document)
        version.rejected_claims = [c.model_dump(mode="json") for c in report.rejected_claims]
        # Any edit invalidates a previous approval.
        version.approved_at = None
        version.status = ResumeVersionStatus.DRAFT.value

    session.commit()
    return ResumeVersionOut.model_validate(version)


@router.post("/versions/{version_id}/approve", response_model=ResumeVersionOut)
def approve_version(
    version_id: uuid.UUID,
    payload: ApproveVersionRequest,
    session: DbSession,
    user: CurrentUser,
    request: Request,
) -> ResumeVersionOut:
    """Human-in-the-loop approval gate. Required before export."""
    if not payload.confirm:
        raise ValidationError("Approval requires explicit confirmation.")

    version = _get_version(session, version_id, user.id)
    version.approved_at = datetime.now(UTC)
    version.status = ResumeVersionStatus.APPROVED.value

    record_audit(
        session,
        user_id=user.id,
        action="resume.approve",
        entity_type="resume_version",
        entity_id=str(version.id),
        human_confirmed=True,
        detail={"ats_score": version.ats_score},
        request_id=getattr(request.state, "request_id", ""),
    )
    session.commit()
    return ResumeVersionOut.model_validate(version)


@router.delete("/versions/{version_id}", response_model=MessageResponse)
def delete_version(version_id: uuid.UUID, session: DbSession, user: CurrentUser) -> MessageResponse:
    version = _get_version(session, version_id, user.id)
    session.delete(version)
    session.commit()
    return MessageResponse(message="Resume version deleted.")


# -------------------------------------------------------------------- export
@router.post("/versions/{version_id}/export")
def export_version(
    version_id: uuid.UUID,
    payload: ExportRequest,
    session: DbSession,
    user: CurrentUser,
    request: Request,
) -> Response:
    """Download an approved version as PDF/DOCX/TXT."""
    version = _get_version(session, version_id, user.id)

    if version.approved_at is None:
        raise ValidationError("Approve this version before exporting it. Review the content first.")

    document = ResumeDocument.model_validate(version.content)
    data, filename, media_type = render(document, payload.format)

    try:
        path, _ = save_export(document, payload.format, version.id)
        paths = dict(version.export_paths or {})
        paths[payload.format] = str(path)
        version.export_paths = paths
    except OSError as exc:  # pragma: no cover - disk issues shouldn't block download
        log.warning("resume_export_save_failed", error=str(exc))

    version.exported_at = datetime.now(UTC)
    version.status = ResumeVersionStatus.EXPORTED.value
    record_audit(
        session,
        user_id=user.id,
        action="resume.export",
        entity_type="resume_version",
        entity_id=str(version.id),
        human_confirmed=True,
        detail={"format": payload.format},
        request_id=getattr(request.state, "request_id", ""),
    )
    session.commit()

    return Response(
        content=data,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/master/export")
def export_master(payload: ExportRequest, session: DbSession, user: CurrentUser) -> Response:
    """Export the master resume. No approval gate — it is the user's own content."""
    resume = _master_resume(session, user.id)
    if resume is None or not resume.content:
        raise NotFoundError("No master resume yet. Generate one from your profile first.")

    document = ResumeDocument.model_validate(resume.content)
    data, filename, media_type = render(document, payload.format)
    return Response(
        content=data,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------- ATS
@router.post("/analyze", response_model=ATSReport)
def analyze_compatibility(
    payload: ATSAnalyzeRequest, session: DbSession, user: CurrentUser
) -> ATSReport:
    """Resume compatibility analysis against a specific job.

    This is an estimate based on keyword, section and formatting signals — it
    does not reproduce any specific employer's ATS.
    """
    job = session.get(Job, payload.job_id)
    if job is None:
        raise NotFoundError("Job not found.")

    if payload.resume_version_id is not None:
        version = _get_version(session, payload.resume_version_id, user.id)
        document = ResumeDocument.model_validate(version.content)
        plain_text = version.plain_text or document_to_text(document)
    else:
        resume = (
            _get_resume(session, payload.resume_id, user.id)
            if payload.resume_id
            else _master_resume(session, user.id)
        )
        if resume is None or not resume.content:
            raise NotFoundError("No resume found. Generate your master resume first.")
        document = ResumeDocument.model_validate(resume.content)
        plain_text = resume.plain_text or document_to_text(document)

    analysis = analyze_job(session, job, user_id=user.id)
    report = analyze_resume(document, plain_text, job, analysis)

    if payload.resume_version_id is not None:
        version = _get_version(session, payload.resume_version_id, user.id)
        version.ats_score = report.overall_score
        version.ats_report = report.model_dump(mode="json")

    session.commit()
    return report


@router.get("/stats", response_model=dict)
def resume_stats(session: DbSession, user: CurrentUser) -> dict:
    """Counts for the resumes page header."""
    total = session.execute(
        select(func.count()).select_from(ResumeVersion).where(ResumeVersion.user_id == user.id)
    ).scalar_one()
    approved = session.execute(
        select(func.count())
        .select_from(ResumeVersion)
        .where(ResumeVersion.user_id == user.id, ResumeVersion.approved_at.is_not(None))
    ).scalar_one()
    average = session.execute(
        select(func.avg(ResumeVersion.ats_score)).where(
            ResumeVersion.user_id == user.id, ResumeVersion.ats_score.is_not(None)
        )
    ).scalar_one()
    return {
        "total_versions": total,
        "approved_versions": approved,
        "average_ats_score": round(float(average), 1) if average else None,
    }

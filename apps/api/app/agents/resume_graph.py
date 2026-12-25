"""Resume tailoring graph.

``analyze_jd -> tailor -> provenance_guard -> ats_analysis -> persist -> human approval``

``provenance_guard`` is a hard gate, not an advisory step: it runs whether or not
an LLM produced the draft, and the version it emits is the only thing persisted.

The graph ends in ``awaiting_approval``. Export is blocked until the user
explicitly approves the version through the API.
"""

from __future__ import annotations

import uuid

from langgraph.graph import END, START, StateGraph
from sqlalchemy import func, select

from app.agents.state import ResumeState
from app.core.logging import get_logger
from app.db.session import session_scope
from app.llm.embeddings import get_embedder
from app.models.enums import ResumeVersionStatus
from app.models.job import Job
from app.models.profile import CandidateProfile
from app.models.resume import Resume, ResumeVersion
from app.schemas.resume import ResumeDocument
from app.services.ats import analyze_resume
from app.services.jd_analysis import analyze_job
from app.services.observability import agent_run
from app.services.resume_builder import build_document
from app.services.tailoring import tailor_resume
from app.services.text import truncate

log = get_logger(__name__)

AGENT_NAME = "resume_tailoring"


class TailoringError(RuntimeError):
    """Raised when the graph cannot run (missing profile, job or resume)."""


def node_analyze_jd(state: ResumeState) -> ResumeState:
    """Ensure the target job has a cached JD analysis."""
    with (
        session_scope() as session,
        agent_run(
            session,
            AGENT_NAME,
            node="analyze_jd",
            user_id=state["user_id"],
            trace_id=state.get("trace_id", ""),
            input_payload={"job_id": str(state["job_id"])},
        ) as run,
    ):
        job = session.get(Job, state["job_id"])
        if job is None:
            raise TailoringError("Job not found.")
        analysis = analyze_job(
            session, job, user_id=state["user_id"], use_llm=state.get("use_llm", True)
        )
        run.output_payload = {
            "analyzer": analysis.analyzer,
            "required_skills": analysis.required_skills[:15],
        }
        return {**state, "analysis_id": analysis.id}


def node_tailor(state: ResumeState) -> ResumeState:
    """Produce the tailored draft (deterministic reordering + optional rewrite)."""
    with (
        session_scope() as session,
        agent_run(
            session,
            AGENT_NAME,
            node="tailor",
            user_id=state["user_id"],
            trace_id=state.get("trace_id", ""),
            input_payload={"job_id": str(state["job_id"])},
        ) as run,
    ):
        profile = session.execute(
            select(CandidateProfile).where(CandidateProfile.user_id == state["user_id"])
        ).scalar_one_or_none()
        if profile is None:
            raise TailoringError("Create your candidate profile before tailoring a resume.")

        job = session.get(Job, state["job_id"])
        if job is None:
            raise TailoringError("Job not found.")

        analysis = analyze_job(session, job, user_id=state["user_id"], use_llm=False)

        base_document: ResumeDocument | None = None
        resume_id = state.get("resume_id")
        if resume_id is not None:
            resume = session.get(Resume, resume_id)
            if resume is not None and resume.content:
                base_document = ResumeDocument.model_validate(resume.content)

        # tailor_resume runs the provenance guard internally; the dedicated
        # guard node below re-verifies the persisted document so the
        # invariant holds even if this step is ever swapped out.
        result = tailor_resume(
            session,
            profile,
            job,
            analysis,
            base_document=base_document,
            use_llm=state.get("use_llm", True),
            include_projects=state.get("include_projects", True),
            max_bullets_per_experience=state.get("max_bullets_per_experience", 5),
        )

        run.output_payload = {
            "generator": result.generator,
            "changes": result.changes,
            "rejected": len(result.provenance.rejected_claims),
        }

        return {
            **state,
            "document": result.document.model_dump(mode="json"),
            "plain_text": result.plain_text,
            "provenance": result.provenance.model_dump(mode="json"),
            "rejected_claims": [
                claim.model_dump(mode="json") for claim in result.provenance.rejected_claims
            ],
            "changes": result.changes,
            "generator": result.generator,
            "model": result.model,
        }


def node_provenance_guard(state: ResumeState) -> ResumeState:
    """Re-verify every surviving claim against the profile. Deterministic."""
    from app.services.provenance import guard_document  # noqa: PLC0415 - avoids import cycle

    with (
        session_scope() as session,
        agent_run(
            session,
            AGENT_NAME,
            node="provenance_guard",
            user_id=state["user_id"],
            trace_id=state.get("trace_id", ""),
        ) as run,
    ):
        profile = session.execute(
            select(CandidateProfile).where(CandidateProfile.user_id == state["user_id"])
        ).scalar_one_or_none()
        if profile is None:
            raise TailoringError("Candidate profile missing.")

        document = ResumeDocument.model_validate(state["document"])
        document, report = guard_document(document, profile)

        existing = list(state.get("rejected_claims", []))
        newly_rejected = [claim.model_dump(mode="json") for claim in report.rejected_claims]

        run.output_payload = {
            "total_claims": report.total_claims,
            "verified_claims": report.verified_claims,
            "rejected_now": len(newly_rejected),
        }

        return {
            **state,
            "document": document.model_dump(mode="json"),
            "rejected_claims": [*existing, *newly_rejected],
        }


def node_ats(state: ResumeState) -> ResumeState:
    """Score the tailored resume against the job description."""
    with (
        session_scope() as session,
        agent_run(
            session,
            AGENT_NAME,
            node="ats_analysis",
            user_id=state["user_id"],
            trace_id=state.get("trace_id", ""),
        ) as run,
    ):
        job = session.get(Job, state["job_id"])
        if job is None:
            raise TailoringError("Job not found.")

        analysis = analyze_job(session, job, user_id=state["user_id"], use_llm=False)
        document = ResumeDocument.model_validate(state["document"])

        from app.services.resume_builder import document_to_text  # noqa: PLC0415

        plain_text = document_to_text(document)

        embedding = None
        try:
            embedding = get_embedder().embed_one(truncate(plain_text, 6000))
        except Exception as exc:  # noqa: BLE001
            log.warning("resume_embedding_failed", error=str(exc))

        report = analyze_resume(document, plain_text, job, analysis, resume_embedding=embedding)
        run.output_payload = {"ats_score": report.overall_score}

        return {
            **state,
            "plain_text": plain_text,
            "ats_report": report.model_dump(mode="json"),
            "ats_score": report.overall_score,
        }


def node_persist(state: ResumeState) -> ResumeState:
    """Save the version as a DRAFT. Approval and export remain with the user."""
    with (
        session_scope() as session,
        agent_run(
            session,
            AGENT_NAME,
            node="persist",
            user_id=state["user_id"],
            trace_id=state.get("trace_id", ""),
        ) as run,
    ):
        job = session.get(Job, state["job_id"])
        if job is None:
            raise TailoringError("Job not found.")

        resume_id = state.get("resume_id")
        resume = session.get(Resume, resume_id) if resume_id else None
        if resume is None:
            resume = (
                session.execute(
                    select(Resume)
                    .where(Resume.user_id == state["user_id"])
                    .order_by(Resume.is_master.desc(), Resume.created_at.asc())
                )
                .scalars()
                .first()
            )

        if resume is None:
            # First tailoring for a user who never created a master resume.
            profile = session.execute(
                select(CandidateProfile).where(CandidateProfile.user_id == state["user_id"])
            ).scalar_one_or_none()
            if profile is None:
                raise TailoringError("Candidate profile missing.")
            master = build_document(profile)
            from app.services.resume_builder import document_to_text  # noqa: PLC0415

            resume = Resume(
                user_id=state["user_id"],
                name="Master Resume",
                is_master=True,
                content=master.model_dump(mode="json"),
                plain_text=document_to_text(master),
            )
            session.add(resume)
            session.flush()

        next_version = (
            session.execute(
                select(func.coalesce(func.max(ResumeVersion.version_number), 0)).where(
                    ResumeVersion.resume_id == resume.id
                )
            ).scalar_one()
            + 1
        )

        version = ResumeVersion(
            user_id=state["user_id"],
            resume_id=resume.id,
            job_id=job.id,
            label=f"{job.title} — {job.company}"[:300],
            version_number=next_version,
            status=ResumeVersionStatus.DRAFT.value,
            content=state["document"],
            plain_text=state.get("plain_text", ""),
            provenance=_provenance_entries(state),
            rejected_claims=state.get("rejected_claims", []),
            changes=state.get("changes", []),
            ats_score=state.get("ats_score"),
            ats_report=state.get("ats_report", {}),
            generator=state.get("generator", "heuristic"),
            model=state.get("model", ""),
        )
        session.add(version)
        session.flush()

        run.output_payload = {
            "resume_version_id": str(version.id),
            "ats_score": version.ats_score,
            "status": version.status,
        }

        return {
            **state,
            "resume_version_id": version.id,
            "awaiting_approval": True,
        }


def _provenance_entries(state: ResumeState) -> list[dict]:
    """Flatten the accepted claims into a provenance trail for the UI."""
    document = state.get("document") or {}
    entries: list[dict] = []

    summary = document.get("summary")
    if summary:
        entries.append({"section": "summary", **summary})

    for experience in document.get("experiences", []):
        for bullet in experience.get("bullets", []):
            entries.append({"section": f"experience:{experience.get('company', '')}", **bullet})

    for project in document.get("projects", []):
        for bullet in project.get("bullets", []):
            entries.append({"section": f"project:{project.get('name', '')}", **bullet})

    return entries


# --------------------------------------------------------------------- graph
def build_resume_graph():
    graph = StateGraph(ResumeState)
    graph.add_node("analyze_jd", node_analyze_jd)
    graph.add_node("tailor", node_tailor)
    graph.add_node("provenance_guard", node_provenance_guard)
    graph.add_node("ats_analysis", node_ats)
    graph.add_node("persist", node_persist)

    graph.add_edge(START, "analyze_jd")
    graph.add_edge("analyze_jd", "tailor")
    graph.add_edge("tailor", "provenance_guard")
    graph.add_edge("provenance_guard", "ats_analysis")
    graph.add_edge("ats_analysis", "persist")
    # Ends awaiting human approval — export is gated behind an explicit action.
    graph.add_edge("persist", END)
    return graph.compile()


_compiled = None


def get_resume_graph():
    global _compiled  # noqa: PLW0603
    if _compiled is None:
        _compiled = build_resume_graph()
    return _compiled


def run_resume_graph(
    user_id: uuid.UUID,
    job_id: uuid.UUID,
    *,
    resume_id: uuid.UUID | None = None,
    use_llm: bool = True,
    include_projects: bool = True,
    max_bullets_per_experience: int = 5,
) -> ResumeState:
    """Generate a tailored, provenance-verified resume version for one job."""
    initial: ResumeState = {
        "user_id": user_id,
        "job_id": job_id,
        "resume_id": resume_id,
        "trace_id": uuid.uuid4().hex,
        "use_llm": use_llm,
        "include_projects": include_projects,
        "max_bullets_per_experience": max_bullets_per_experience,
        "rejected_claims": [],
        "changes": [],
        "errors": [],
        "awaiting_approval": False,
    }
    result = get_resume_graph().invoke(initial)
    log.info(
        "resume_graph_complete",
        trace_id=initial["trace_id"],
        version_id=str(result.get("resume_version_id")),
        ats_score=result.get("ats_score"),
    )
    return result

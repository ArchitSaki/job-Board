"""Resume tailoring.

Tailoring means **selection, ordering and wording** — never new facts. The
pipeline is:

1. build the master document from the profile (provenance-clean by construction)
2. deterministically re-rank sections/bullets against the JD's keywords
3. optionally ask the LLM to rewrite the summary and bullet wording
4. run every claim through :mod:`app.services.provenance`
5. persist the surviving document plus the list of rejected claims

Step 4 runs whether or not an LLM was involved, so the safety property does not
depend on the model behaving.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.llm.client import get_llm_client
from app.models.job import Job, JobAnalysis
from app.models.profile import CandidateProfile
from app.schemas.resume import (
    ProvenanceReport,
    ResumeBullet,
    ResumeDocument,
    ResumeExperienceItem,
    ResumeProjectItem,
)
from app.services.provenance import guard_document
from app.services.resume_builder import build_document, document_to_text
from app.services.taxonomy import canonical_skill, extract_skills
from app.services.text import normalize_text, truncate

log = get_logger(__name__)

PROMPT_VERSION = "v1"
MAX_SUMMARY_WORDS = 60


@dataclass
class TailoringResult:
    document: ResumeDocument
    plain_text: str
    provenance: ProvenanceReport
    changes: list[str]
    generator: str
    model: str


def _relevance(text: str, target_skills: set[str], keywords: set[str]) -> float:
    """Score a piece of resume content against the JD's vocabulary."""
    if not text:
        return 0.0
    skills = set(extract_skills(text))
    tokens = set(normalize_text(text).split())
    skill_hits = len(skills & target_skills)
    keyword_hits = len(tokens & keywords)
    return skill_hits * 3.0 + keyword_hits * 0.5


def _jd_vocabulary(analysis: JobAnalysis, job: Job) -> tuple[set[str], set[str]]:
    """(canonical skills, keyword tokens) demanded by the posting."""
    skills = {
        *(analysis.required_skills or []),
        *(analysis.preferred_skills or []),
        *extract_skills(job.title),
    }
    keyword_source = " ".join(
        [
            job.title,
            " ".join(analysis.responsibilities or []),
            " ".join(analysis.technical_keywords or []),
        ]
    )
    keywords = {t for t in normalize_text(keyword_source).split() if len(t) > 3}
    return skills, keywords


def reorder_deterministic(
    document: ResumeDocument,
    analysis: JobAnalysis,
    job: Job,
    *,
    include_projects: bool = True,
    max_bullets_per_experience: int = 5,
) -> tuple[ResumeDocument, list[str]]:
    """Re-rank skills, experiences, projects and bullets against the JD.

    This alone produces a genuinely tailored resume with zero LLM involvement.
    """
    target_skills, keywords = _jd_vocabulary(analysis, job)
    changes: list[str] = []

    # --- skills: JD-relevant groups and skills float to the top
    for group in document.skill_groups:
        group.skills.sort(key=lambda s: (0 if (canonical_skill(s) or s) in target_skills else 1, s))
    document.skill_groups.sort(
        key=lambda g: -sum(1 for s in g.skills if (canonical_skill(s) or s) in target_skills)
    )
    matched_skills = [
        s
        for g in document.skill_groups
        for s in g.skills
        if (canonical_skill(s) or s) in target_skills
    ]
    if matched_skills:
        changes.append(f"Moved JD-relevant skills to the front: {', '.join(matched_skills[:8])}.")

    # --- experiences: most relevant first, bullets trimmed to the strongest
    def experience_score(item: ResumeExperienceItem) -> float:
        text = (
            f"{item.title} {' '.join(b.text for b in item.bullets)} {' '.join(item.technologies)}"
        )
        return _relevance(text, target_skills, keywords)

    if len(document.experiences) > 1:
        before = [e.company for e in document.experiences]
        document.experiences.sort(key=experience_score, reverse=True)
        if [e.company for e in document.experiences] != before:
            changes.append("Reordered experience by relevance to this role.")

    for experience in document.experiences:
        if len(experience.bullets) > max_bullets_per_experience:
            experience.bullets.sort(
                key=lambda b: _relevance(b.text, target_skills, keywords), reverse=True
            )
            dropped = len(experience.bullets) - max_bullets_per_experience
            experience.bullets = experience.bullets[:max_bullets_per_experience]
            changes.append(
                f"Kept the {max_bullets_per_experience} most relevant bullets for "
                f"{experience.company} ({dropped} trimmed)."
            )
        else:
            experience.bullets.sort(
                key=lambda b: _relevance(b.text, target_skills, keywords), reverse=True
            )

    # --- projects
    if not include_projects:
        if document.projects:
            changes.append("Removed the projects section at your request.")
        document.projects = []
    elif document.projects:

        def project_score(item: ResumeProjectItem) -> float:
            text = f"{item.name} {item.description} {' '.join(item.technologies)} " + " ".join(
                b.text for b in item.bullets
            )
            return _relevance(text, target_skills, keywords)

        document.projects.sort(key=project_score, reverse=True)
        changes.append("Ordered projects by relevance to this role.")

    # --- section order: lead with whichever of experience/projects is stronger
    if document.projects and document.experiences:
        strongest_project = max(
            (
                _relevance(f"{p.name} {' '.join(p.technologies)}", target_skills, keywords)
                for p in document.projects
            ),
            default=0.0,
        )
        strongest_experience = max((experience_score(e) for e in document.experiences), default=0.0)
        if strongest_project > strongest_experience:
            order = [s for s in document.section_order if s not in ("projects", "experience")]
            index = order.index("skills") + 1 if "skills" in order else 1
            document.section_order = [*order[:index], "projects", "experience", *order[index:]]
            changes.append("Led with projects — they align more closely with this JD.")

    return document, changes


def _fallback_summary(document: ResumeDocument, job: Job, matched: list[str]) -> str:
    """Deterministic tailored summary, assembled only from verified facts."""
    education = document.education[0] if document.education else None
    degree = ""
    if education:
        degree = f"{education.degree} {education.branch}".strip()
        if education.graduation_year:
            degree += f" ({education.graduation_year})"

    pieces: list[str] = []
    if degree:
        pieces.append(degree)
    if matched:
        pieces.append(f"experienced with {', '.join(matched[:6])}")
    if document.experiences:
        pieces.append(f"{len(document.experiences)} professional engagement(s)")
    elif document.projects:
        pieces.append(f"{len(document.projects)} shipped projects")

    if not pieces:
        return ""
    return f"{'; '.join(pieces)}. Applying for {job.title} at {job.company}."


TAILOR_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": (
                "A 2-3 sentence professional summary tailored to the job. Use ONLY facts "
                "present in the candidate data supplied."
            ),
        },
        "rewritten_bullets": {
            "type": "array",
            "description": "Reworded versions of supplied bullets. Same facts, sharper wording.",
            "items": {
                "type": "object",
                "properties": {
                    "original": {"type": "string"},
                    "rewritten": {"type": "string"},
                },
                "required": ["original", "rewritten"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "rewritten_bullets"],
    "additionalProperties": False,
}

TAILOR_SYSTEM_PROMPT = """You tailor resumes. You are strictly forbidden from inventing information.

HARD RULES — violating any of these makes the output unusable:
- Never introduce a skill, technology, company, title, degree, certification or
  metric that is not present verbatim in the candidate data you are given.
- Never add numbers or percentages that are not already in the original bullet.
- Never change what a bullet claims. You may only change how it is worded.
- If a bullet cannot be improved without adding information, return it unchanged.

What you MAY do:
- Lead with a strong action verb.
- Make wording tighter and more specific to the target role's vocabulary.
- Surface terminology the job description uses, when the candidate's own bullet
  already describes that work.

The summary must be assembled only from the candidate's stated education,
experience, projects and skills.
"""


def _tailor_with_llm(
    document: ResumeDocument, job: Job, analysis: JobAnalysis, user_id: uuid.UUID
) -> tuple[str, dict[str, str], str]:
    """Ask the model for a summary + bullet rewrites. Returns ("", {}, "") if unavailable."""
    client = get_llm_client()
    if not client.available:
        return "", {}, ""

    bullets = [
        b.text for item in (*document.experiences, *document.projects) for b in item.bullets
    ][:20]

    skills = [s for g in document.skill_groups for s in g.skills]
    education = "; ".join(
        f"{e.degree} {e.branch} {e.college} {e.graduation_year or ''}".strip()
        for e in document.education
    )

    user_prompt = (
        f"TARGET JOB\n"
        f"Title: {job.title}\nCompany: {job.company}\n"
        f"Required skills: {', '.join(analysis.required_skills or []) or 'not specified'}\n"
        f"Preferred skills: {', '.join(analysis.preferred_skills or []) or 'not specified'}\n"
        f"Responsibilities: {'; '.join((analysis.responsibilities or [])[:8])}\n\n"
        f"CANDIDATE DATA (the only facts you may use)\n"
        f"Skills: {', '.join(skills) or 'none listed'}\n"
        f"Education: {education or 'none listed'}\n"
        f"Roles held: "
        f"{'; '.join(f'{e.title} at {e.company}' for e in document.experiences) or 'none'}\n"
        f"Projects: {'; '.join(p.name for p in document.projects) or 'none'}\n\n"
        f"BULLETS TO REWORD (keep every fact identical):\n" + "\n".join(f"- {b}" for b in bullets)
    )

    result = client.structured(
        operation="resume_tailoring",
        system=TAILOR_SYSTEM_PROMPT,
        user=truncate(user_prompt, 14000),
        json_schema=TAILOR_SCHEMA,
        tier="strong",
        temperature=0.3,
        user_id=user_id,
    )
    if not result.ok or not result.data:
        log.info("tailoring_llm_unavailable", job_id=str(job.id), error=result.error)
        return "", {}, ""

    rewrites: dict[str, str] = {}
    for item in result.data.get("rewritten_bullets") or []:
        original = str(item.get("original") or "").strip()
        rewritten = str(item.get("rewritten") or "").strip()
        if original and rewritten and original != rewritten:
            rewrites[original] = rewritten

    return str(result.data.get("summary") or "").strip(), rewrites, result.model


def tailor_resume(
    session: Session,
    profile: CandidateProfile,
    job: Job,
    analysis: JobAnalysis,
    *,
    base_document: ResumeDocument | None = None,
    use_llm: bool = True,
    include_projects: bool = True,
    max_bullets_per_experience: int = 5,
) -> TailoringResult:
    """Produce a tailored, provenance-verified resume for one job."""
    document = base_document.model_copy(deep=True) if base_document else build_document(profile)

    document, changes = reorder_deterministic(
        document,
        analysis,
        job,
        include_projects=include_projects,
        max_bullets_per_experience=max_bullets_per_experience,
    )

    target_skills, _ = _jd_vocabulary(analysis, job)
    matched = [
        s
        for g in document.skill_groups
        for s in g.skills
        if (canonical_skill(s) or s) in target_skills
    ]

    generator = "heuristic"
    model = ""

    if use_llm:
        summary_text, rewrites, model = _tailor_with_llm(document, job, analysis, profile.user_id)
        if summary_text or rewrites:
            generator = "llm"
            if summary_text:
                words = summary_text.split()
                if len(words) > MAX_SUMMARY_WORDS:
                    summary_text = " ".join(words[:MAX_SUMMARY_WORDS]) + "…"
                document.summary = ResumeBullet(text=summary_text)
                changes.append("Rewrote the summary for this role.")

            rewritten_count = 0
            for item in (*document.experiences, *document.projects):
                for bullet in item.bullets:
                    replacement = rewrites.get(bullet.text)
                    if replacement:
                        bullet.text = replacement
                        bullet.verified = False  # re-verified by the guard below
                        rewritten_count += 1
            if rewritten_count:
                changes.append(f"Reworded {rewritten_count} bullet(s) for this JD's vocabulary.")

    if document.summary is None or not document.summary.text:
        fallback = _fallback_summary(document, job, matched)
        if fallback:
            document.summary = ResumeBullet(text=fallback)
            changes.append("Generated a role-specific summary from your profile.")

    # The safety gate. Runs unconditionally, LLM or not.
    # The target job's own title/company are known-true context, so a tailored
    # summary may name them without being flagged as a fabricated entity.
    context_terms = frozenset(normalize_text(f"{job.title} {job.company}").split())
    document, report = guard_document(document, profile, context_terms=context_terms)

    if report.rejected_claims:
        changes.append(
            f"Removed {len(report.rejected_claims)} claim(s) that could not be traced "
            "to your verified profile."
        )

    plain_text = document_to_text(document)

    return TailoringResult(
        document=document,
        plain_text=plain_text,
        provenance=report,
        changes=changes,
        generator=generator,
        model=model,
    )

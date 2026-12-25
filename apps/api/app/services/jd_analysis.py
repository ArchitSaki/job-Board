"""JD Analysis.

Two implementations behind one interface:

* :func:`analyze_heuristic` — section-aware, taxonomy-driven extraction. Always
  available, costs nothing, and is what runs when no LLM is configured.
* :func:`analyze_with_llm` — strict structured output via tool use, used to
  improve recall of responsibilities and unusual requirement phrasings.

Results are cached per job in ``job_analyses`` so the LLM runs at most once per
posting.
"""

from __future__ import annotations

import re
import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.llm.client import get_llm_client
from app.models.enums import Seniority, SkillCategory
from app.models.job import Job, JobAnalysis
from app.services.normalization import (
    detect_seniority,
    parse_education_requirements,
    parse_experience_range,
    parse_graduation_years,
    parse_salary,
)
from app.services.taxonomy import canonical_skill, extract_roles, extract_skills, skill_category
from app.services.text import normalize_text, sentences, truncate

log = get_logger(__name__)

PROMPT_VERSION = "v1"

# Section headings seen across Greenhouse/Lever/Ashby/aggregator postings.
_SECTION_PATTERNS: dict[str, tuple[str, ...]] = {
    "requirements": (
        "requirements",
        "required skills",
        "what you need",
        "what you'll need",
        "who you are",
        "qualifications",
        "minimum qualifications",
        "basic qualifications",
        "must have",
        "must-have",
        "eligibility",
        "skills required",
        "technical skills",
    ),
    "preferred": (
        "preferred",
        "preferred qualifications",
        "nice to have",
        "nice-to-have",
        "bonus points",
        "good to have",
        "plus points",
        "desirable",
        "added advantage",
    ),
    "responsibilities": (
        "responsibilities",
        "what you will do",
        "what you'll do",
        "the role",
        "your role",
        "day to day",
        "day-to-day",
        "key responsibilities",
        "job description",
        "duties",
    ),
    "benefits": ("benefits", "perks", "what we offer", "compensation", "why join"),
    "about": ("about us", "about the company", "who we are", "our mission"),
}

_HEADING_RE = re.compile(r"^\s*([A-Z][A-Za-z0-9 ,'/&()-]{2,60})\s*:?\s*$")


def split_sections(description: str) -> dict[str, str]:
    """Split a JD into labelled sections.

    Unlabelled text lands in ``"body"``, which is still mined for skills.
    """
    if not description:
        return {}

    sections: dict[str, list[str]] = {"body": []}
    current = "body"

    for line in description.splitlines():
        stripped = line.strip()
        if not stripped:
            continue

        heading_text = ""
        match = _HEADING_RE.match(stripped)
        if match:
            heading_text = match.group(1)
        elif stripped.endswith(":") and len(stripped) < 70:
            heading_text = stripped.rstrip(":")

        if heading_text:
            normalized = normalize_text(heading_text)
            matched_section = next(
                (
                    name
                    for name, patterns in _SECTION_PATTERNS.items()
                    if any(p in normalized for p in patterns)
                ),
                None,
            )
            if matched_section:
                current = matched_section
                sections.setdefault(current, [])
                continue

        sections.setdefault(current, []).append(stripped)

    return {name: "\n".join(lines) for name, lines in sections.items() if lines}


def _bullets(text: str, limit: int = 12) -> list[str]:
    """Pull bullet-like lines out of a section, falling back to sentences."""
    lines = [
        re.sub(r"^[\-\*•●▪◦o]\s*", "", line).strip() for line in text.splitlines() if line.strip()
    ]
    bullets = [line for line in lines if 25 <= len(line) <= 350]
    if not bullets:
        bullets = [s for s in sentences(text) if 25 <= len(s) <= 350]
    return bullets[:limit]


def analyze_heuristic(job: Job) -> dict:
    """Deterministic JD analysis. No network, no cost, fully explainable."""
    description = job.description or ""
    sections = split_sections(description)

    required_text = "\n".join(
        sections.get(name, "") for name in ("requirements", "body") if sections.get(name)
    )
    preferred_text = sections.get("preferred", "")
    responsibilities_text = sections.get("responsibilities", "") or sections.get("body", "")

    # Skills in the "preferred" section are preferred, not required — this
    # distinction materially changes the match score, so it is worth the split.
    preferred_skills = extract_skills(preferred_text) if preferred_text else []
    required_skills = [s for s in extract_skills(required_text) if s not in preferred_skills]

    if not required_skills and not preferred_skills:
        required_skills = extract_skills(description)

    title_skills = extract_skills(job.title)
    for skill in title_skills:
        if skill not in required_skills:
            required_skills.insert(0, skill)
        if skill in preferred_skills:
            preferred_skills.remove(skill)

    soft_skills = [s for s in required_skills if skill_category(s) == SkillCategory.SOFT_SKILL]
    required_skills = [s for s in required_skills if s not in soft_skills]
    preferred_skills = [
        s for s in preferred_skills if skill_category(s) != SkillCategory.SOFT_SKILL
    ]

    experience_min, experience_max = parse_experience_range(description)
    required_experience: list[str] = []
    if experience_min is not None:
        if experience_max is not None:
            required_experience.append(f"{experience_min:g}-{experience_max:g} years experience")
        else:
            required_experience.append(f"{experience_min:g}+ years experience")

    salary_min, salary_max, currency, _ = parse_salary(description)
    salary_information: list[str] = []
    if salary_min:
        if salary_max:
            salary_information.append(f"{currency} {salary_min:,} - {salary_max:,} per year")
        else:
            salary_information.append(f"{currency} {salary_min:,}+ per year")

    graduation_years = parse_graduation_years(description)

    return {
        "role_type": extract_roles(f"{job.title} {description[:1500]}"),
        "seniority": detect_seniority(job.title, description).value,
        "required_skills": required_skills[:30],
        "preferred_skills": preferred_skills[:20],
        "required_experience": required_experience,
        "education_requirements": parse_education_requirements(description),
        "responsibilities": _bullets(responsibilities_text),
        "nice_to_have": _bullets(preferred_text, limit=8),
        "technical_keywords": sorted({*required_skills, *preferred_skills})[:40],
        "soft_skills": soft_skills[:10],
        "location_requirements": [job.location] if job.location else [],
        "salary_information": salary_information,
        "graduation_requirements": [f"{year} batch" for year in graduation_years],
        "application_deadline": None,
        "analyzer": "heuristic",
        "model": "",
    }


# --------------------------------------------------------------------- LLM
JD_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "role_type": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Role families, e.g. 'ML Engineer', 'Backend Engineer'.",
        },
        "seniority": {
            "type": "string",
            "enum": ["INTERN", "ENTRY", "MID", "SENIOR", "LEAD", "UNKNOWN"],
        },
        "required_skills": {"type": "array", "items": {"type": "string"}},
        "preferred_skills": {"type": "array", "items": {"type": "string"}},
        "required_experience": {"type": "array", "items": {"type": "string"}},
        "education_requirements": {"type": "array", "items": {"type": "string"}},
        "responsibilities": {"type": "array", "items": {"type": "string"}},
        "nice_to_have": {"type": "array", "items": {"type": "string"}},
        "technical_keywords": {"type": "array", "items": {"type": "string"}},
        "soft_skills": {"type": "array", "items": {"type": "string"}},
        "location_requirements": {"type": "array", "items": {"type": "string"}},
        "salary_information": {"type": "array", "items": {"type": "string"}},
        "graduation_requirements": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Graduation year/batch eligibility, e.g. '2027 batch'.",
        },
        "application_deadline": {
            "type": ["string", "null"],
            "description": "ISO date (YYYY-MM-DD) if the JD states a deadline, else null.",
        },
    },
    "required": [
        "role_type",
        "seniority",
        "required_skills",
        "preferred_skills",
        "responsibilities",
        "technical_keywords",
    ],
    "additionalProperties": False,
}

JD_SYSTEM_PROMPT = """You are a precise job-description analyst.

Extract only what the job description actually states. Never infer requirements
that are not written. If a field is not mentioned, return an empty array (or null
for the deadline).

Rules:
- Separate hard requirements from preferences. Anything under 'nice to have',
  'preferred', 'bonus' or 'good to have' belongs in preferred_skills.
- Use canonical technology names (Python, PostgreSQL, Kubernetes, PyTorch).
- responsibilities must be concise phrases taken from the description.
- graduation_requirements captures batch/year eligibility such as '2027 batch'.
"""


def analyze_with_llm(job: Job, user_id: uuid.UUID | None = None) -> dict | None:
    """Structured LLM analysis. Returns None whenever the model is unavailable."""
    client = get_llm_client()
    if not client.available:
        return None

    user_prompt = (
        f"Job title: {job.title}\n"
        f"Company: {job.company}\n"
        f"Location: {job.location}\n\n"
        f"Job description:\n{truncate(job.description, 12000)}"
    )

    result = client.structured(
        operation="jd_analysis",
        system=JD_SYSTEM_PROMPT,
        user=user_prompt,
        json_schema=JD_SCHEMA,
        tier="fast",
        user_id=user_id,
    )
    if not result.ok or not result.data:
        log.info("jd_analysis_llm_unavailable", job_id=str(job.id), error=result.error)
        return None

    data = dict(result.data)
    data["analyzer"] = "llm"
    data["model"] = result.model
    return data


def _merge(heuristic: dict, llm: dict | None) -> dict:
    """Union the two analyses, keeping deterministic parsing authoritative.

    The LLM adds recall (responsibilities, unusual phrasings); the heuristic
    keeps canonical skill naming and numeric parsing correct.
    """
    if not llm:
        return heuristic

    merged = dict(heuristic)
    merged["analyzer"] = "llm+heuristic"
    merged["model"] = llm.get("model", "")

    def _canonicalize(values: list) -> list[str]:
        result: list[str] = []
        for value in values or []:
            text = str(value).strip()
            if not text:
                continue
            canonical = canonical_skill(text) or text.title()
            if canonical not in result:
                result.append(canonical)
        return result

    llm_required = _canonicalize(llm.get("required_skills", []))
    llm_preferred = _canonicalize(llm.get("preferred_skills", []))

    # Union of skills, but a skill the LLM calls "preferred" is never promoted
    # to required — under-claiming a requirement is the safer error.
    required = list(dict.fromkeys([*heuristic["required_skills"], *llm_required]))
    preferred = list(dict.fromkeys([*heuristic["preferred_skills"], *llm_preferred]))
    required = [s for s in required if s not in llm_preferred or s in heuristic["required_skills"]]

    merged["required_skills"] = required[:30]
    merged["preferred_skills"] = [s for s in preferred if s not in required][:20]

    for key in (
        "role_type",
        "responsibilities",
        "nice_to_have",
        "soft_skills",
        "education_requirements",
        "location_requirements",
        "graduation_requirements",
        "required_experience",
        "salary_information",
    ):
        llm_values = [str(v).strip() for v in (llm.get(key) or []) if str(v).strip()]
        combined = list(dict.fromkeys([*merged.get(key, []), *llm_values]))
        merged[key] = combined[:20]

    merged["technical_keywords"] = sorted(
        {*merged["required_skills"], *merged["preferred_skills"]}
    )[:40]

    if heuristic["seniority"] == Seniority.UNKNOWN.value and llm.get("seniority"):
        merged["seniority"] = llm["seniority"]

    deadline = llm.get("application_deadline")
    if deadline:
        try:
            merged["application_deadline"] = date.fromisoformat(str(deadline)[:10])
        except ValueError:
            merged["application_deadline"] = None

    return merged


def analyze_job(
    session: Session,
    job: Job,
    *,
    user_id: uuid.UUID | None = None,
    use_llm: bool = True,
    force: bool = False,
) -> JobAnalysis:
    """Analyse a job, reusing the cached row unless ``force`` is set."""
    existing = session.execute(
        select(JobAnalysis).where(JobAnalysis.job_id == job.id)
    ).scalar_one_or_none()

    if existing is not None and not force:
        return existing

    heuristic = analyze_heuristic(job)
    llm = analyze_with_llm(job, user_id) if use_llm else None
    data = _merge(heuristic, llm)

    deadline = data.get("application_deadline")
    if isinstance(deadline, str):
        try:
            deadline = date.fromisoformat(deadline[:10])
        except ValueError:
            deadline = None

    fields = {
        "role_type": data.get("role_type", []),
        "seniority": data.get("seniority", Seniority.UNKNOWN.value),
        "required_skills": data.get("required_skills", []),
        "preferred_skills": data.get("preferred_skills", []),
        "required_experience": data.get("required_experience", []),
        "education_requirements": data.get("education_requirements", []),
        "responsibilities": data.get("responsibilities", []),
        "nice_to_have": data.get("nice_to_have", []),
        "technical_keywords": data.get("technical_keywords", []),
        "soft_skills": data.get("soft_skills", []),
        "location_requirements": data.get("location_requirements", []),
        "salary_information": data.get("salary_information", []),
        "graduation_requirements": data.get("graduation_requirements", []),
        "application_deadline": deadline,
        "analyzer": data.get("analyzer", "heuristic"),
        "model": data.get("model", ""),
        "prompt_version": PROMPT_VERSION,
    }

    if existing is None:
        existing = JobAnalysis(job_id=job.id, **fields)
        session.add(existing)
    else:
        for key, value in fields.items():
            setattr(existing, key, value)

    session.flush()
    return existing

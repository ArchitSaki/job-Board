"""Hybrid candidate-job matching.

Deliberately *not* an LLM-only scorer. The score is a weighted blend of
deterministic components:

======================  ======  =========================================
component               weight  basis
======================  ======  =========================================
skills                   0.35   taxonomy skill overlap, weighted by demand
experience               0.20   candidate years vs JD requirement
role                     0.15   role-family alignment + title similarity
education                0.10   degree + graduation-year eligibility
location                 0.05   preferred cities / remote compatibility
salary                   0.10   JD range vs minimum expectation
preference               0.05   employment type, excluded companies
semantic                 0.00*  embedding cosine (folded into skills/role)
======================  ======  =========================================

Weights are user-configurable (``preferences.match_weights``). When an LLM is
configured it contributes a small, bounded adjustment plus a written
explanation; it can never move a score by more than ``LLM_MAX_ADJUSTMENT``, so a
hallucinating model cannot fabricate a strong match.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.llm.client import get_llm_client
from app.llm.embeddings import get_embedder
from app.models.enums import EmploymentType, Recommendation, RemoteType, Seniority
from app.models.job import Job, JobAnalysis, JobMatch
from app.models.profile import CandidateProfile
from app.services.taxonomy import (
    canonical_location,
    canonical_skill,
    extract_roles,
    related_skills,
    skill_weight,
)
from app.services.text import normalize_company, normalize_text, truncate
from app.services.vector_math import cosine_similarity

log = get_logger(__name__)

DEFAULT_WEIGHTS: dict[str, float] = {
    "skills": 0.35,
    "experience": 0.20,
    "role": 0.15,
    "education": 0.10,
    "location": 0.05,
    "salary": 0.10,
    "preference": 0.05,
}

#: The most the LLM component may move a final score, in points.
LLM_MAX_ADJUSTMENT = 8.0

#: Credit given for a related-but-not-identical skill (e.g. TypeScript for JavaScript).
RELATED_SKILL_CREDIT = 0.5

RECOMMENDATION_THRESHOLDS: tuple[tuple[float, Recommendation], ...] = (
    (85.0, Recommendation.STRONG_APPLY),
    (70.0, Recommendation.APPLY),
    (55.0, Recommendation.MAYBE),
    (0.0, Recommendation.LOW_MATCH),
)


@dataclass
class CandidateSnapshot:
    """Flattened, query-free view of the candidate used by the scorer."""

    user_id: uuid.UUID
    skills: set[str] = field(default_factory=set)
    skill_years: dict[str, float] = field(default_factory=dict)
    years_of_experience: float = 0.0
    graduation_year: int | None = None
    degrees: list[str] = field(default_factory=list)
    target_roles: list[str] = field(default_factory=list)
    preferred_locations: list[str] = field(default_factory=list)
    remote_preference: RemoteType = RemoteType.UNKNOWN
    min_salary: int | None = None
    salary_currency: str = "INR"
    max_experience_years: float = 2.0
    employment_types: list[str] = field(default_factory=list)
    excluded_companies: set[str] = field(default_factory=set)
    weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    profile_text: str = ""
    embedding: list[float] | None = None

    @property
    def has_minimum_data(self) -> bool:
        """Matching is meaningless without skills or target roles."""
        return bool(self.skills or self.target_roles)


def build_candidate_snapshot(profile: CandidateProfile) -> CandidateSnapshot:
    """Project a profile (and its preferences) into a scoring snapshot."""
    snapshot = CandidateSnapshot(user_id=profile.user_id)

    for skill in profile.skills:
        if not skill.is_verified:
            continue
        canonical = canonical_skill(skill.name) or skill.name.strip().title()
        snapshot.skills.add(canonical)
        if skill.years:
            snapshot.skill_years[canonical] = max(
                snapshot.skill_years.get(canonical, 0.0), skill.years
            )

    # Technologies listed on experiences/projects count as evidence too.
    for experience in profile.experiences:
        for tech in experience.technologies or []:
            canonical = canonical_skill(str(tech))
            if canonical:
                snapshot.skills.add(canonical)
    for project in profile.projects:
        for tech in project.technologies or []:
            canonical = canonical_skill(str(tech))
            if canonical:
                snapshot.skills.add(canonical)

    snapshot.years_of_experience = profile.years_of_experience or 0.0
    snapshot.degrees = [e.degree for e in profile.educations if e.degree]

    graduation_years = [e.graduation_year for e in profile.educations if e.graduation_year]
    if graduation_years:
        snapshot.graduation_year = max(graduation_years)

    preference = profile.preference
    if preference is not None:
        snapshot.target_roles = list(preference.target_roles or [])
        snapshot.preferred_locations = [
            canonical_location(loc) for loc in (preference.locations or [])
        ]
        try:
            snapshot.remote_preference = RemoteType(preference.remote_preference)
        except ValueError:
            snapshot.remote_preference = RemoteType.UNKNOWN
        snapshot.min_salary = preference.min_salary
        snapshot.salary_currency = preference.salary_currency or "INR"
        snapshot.max_experience_years = preference.max_experience_years
        snapshot.employment_types = [str(t) for t in (preference.employment_types or [])]
        snapshot.excluded_companies = {
            normalize_company(c) for c in (preference.excluded_companies or [])
        }
        if preference.graduation_year:
            snapshot.graduation_year = preference.graduation_year
        weights = {
            k: float(v) for k, v in (preference.match_weights or {}).items() if v is not None
        }
        if weights:
            snapshot.weights = {**DEFAULT_WEIGHTS, **weights}

    snapshot.profile_text = _profile_text(profile, snapshot)
    return snapshot


def _profile_text(profile: CandidateProfile, snapshot: CandidateSnapshot) -> str:
    parts = [
        profile.headline,
        profile.summary,
        " ".join(sorted(snapshot.skills)),
        " ".join(f"{e.title} at {e.company}" for e in profile.experiences),
        " ".join(" ".join(str(r) for r in (e.responsibilities or [])) for e in profile.experiences),
        " ".join(f"{p.name} {p.description}" for p in profile.projects),
        " ".join(snapshot.target_roles),
    ]
    return truncate(" ".join(p for p in parts if p), 8000)


# ------------------------------------------------------------------ scoring
@dataclass
class ComponentResult:
    score: float
    strengths: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    concerns: list[str] = field(default_factory=list)


def score_skills(
    candidate: CandidateSnapshot, required: list[str], preferred: list[str]
) -> tuple[ComponentResult, list[str]]:
    """Demand-weighted skill coverage.

    Required skills carry full weight; preferred skills carry a third. A skill
    the candidate does not have but which is *related* to one they do have earns
    partial credit — never full credit, so the system cannot imply experience
    the candidate lacks.
    """
    if not required and not preferred:
        return (
            ComponentResult(0.5, concerns=["No skills could be extracted from this posting."]),
            [],
        )

    matched: list[str] = []
    missing: list[str] = []
    earned = 0.0
    total = 0.0

    for skill in required:
        weight = skill_weight(skill)
        total += weight
        if skill in candidate.skills:
            earned += weight
            matched.append(skill)
        elif any(r in candidate.skills for r in related_skills(skill)):
            earned += weight * RELATED_SKILL_CREDIT
            missing.append(skill)
        else:
            missing.append(skill)

    for skill in preferred:
        weight = skill_weight(skill) / 3.0
        total += weight
        if skill in candidate.skills:
            earned += weight
            matched.append(skill)

    score = earned / total if total else 0.0
    result = ComponentResult(
        score=score,
        strengths=[f"Has {s}" for s in matched[:8]],
        missing=missing[:10],
    )
    if len(missing) > len(required) * 0.6 and required:
        result.concerns.append(f"Missing {len(missing)} of {len(required)} required skills.")
    return result, matched


def score_experience(
    candidate: CandidateSnapshot, job: Job, analysis: JobAnalysis
) -> ComponentResult:
    """Compare candidate years against the JD requirement.

    Being *under* the requirement is penalised gently (many postings overstate
    it); being wildly under is penalised hard.
    """
    required_min = job.experience_min
    if required_min is None:
        for text in analysis.required_experience or []:
            digits = [int(d) for d in normalize_text(text).split() if d.isdigit()]
            if digits:
                required_min = float(min(digits))
                break

    if required_min is None:
        seniority = job.seniority or Seniority.UNKNOWN.value
        if seniority in (Seniority.INTERN.value, Seniority.ENTRY.value):
            return ComponentResult(1.0, strengths=["Posting targets entry-level candidates."])
        if seniority == Seniority.SENIOR.value:
            return ComponentResult(
                0.35, concerns=["Posting targets senior candidates; no explicit year requirement."]
            )
        if seniority == Seniority.LEAD.value:
            return ComponentResult(0.15, concerns=["Posting targets lead/principal level."])
        return ComponentResult(0.7)

    have = candidate.years_of_experience
    gap = required_min - have

    if gap <= 0:
        return ComponentResult(1.0, strengths=[f"Meets the {required_min:g}+ years requirement."])
    if gap <= 1:
        return ComponentResult(
            0.75, concerns=[f"JD asks for {required_min:g} years; you have {have:g}."]
        )
    if gap <= 2:
        return ComponentResult(
            0.5, concerns=[f"JD asks for {required_min:g} years; you have {have:g}."]
        )
    if gap <= 4:
        return ComponentResult(
            0.2, concerns=[f"JD asks for {required_min:g} years; you have {have:g}."]
        )
    return ComponentResult(
        0.05, concerns=[f"JD requires {required_min:g} years, well above your {have:g}."]
    )


def score_role(candidate: CandidateSnapshot, job: Job, analysis: JobAnalysis) -> ComponentResult:
    """Role-family alignment between target roles and the posting."""
    if not candidate.target_roles:
        return ComponentResult(0.6, concerns=["No target roles set in preferences."])

    job_roles = set(analysis.role_type or []) | set(extract_roles(job.title))
    target_roles = set()
    for role in candidate.target_roles:
        target_roles.add(role)
        target_roles.update(extract_roles(role))

    if job_roles & target_roles:
        overlap = sorted(job_roles & target_roles)
        return ComponentResult(1.0, strengths=[f"Role matches your target: {', '.join(overlap)}."])

    # Fall back to token overlap between the title and the target role list.
    title_tokens = set(normalize_text(job.title).split())
    target_tokens = {t for role in candidate.target_roles for t in normalize_text(role).split()}
    overlap_tokens = title_tokens & target_tokens
    if overlap_tokens:
        return ComponentResult(
            0.6, strengths=[f"Title overlaps your targets ({', '.join(sorted(overlap_tokens))})."]
        )

    return ComponentResult(0.2, concerns=[f"'{job.title}' is outside your target roles."])


def score_education(
    candidate: CandidateSnapshot, job: Job, analysis: JobAnalysis
) -> ComponentResult:
    """Degree fit and graduation-year eligibility.

    A batch-year mismatch is the single most common hard blocker in Indian
    campus hiring, so it is called out explicitly.
    """
    result = ComponentResult(1.0)

    required_years = list(job.graduation_years or [])
    for text in analysis.graduation_requirements or []:
        for token in normalize_text(text).split():
            if token.isdigit() and len(token) == 4:
                required_years.append(int(token))

    if required_years and candidate.graduation_year:
        if candidate.graduation_year in required_years:
            result.strengths.append(f"Eligible: {candidate.graduation_year} batch is accepted.")
        else:
            result.score = 0.0
            result.concerns.append(
                f"Requires {'/'.join(str(y) for y in sorted(set(required_years)))} batch; "
                f"you graduate in {candidate.graduation_year}."
            )
            result.missing.append("Graduation year eligibility")
            return result

    required_degrees = [normalize_text(d) for d in (analysis.education_requirements or [])]
    if required_degrees and candidate.degrees:
        candidate_degrees = " ".join(normalize_text(d) for d in candidate.degrees)
        if any(d in candidate_degrees or candidate_degrees in d for d in required_degrees):
            result.strengths.append("Degree requirement satisfied.")
        elif any("phd" in d for d in required_degrees):
            result.score = 0.3
            result.concerns.append("Posting asks for a PhD.")
        elif any("master" in d or "m.tech" in d or "mtech" in d for d in required_degrees):
            result.score = 0.6
            result.concerns.append("Posting prefers a master's degree.")

    return result


def score_location(candidate: CandidateSnapshot, job: Job) -> ComponentResult:
    """Location and remote-mode compatibility."""
    try:
        job_remote = RemoteType(job.remote_type)
    except ValueError:
        job_remote = RemoteType.UNKNOWN

    if job_remote == RemoteType.REMOTE:
        if candidate.remote_preference in (
            RemoteType.REMOTE,
            RemoteType.UNKNOWN,
            RemoteType.HYBRID,
        ):
            return ComponentResult(1.0, strengths=["Remote role."])
        return ComponentResult(0.7, strengths=["Remote role."])

    if not candidate.preferred_locations:
        return ComponentResult(0.7)

    job_location = canonical_location(job.location)
    if not job_location:
        return ComponentResult(0.6, concerns=["Location not specified in the posting."])

    # Note: a "Remote" entry in preferred locations is deliberately *not* treated
    # as a wildcard here — that case is handled by the remote branch above.
    # Otherwise wanting remote work would make every on-site city score perfectly.
    if job_location in candidate.preferred_locations:
        return ComponentResult(1.0, strengths=[f"Located in {job_location}."])

    if job.country and job.country != "India" and "India" not in candidate.preferred_locations:
        return ComponentResult(
            0.15, concerns=[f"Role is in {job.country}, outside your preferred locations."]
        )

    if job_remote == RemoteType.HYBRID:
        return ComponentResult(
            0.4, concerns=[f"Hybrid role in {job_location} (not a preferred city)."]
        )

    return ComponentResult(0.25, concerns=[f"{job_location} is not in your preferred locations."])


def score_salary(candidate: CandidateSnapshot, job: Job) -> ComponentResult:
    """Compare the posting's range against the candidate's floor.

    Most postings omit salary. An unknown salary must not be treated as a
    failure, so it scores neutral and says so.
    """
    if not candidate.min_salary:
        return ComponentResult(0.75)

    if not job.salary_min and not job.salary_max:
        return ComponentResult(0.6, concerns=["Salary not disclosed in the posting."])

    if (job.salary_currency or candidate.salary_currency) != candidate.salary_currency:
        return ComponentResult(
            0.6,
            concerns=[
                f"Salary quoted in {job.salary_currency}; your floor is in "
                f"{candidate.salary_currency}. Not compared."
            ],
        )

    offered = job.salary_max or job.salary_min or 0
    if offered >= candidate.min_salary:
        return ComponentResult(1.0, strengths=[f"Pay meets your floor ({offered:,})."])

    ratio = offered / candidate.min_salary
    if ratio >= 0.85:
        return ComponentResult(0.7, concerns=["Pay is slightly below your minimum."])
    if ratio >= 0.7:
        return ComponentResult(0.4, concerns=["Pay is meaningfully below your minimum."])
    return ComponentResult(0.1, concerns=[f"Pay ({offered:,}) is far below your minimum."])


def score_preference(candidate: CandidateSnapshot, job: Job) -> ComponentResult:
    """Employment-type fit and company exclusions."""
    result = ComponentResult(1.0)

    if (
        candidate.excluded_companies
        and normalize_company(job.company) in candidate.excluded_companies
    ):
        result.score = 0.0
        result.concerns.append(f"{job.company} is on your excluded list.")
        return result

    if candidate.employment_types:
        wanted = {str(t).upper() for t in candidate.employment_types}
        job_type = (job.employment_type or EmploymentType.UNKNOWN.value).upper()
        if job_type != EmploymentType.UNKNOWN.value and job_type not in wanted:
            result.score = 0.35
            result.concerns.append(
                f"Employment type is {job_type.replace('_', ' ').title()}, "
                "which is not in your preferences."
            )
    return result


def score_semantic(candidate: CandidateSnapshot, job: Job) -> float:
    """Embedding cosine between the profile and the posting, 0..1."""
    if job.embedding is None:
        return 0.0
    if candidate.embedding is None:
        if not candidate.profile_text:
            return 0.0
        candidate.embedding = get_embedder().embed_one(candidate.profile_text)
    return cosine_similarity(candidate.embedding, job.embedding)


# ----------------------------------------------------------- hard eligibility
def check_eligibility(
    candidate: CandidateSnapshot, job: Job, components: dict[str, ComponentResult]
) -> str:
    """Return a blocking reason, or an empty string when eligible."""
    if components["education"].score == 0.0 and components["education"].concerns:
        return components["education"].concerns[0]
    if components["preference"].score == 0.0 and components["preference"].concerns:
        return components["preference"].concerns[0]
    if job.experience_min is not None and job.experience_min - candidate.years_of_experience >= 5:
        return (
            f"Requires {job.experience_min:g}+ years of experience; "
            f"you have {candidate.years_of_experience:g}."
        )
    return ""


# ------------------------------------------------------------------- LLM pass
MATCH_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "adjustment": {
            "type": "number",
            "description": (
                "Points to add or subtract from the deterministic score, between -8 and 8."
            ),
        },
        "explanation": {
            "type": "string",
            "description": "Two or three sentences explaining the fit, in second person.",
        },
        "additional_strengths": {"type": "array", "items": {"type": "string"}},
        "additional_concerns": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "number", "description": "0 to 1."},
    },
    "required": ["adjustment", "explanation", "confidence"],
    "additionalProperties": False,
}

MATCH_SYSTEM_PROMPT = """You review an already-computed candidate-job match.

A deterministic engine has scored the match. Your job is to sanity-check it and
write a short explanation.

Rules:
- Never claim the candidate has a skill that is not in their listed skills.
- Your `adjustment` must be between -8 and +8 points and must be justified by
  something concrete in the inputs.
- If the deterministic score looks right, return adjustment 0.
- Write the explanation in second person ("You match ...").
- Be honest about gaps. Do not flatter.
"""


def _llm_pass(
    candidate: CandidateSnapshot,
    job: Job,
    analysis: JobAnalysis,
    base_score: float,
    matched_skills: list[str],
    missing: list[str],
) -> tuple[float, str, list[str], list[str], float, str]:
    """Bounded LLM review.

    Returns ``(adjustment, explanation, strengths, concerns, confidence, model)``.
    """
    client = get_llm_client()
    if not client.available:
        return 0.0, "", [], [], 0.0, ""

    user_prompt = (
        f"Deterministic score: {base_score:.1f}/100\n\n"
        f"Candidate skills: {', '.join(sorted(candidate.skills)) or 'none listed'}\n"
        f"Candidate experience: {candidate.years_of_experience:g} years\n"
        f"Target roles: {', '.join(candidate.target_roles) or 'not set'}\n"
        f"Graduation year: {candidate.graduation_year or 'not set'}\n\n"
        f"Job: {job.title} at {job.company} ({job.location})\n"
        f"Required skills: {', '.join(analysis.required_skills) or 'none extracted'}\n"
        f"Preferred skills: {', '.join(analysis.preferred_skills) or 'none extracted'}\n"
        f"Experience required: {job.experience_min or 'unspecified'}\n\n"
        f"Skills matched: {', '.join(matched_skills) or 'none'}\n"
        f"Skills missing: {', '.join(missing) or 'none'}\n\n"
        f"Job description excerpt:\n{truncate(job.description, 4000)}"
    )

    result = client.structured(
        operation="job_match",
        system=MATCH_SYSTEM_PROMPT,
        user=user_prompt,
        json_schema=MATCH_SCHEMA,
        tier="fast",
        user_id=candidate.user_id,
    )
    if not result.ok or not result.data:
        return 0.0, "", [], [], 0.0, ""

    data = result.data
    adjustment = float(data.get("adjustment") or 0.0)
    adjustment = max(-LLM_MAX_ADJUSTMENT, min(LLM_MAX_ADJUSTMENT, adjustment))

    # Guard: the model may not credit skills the candidate has not listed.
    strengths = [
        s
        for s in (data.get("additional_strengths") or [])
        if not _mentions_unlisted_skill(str(s), candidate.skills)
    ]
    concerns = [str(c) for c in (data.get("additional_concerns") or [])][:5]
    confidence = max(0.0, min(1.0, float(data.get("confidence") or 0.5)))

    return (
        adjustment,
        str(data.get("explanation") or ""),
        strengths[:5],
        concerns,
        confidence,
        result.model,
    )


def _mentions_unlisted_skill(text: str, owned: set[str]) -> bool:
    """Drop any 'strength' that credits the candidate with a skill they lack."""
    from app.services.taxonomy import extract_skills  # noqa: PLC0415 - avoids import cycle

    return any(skill not in owned for skill in extract_skills(text))


# ------------------------------------------------------------------ orchestration
def _explain(
    score: float,
    job: Job,
    matched: list[str],
    missing: list[str],
    concerns: list[str],
) -> str:
    """Deterministic explanation, used when no LLM is configured."""
    parts = [f"Overall match {score:.0f}/100 for {job.title} at {job.company}."]
    if matched:
        parts.append(f"You match on {', '.join(matched[:6])}.")
    if missing:
        parts.append(f"The posting also asks for {', '.join(missing[:4])}.")
    if concerns:
        parts.append(concerns[0])
    return " ".join(parts)


def compute_match(
    candidate: CandidateSnapshot,
    job: Job,
    analysis: JobAnalysis,
    *,
    use_llm: bool = True,
) -> dict:
    """Score one job for one candidate. Pure function over its inputs."""
    required = list(analysis.required_skills or [])
    preferred = list(analysis.preferred_skills or [])

    skills_result, matched_skills = score_skills(candidate, required, preferred)
    components: dict[str, ComponentResult] = {
        "skills": skills_result,
        "experience": score_experience(candidate, job, analysis),
        "role": score_role(candidate, job, analysis),
        "education": score_education(candidate, job, analysis),
        "location": score_location(candidate, job),
        "salary": score_salary(candidate, job),
        "preference": score_preference(candidate, job),
    }

    weights = {k: candidate.weights.get(k, DEFAULT_WEIGHTS[k]) for k in DEFAULT_WEIGHTS}
    total_weight = sum(weights.values()) or 1.0

    base_score = (sum(components[key].score * weights[key] for key in weights) / total_weight) * 100

    # Semantic similarity nudges the score by at most 5 points, and only upward
    # when the lexical signal already agrees.
    semantic = score_semantic(candidate, job)
    semantic_bonus = (semantic - 0.5) * 10 if semantic else 0.0
    semantic_bonus = max(-3.0, min(5.0, semantic_bonus))
    base_score = max(0.0, min(100.0, base_score + semantic_bonus))

    strengths = [s for c in components.values() for s in c.strengths]
    missing = list(dict.fromkeys(s for c in components.values() for s in c.missing))
    concerns = [c for comp in components.values() for c in comp.concerns]

    blocking_reason = check_eligibility(candidate, job, components)

    adjustment = 0.0
    explanation = ""
    confidence = 0.6 if candidate.has_minimum_data else 0.3
    model = ""
    scorer = "hybrid-deterministic"

    if use_llm and not blocking_reason:
        adjustment, llm_explanation, llm_strengths, llm_concerns, llm_confidence, model = _llm_pass(
            candidate, job, analysis, base_score, matched_skills, missing
        )
        if llm_explanation:
            explanation = llm_explanation
            strengths.extend(llm_strengths)
            concerns.extend(llm_concerns)
            confidence = max(confidence, llm_confidence)
            scorer = "hybrid-llm"

    final_score = max(0.0, min(100.0, base_score + adjustment))

    if blocking_reason:
        recommendation = Recommendation.NOT_ELIGIBLE
        final_score = min(final_score, 35.0)
        if blocking_reason not in concerns:
            concerns.insert(0, blocking_reason)
    else:
        recommendation = next(
            rec for threshold, rec in RECOMMENDATION_THRESHOLDS if final_score >= threshold
        )

    if not candidate.has_minimum_data:
        confidence = min(confidence, 0.3)
        concerns.append("Add skills and target roles to your profile for a reliable score.")

    if not explanation:
        explanation = _explain(final_score, job, matched_skills, missing, concerns)

    return {
        "match_score": round(final_score, 2),
        "recommendation": recommendation.value,
        "confidence": round(confidence, 2),
        "component_scores": {
            **{k: round(v.score, 4) for k, v in components.items()},
            "semantic": round(semantic, 4),
        },
        "weights_used": weights,
        "strengths": list(dict.fromkeys(strengths))[:12],
        "missing_requirements": missing[:12],
        "concerns": list(dict.fromkeys(concerns))[:8],
        "matched_skills": matched_skills[:20],
        "explanation": explanation,
        "scorer": scorer,
        "model": model,
    }


def upsert_match(
    session: Session,
    candidate: CandidateSnapshot,
    job: Job,
    analysis: JobAnalysis,
    *,
    use_llm: bool = True,
) -> JobMatch:
    """Compute and persist a match, then apply ranking boosts."""
    data = compute_match(candidate, job, analysis, use_llm=use_llm)

    match = session.execute(
        select(JobMatch).where(JobMatch.user_id == candidate.user_id, JobMatch.job_id == job.id)
    ).scalar_one_or_none()

    if match is None:
        match = JobMatch(user_id=candidate.user_id, job_id=job.id, **data)
        session.add(match)
    else:
        for key, value in data.items():
            setattr(match, key, value)

    match.rank_score = compute_rank_score(match, job)
    session.flush()
    return match


# --------------------------------------------------------------------- ranking
FRESHNESS_HALF_LIFE_DAYS = 14.0


def compute_rank_score(match: JobMatch, job: Job) -> float:
    """Blend match quality with freshness, salary transparency and role fit.

    Ranking is intentionally separate from ``match_score`` so the displayed
    score stays a pure statement of fit while the ordering can favour, say, a
    fresher posting among equally-good matches.
    """
    score = match.match_score

    reference = job.posting_date or job.created_at
    if reference is not None:
        if reference.tzinfo is None:
            reference = reference.replace(tzinfo=UTC)
        age_days = max(0.0, (datetime.now(UTC) - reference).total_seconds() / 86400)
        freshness = 0.5 ** (age_days / FRESHNESS_HALF_LIFE_DAYS)
        score += freshness * 6.0

    # Reward postings that disclose pay — they are actionable.
    if job.salary_min or job.salary_max:
        score += 2.0

    # First-party company boards link straight to the real application form.
    if job.source in ("greenhouse", "lever", "ashby"):
        score += 2.0

    if match.recommendation == Recommendation.NOT_ELIGIBLE.value:
        score -= 25.0

    return round(max(0.0, min(120.0, score)), 2)

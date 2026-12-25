"""Provenance guard — the enforcement mechanism for the resume safety rule.

Prompting a model to "not invent things" is not a control. This module is the
control: **after** generation, every claim in a resume is checked against the
candidate profile, and anything that cannot be traced is removed and recorded.

A claim is accepted only when all three hold:

1. **Skill containment** — every technology named in the claim is either in the
   candidate's verified skill set or present in the source statement it was
   derived from.
2. **Metric containment** — every number in the claim appears in the source
   statement. Invented metrics ("improved latency by 40%") are the most damaging
   kind of resume fabrication, so they are rejected outright.
3. **Lexical grounding** — the claim is similar enough to a specific source
   statement that it is plausibly a rewrite of it rather than a new assertion.

The guard is deliberately strict; a dropped-but-true bullet is a minor loss,
whereas a kept-but-false bullet is a serious one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from app.core.logging import get_logger
from app.models.enums import ProvenanceType
from app.models.profile import CandidateProfile
from app.schemas.resume import (
    ProvenanceReport,
    RejectedClaim,
    ResumeBullet,
    ResumeDocument,
)
from app.services.taxonomy import canonical_skill, extract_skills
from app.services.text import normalize_text, truncate

log = get_logger(__name__)

#: Minimum rewrite similarity to a single source statement.
SIMILARITY_THRESHOLD = 55.0
#: Summary lines are compared against the whole profile, so they need less.
SUMMARY_SIMILARITY_THRESHOLD = 25.0

_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*\s*(?:%|percent|x|k|m|bn|million|billion)?", re.IGNORECASE)

#: Numbers that carry no factual claim (years in dates, list counts).
_INNOCUOUS_NUMBERS = frozenset({"1", "2", "3", "4", "5", "24", "7", "0"})

#: Proper nouns — company names, universities, product names. A capitalised
#: token that appears nowhere in the profile is almost always an invention.
_PROPER_NOUN_RE = re.compile(r"\b[A-Z][A-Za-z0-9+#.\-]{1,}\b")

#: Qualification words. Claiming one the candidate does not hold is severe, so
#: these are checked case-insensitively rather than relying on capitalisation.
_CREDENTIAL_TERMS = frozenset(
    [
        "phd",
        "doctorate",
        "mba",
        "mtech",
        "btech",
        "bachelor",
        "bachelors",
        "master",
        "masters",
        "bsc",
        "msc",
        "bca",
        "mca",
        "diploma",
        "certified",
        "certification",
        "licensed",
    ]
)

#: Capitalised words that are ordinary English, not entities.
_COMMON_CAPITALISED = frozenset(
    [
        "a",
        "an",
        "the",
        "i",
        "and",
        "or",
        "but",
        "for",
        "with",
        "using",
        "to",
        "of",
        "in",
        "on",
        "at",
        "by",
        "from",
        "as",
        "into",
        "over",
        "built",
        "build",
        "designed",
        "design",
        "developed",
        "develop",
        "implemented",
        "implement",
        "created",
        "create",
        "engineered",
        "engineer",
        "led",
        "lead",
        "delivered",
        "deliver",
        "improved",
        "improve",
        "reduced",
        "reduce",
        "optimised",
        "optimized",
        "optimise",
        "optimize",
        "automated",
        "automate",
        "shipped",
        "ship",
        "owned",
        "own",
        "maintained",
        "maintain",
        "integrated",
        "integrate",
        "migrated",
        "migrate",
        "refactored",
        "refactor",
        "architected",
        "architect",
        "deployed",
        "deploy",
        "launched",
        "launch",
        "scaled",
        "scale",
        "wrote",
        "write",
        "collaborated",
        "collaborate",
        "researched",
        "research",
        "analysed",
        "analyzed",
        "analyse",
        "analyze",
        "present",
        "current",
        "team",
        "teams",
        "project",
        "projects",
        "system",
        "systems",
        "pipeline",
        "pipelines",
        "service",
        "services",
        "platform",
        "application",
        "applications",
        "data",
        "model",
        "models",
    ]
)


@dataclass
class SourceStatement:
    """One verified fact from the candidate profile."""

    text: str
    source_type: ProvenanceType
    source_id: str
    normalized: str = ""
    skills: frozenset[str] = frozenset()
    numbers: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        self.normalized = normalize_text(self.text)
        self.skills = frozenset(extract_skills(self.text))
        self.numbers = frozenset(_extract_numbers(self.text))


def _extract_numbers(text: str) -> list[str]:
    """Normalised numeric tokens, ignoring innocuous ones."""
    found: list[str] = []
    for raw in _NUMBER_RE.findall(text or ""):
        token = normalize_text(raw).replace(" ", "").replace(",", "")
        if not token:
            continue
        digits = re.sub(r"[^\d.]", "", token)
        if not digits or digits in _INNOCUOUS_NUMBERS:
            continue
        found.append(token)
    return found


def extract_proper_nouns(text: str) -> set[str]:
    """Capitalised entity-like tokens, ignoring sentence-initial words.

    The first token of a sentence is capitalised for grammatical reasons, so it
    carries no entity signal and is skipped.
    """
    found: set[str] = set()
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+", text or ""):
        tokens = sentence.strip().split()
        for index, raw in enumerate(tokens):
            token = raw.strip(".,;:()[]{}\"'")
            if index == 0 or not token or not _PROPER_NOUN_RE.fullmatch(token):
                continue
            normalized = normalize_text(token)
            if not normalized or normalized in _COMMON_CAPITALISED:
                continue
            found.add(normalized)
    return found


def extract_credentials(text: str) -> set[str]:
    tokens = set(normalize_text(text).replace(".", "").split())
    return tokens & _CREDENTIAL_TERMS


@dataclass
class VerifiedCorpus:
    """All statements the candidate has verified, indexed for lookup."""

    statements: list[SourceStatement] = field(default_factory=list)
    skills: frozenset[str] = frozenset()
    #: Full-profile text, used to ground the summary line.
    profile_text: str = ""
    #: Every normalised token appearing anywhere in the profile.
    vocabulary: frozenset[str] = frozenset()

    def best_match(self, text: str) -> tuple[SourceStatement | None, float]:
        """Find the source statement a claim was most plausibly derived from."""
        normalized = normalize_text(text)
        if not normalized:
            return None, 0.0
        best: SourceStatement | None = None
        best_score = 0.0
        for statement in self.statements:
            if not statement.normalized:
                continue
            score = max(
                fuzz.token_set_ratio(normalized, statement.normalized),
                fuzz.partial_ratio(normalized, statement.normalized),
            )
            if score > best_score:
                best, best_score = statement, score
        return best, best_score


def build_corpus(profile: CandidateProfile) -> VerifiedCorpus:
    """Collect every verified statement from a candidate profile."""
    statements: list[SourceStatement] = []

    for experience in profile.experiences:
        source_id = str(experience.id)
        header = f"{experience.title} at {experience.company}"
        statements.append(SourceStatement(header, ProvenanceType.EXPERIENCE, source_id))
        for text in [*(experience.responsibilities or []), *(experience.achievements or [])]:
            if str(text).strip():
                statements.append(SourceStatement(str(text), ProvenanceType.EXPERIENCE, source_id))
        if experience.technologies:
            statements.append(
                SourceStatement(
                    f"{header} using {', '.join(str(t) for t in experience.technologies)}",
                    ProvenanceType.EXPERIENCE,
                    source_id,
                )
            )

    for project in profile.projects:
        source_id = str(project.id)
        statements.append(
            SourceStatement(
                f"{project.name}. {project.description}", ProvenanceType.PROJECT, source_id
            )
        )
        if project.architecture:
            statements.append(
                SourceStatement(project.architecture, ProvenanceType.PROJECT, source_id)
            )
        for text in [*(project.responsibilities or []), *(project.outcomes or [])]:
            if str(text).strip():
                statements.append(SourceStatement(str(text), ProvenanceType.PROJECT, source_id))
        if project.technologies:
            statements.append(
                SourceStatement(
                    f"{project.name} built with {', '.join(str(t) for t in project.technologies)}",
                    ProvenanceType.PROJECT,
                    source_id,
                )
            )

    for education in profile.educations:
        statements.append(
            SourceStatement(
                f"{education.degree} {education.branch} from {education.college} "
                f"{education.university} graduating {education.graduation_year or ''}",
                ProvenanceType.EDUCATION,
                str(education.id),
            )
        )

    for certification in profile.certifications:
        statements.append(
            SourceStatement(
                f"{certification.name} issued by {certification.issuer}",
                ProvenanceType.CERTIFICATION,
                str(certification.id),
            )
        )

    for achievement in profile.achievements:
        statements.append(
            SourceStatement(
                f"{achievement.title}. {achievement.description}",
                ProvenanceType.ACHIEVEMENT,
                str(achievement.id),
            )
        )

    verified_skills: set[str] = set()
    for skill in profile.skills:
        if not skill.is_verified:
            continue
        canonical = canonical_skill(skill.name) or skill.name.strip().title()
        verified_skills.add(canonical)
        statements.append(SourceStatement(skill.name, ProvenanceType.SKILL, str(skill.id)))

    # Technologies attached to verified experiences/projects are verified too.
    for experience in profile.experiences:
        for tech in experience.technologies or []:
            canonical = canonical_skill(str(tech))
            if canonical:
                verified_skills.add(canonical)
    for project in profile.projects:
        for tech in project.technologies or []:
            canonical = canonical_skill(str(tech))
            if canonical:
                verified_skills.add(canonical)

    if profile.summary:
        statements.append(SourceStatement(profile.summary, ProvenanceType.PROFILE, str(profile.id)))
    if profile.headline:
        statements.append(
            SourceStatement(profile.headline, ProvenanceType.PROFILE, str(profile.id))
        )

    profile_text = " ".join(s.text for s in statements)
    vocabulary = set(normalize_text(profile_text).replace(".", " ").split())
    for skill in verified_skills:
        vocabulary.update(normalize_text(skill).split())

    return VerifiedCorpus(
        statements=statements,
        skills=frozenset(verified_skills),
        profile_text=profile_text,
        vocabulary=frozenset(vocabulary),
    )


@dataclass
class ClaimVerdict:
    accepted: bool
    source_type: ProvenanceType = ProvenanceType.UNVERIFIED
    source_id: str = ""
    similarity: float = 0.0
    reason: str = ""
    closest_source: str = ""


def verify_claim(
    corpus: VerifiedCorpus,
    text: str,
    *,
    expected_source_id: str = "",
    is_summary: bool = False,
    context_terms: frozenset[str] = frozenset(),
) -> ClaimVerdict:
    """Check one claim against the verified corpus.

    ``context_terms`` holds normalised tokens that are known-true but are not
    candidate facts — the target job's title and company. They are allowed to
    appear in a tailored summary without being treated as fabrications.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return ClaimVerdict(False, reason="Empty claim.")

    # 1. Skill containment — no crediting the candidate with unlisted technologies.
    claimed_skills = set(extract_skills(cleaned))
    unlisted = claimed_skills - set(corpus.skills)

    statement, similarity = corpus.best_match(cleaned)
    if statement is not None:
        unlisted -= set(statement.skills)

    if unlisted:
        return ClaimVerdict(
            False,
            similarity=similarity,
            reason=(
                "Claims technologies not present in your profile: " + ", ".join(sorted(unlisted))
            ),
            closest_source=truncate(statement.text, 160) if statement else "",
        )

    # 2. Credential containment — never claim a qualification the profile lacks.
    unheld = extract_credentials(cleaned) - extract_credentials(corpus.profile_text)
    if unheld:
        return ClaimVerdict(
            False,
            similarity=similarity,
            reason=(
                "Claims a qualification not present in your profile: " + ", ".join(sorted(unheld))
            ),
            closest_source=truncate(statement.text, 160) if statement else "",
        )

    # 3. Entity containment — no invented employers, institutions or products.
    allowed = corpus.vocabulary | context_terms
    invented = {noun for noun in extract_proper_nouns(cleaned) if noun not in allowed}
    if invented:
        return ClaimVerdict(
            False,
            similarity=similarity,
            reason=(
                "Mentions organisations or entities not in your profile: "
                + ", ".join(sorted(invented))
            ),
            closest_source=truncate(statement.text, 160) if statement else "",
        )

    # 4. Metric containment — no invented numbers.
    claimed_numbers = set(_extract_numbers(cleaned))
    if claimed_numbers:
        supported = set(statement.numbers) if statement else set()
        if not claimed_numbers <= supported:
            invented = claimed_numbers - supported
            return ClaimVerdict(
                False,
                similarity=similarity,
                reason="Contains metrics not present in your profile: "
                + ", ".join(sorted(invented)),
                closest_source=truncate(statement.text, 160) if statement else "",
            )

    # 5. Lexical grounding.
    threshold = SUMMARY_SIMILARITY_THRESHOLD if is_summary else SIMILARITY_THRESHOLD
    if is_summary:
        similarity = max(
            similarity,
            fuzz.token_set_ratio(normalize_text(cleaned), normalize_text(corpus.profile_text)),
        )

    if statement is None or similarity < threshold:
        return ClaimVerdict(
            False,
            similarity=similarity,
            reason=(
                f"Not traceable to any verified profile entry (best similarity {similarity:.0f}%)."
            ),
            closest_source=truncate(statement.text, 160) if statement else "",
        )

    # Prefer the item the bullet was generated for, when it also supports the claim.
    source_type = statement.source_type
    source_id = statement.source_id
    if expected_source_id:
        for candidate in corpus.statements:
            if candidate.source_id != expected_source_id:
                continue
            score = fuzz.token_set_ratio(normalize_text(cleaned), candidate.normalized)
            if score >= threshold:
                source_type, source_id, similarity = (
                    candidate.source_type,
                    candidate.source_id,
                    max(similarity, score),
                )
                break

    return ClaimVerdict(
        True,
        source_type=source_type,
        source_id=source_id,
        similarity=round(similarity, 1),
        closest_source=truncate(statement.text, 160),
    )


def _guard_bullets(
    corpus: VerifiedCorpus,
    bullets: list[ResumeBullet],
    section: str,
    expected_source_id: str,
    report: ProvenanceReport,
    context_terms: frozenset[str] = frozenset(),
) -> list[ResumeBullet]:
    kept: list[ResumeBullet] = []
    for bullet in bullets:
        report.total_claims += 1
        verdict = verify_claim(
            corpus,
            bullet.text,
            expected_source_id=expected_source_id,
            context_terms=context_terms,
        )
        if verdict.accepted:
            bullet.source_type = verdict.source_type
            bullet.source_id = verdict.source_id
            bullet.verified = True
            bullet.similarity = verdict.similarity
            report.verified_claims += 1
            kept.append(bullet)
        else:
            report.rejected_claims.append(
                RejectedClaim(
                    text=bullet.text,
                    reason=verdict.reason,
                    section=section,
                    closest_source=verdict.closest_source,
                    similarity=verdict.similarity,
                )
            )
    return kept


def guard_document(
    document: ResumeDocument,
    profile: CandidateProfile,
    *,
    context_terms: frozenset[str] = frozenset(),
) -> tuple[ResumeDocument, ProvenanceReport]:
    """Strip every untraceable claim from ``document``.

    Returns the cleaned document and a report of what was removed. The caller
    persists the report so the user can see exactly what the AI tried to add.

    ``context_terms`` are known-true, non-candidate tokens (the target job's
    title and company) that a tailored summary may legitimately mention.
    """
    corpus = build_corpus(profile)
    report = ProvenanceReport()

    if document.summary is not None:
        report.total_claims += 1
        verdict = verify_claim(
            corpus, document.summary.text, is_summary=True, context_terms=context_terms
        )
        if verdict.accepted:
            document.summary.source_type = verdict.source_type
            document.summary.source_id = verdict.source_id
            document.summary.verified = True
            document.summary.similarity = verdict.similarity
            report.verified_claims += 1
        else:
            report.rejected_claims.append(
                RejectedClaim(
                    text=document.summary.text,
                    reason=verdict.reason,
                    section="summary",
                    closest_source=verdict.closest_source,
                    similarity=verdict.similarity,
                )
            )
            document.summary = None

    for experience in document.experiences:
        experience.bullets = _guard_bullets(
            corpus,
            experience.bullets,
            f"experience:{experience.company}",
            experience.source_id,
            report,
            context_terms,
        )

    for project in document.projects:
        project.bullets = _guard_bullets(
            corpus,
            project.bullets,
            f"project:{project.name}",
            project.source_id,
            report,
            context_terms,
        )

    # Skills sections may only list verified skills.
    for group in document.skill_groups:
        allowed: list[str] = []
        for skill in group.skills:
            report.total_claims += 1
            canonical = canonical_skill(skill) or skill.strip().title()
            if canonical in corpus.skills or skill in corpus.skills:
                allowed.append(skill)
                report.verified_claims += 1
            else:
                report.rejected_claims.append(
                    RejectedClaim(
                        text=skill,
                        reason="Skill is not in your verified profile skills.",
                        section=f"skills:{group.category}",
                    )
                )
        group.skills = allowed
    document.skill_groups = [g for g in document.skill_groups if g.skills]

    if report.rejected_claims:
        log.info(
            "provenance_guard_rejected",
            rejected=len(report.rejected_claims),
            total=report.total_claims,
        )

    return document, report

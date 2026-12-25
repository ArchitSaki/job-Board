"""Resume compatibility analysis ("ATS analysis").

This is a deterministic estimate of how well a resume lines up with a job
description on keyword, section, formatting and relevance signals.

It is **not** a simulation of any specific employer's applicant tracking system.
Every response carries that disclaimer, and the UI repeats it.
"""

from __future__ import annotations

import re

from app.models.job import Job, JobAnalysis
from app.schemas.resume import ATSIssue, ATSKeyword, ATSReport, ResumeDocument
from app.services.taxonomy import canonical_skill, skill_weight
from app.services.text import normalize_text, token_set
from app.services.vector_math import cosine_similarity

#: Component weights for the overall compatibility score.
WEIGHTS = {
    "keyword": 0.40,
    "section": 0.15,
    "formatting": 0.15,
    "experience": 0.15,
    "skills": 0.15,
}

REQUIRED_SECTIONS = ("skills", "experience", "education")
RECOMMENDED_SECTIONS = ("summary", "projects")

MIN_WORDS = 250
MAX_WORDS = 1100
MAX_BULLET_WORDS = 45

_CONTACT_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_CONTACT_PHONE_RE = re.compile(r"(?:\+?\d[\d\s-]{7,}\d)")


def _keyword_analysis(
    resume_text: str, analysis: JobAnalysis, job: Job
) -> tuple[float, list[ATSKeyword], list[ATSKeyword]]:
    """Weighted coverage of the JD's vocabulary in the resume."""
    normalized_resume = normalize_text(resume_text)

    entries: list[tuple[str, str, float]] = []
    for skill in analysis.required_skills or []:
        entries.append((skill, "required", skill_weight(skill) * 2.0))
    for skill in analysis.preferred_skills or []:
        entries.append((skill, "preferred", skill_weight(skill)))
    for keyword in (analysis.technical_keywords or [])[:20]:
        if keyword not in {e[0] for e in entries}:
            entries.append((keyword, "contextual", 0.5))

    if not entries:
        for token in token_set(job.title):
            entries.append((token, "contextual", 0.5))

    matched: list[ATSKeyword] = []
    missing: list[ATSKeyword] = []
    earned = 0.0
    total = 0.0

    seen: set[str] = set()
    for keyword, kind, weight in entries:
        key = normalize_text(keyword)
        if not key or key in seen:
            continue
        seen.add(key)
        total += weight
        occurrences = normalized_resume.count(key)
        entry = ATSKeyword(
            keyword=keyword,
            in_resume=occurrences > 0,
            occurrences=occurrences,
            importance=round(weight, 2),
            kind=kind,
        )
        if occurrences:
            earned += weight
            matched.append(entry)
        else:
            missing.append(entry)

    score = (earned / total * 100) if total else 0.0
    missing.sort(key=lambda k: -k.importance)
    matched.sort(key=lambda k: -k.importance)
    return score, matched, missing


def _section_analysis(
    document: ResumeDocument,
) -> tuple[float, list[str], list[str], list[ATSIssue]]:
    present: list[str] = []
    missing: list[str] = []
    issues: list[ATSIssue] = []

    populated = {
        "summary": document.summary is not None and bool(document.summary.text),
        "skills": bool(document.skill_groups),
        "experience": bool(document.experiences),
        "projects": bool(document.projects),
        "education": bool(document.education),
        "certifications": bool(document.certifications),
        "achievements": bool(document.achievements),
    }

    score = 0.0
    for section in REQUIRED_SECTIONS:
        if populated[section]:
            present.append(section)
            score += 25.0
        else:
            missing.append(section)
            issues.append(
                ATSIssue(
                    severity="error",
                    code="missing_required_section",
                    message=f"No {section} section.",
                    suggestion=f"Add your {section} to the profile so it appears on the resume.",
                )
            )

    for section in RECOMMENDED_SECTIONS:
        if populated[section]:
            present.append(section)
            score += 12.5
        else:
            missing.append(section)
            issues.append(
                ATSIssue(
                    severity="warning",
                    code="missing_recommended_section",
                    message=f"No {section} section.",
                    suggestion=f"A {section} section usually improves relevance for fresher roles.",
                )
            )

    present += [s for s in ("certifications", "achievements") if populated[s]]
    return min(100.0, score), present, missing, issues


def _formatting_analysis(
    document: ResumeDocument, resume_text: str
) -> tuple[float, list[ATSIssue], int]:
    issues: list[ATSIssue] = []
    score = 100.0
    word_count = len(resume_text.split())

    if word_count < MIN_WORDS:
        score -= 20
        issues.append(
            ATSIssue(
                severity="warning",
                code="too_short",
                message=f"Resume is short ({word_count} words).",
                suggestion="Add more detail to your experience and project bullets.",
            )
        )
    elif word_count > MAX_WORDS:
        score -= 15
        issues.append(
            ATSIssue(
                severity="warning",
                code="too_long",
                message=f"Resume is long ({word_count} words).",
                suggestion="Trim to the most relevant content; one page suits a fresher resume.",
            )
        )

    header = document.header
    if not _CONTACT_EMAIL_RE.search(header.email or resume_text):
        score -= 15
        issues.append(
            ATSIssue(
                severity="error",
                code="missing_email",
                message="No email address detected.",
                suggestion="Add an email address to your profile.",
            )
        )
    if not _CONTACT_PHONE_RE.search(header.phone or resume_text):
        score -= 10
        issues.append(
            ATSIssue(
                severity="warning",
                code="missing_phone",
                message="No phone number detected.",
                suggestion="Add a phone number to your profile.",
            )
        )
    if not (header.linkedin_url or header.github_url):
        score -= 5
        issues.append(
            ATSIssue(
                severity="info",
                code="missing_links",
                message="No LinkedIn or GitHub link.",
                suggestion="Recruiters for engineering roles usually look for a GitHub profile.",
            )
        )

    long_bullets = [
        b.text
        for item in (*document.experiences, *document.projects)
        for b in item.bullets
        if len(b.text.split()) > MAX_BULLET_WORDS
    ]
    if long_bullets:
        score -= min(15.0, 3.0 * len(long_bullets))
        issues.append(
            ATSIssue(
                severity="warning",
                code="long_bullets",
                message=f"{len(long_bullets)} bullet(s) exceed {MAX_BULLET_WORDS} words.",
                suggestion=(
                    "Shorten long bullets; parsers and recruiters both prefer "
                    "concise lines."
                ),
            )
        )

    empty_experiences = [e.company for e in document.experiences if not e.bullets]
    if empty_experiences:
        score -= 10
        issues.append(
            ATSIssue(
                severity="warning",
                code="experience_without_bullets",
                message=f"No bullet points for: {', '.join(empty_experiences[:3])}.",
                suggestion="Add verified responsibilities for these roles in your profile.",
            )
        )

    return max(0.0, score), issues, word_count


def _experience_relevance(document: ResumeDocument, analysis: JobAnalysis) -> float:
    """Token overlap between resume bullets and the JD's responsibilities."""
    responsibilities = " ".join(analysis.responsibilities or [])
    if not responsibilities:
        return 60.0

    bullets = " ".join(
        b.text for item in (*document.experiences, *document.projects) for b in item.bullets
    )
    if not bullets:
        return 0.0

    jd_tokens = token_set(responsibilities)
    resume_tokens = token_set(bullets)
    if not jd_tokens:
        return 60.0

    overlap = len(jd_tokens & resume_tokens) / len(jd_tokens)
    return min(100.0, overlap * 180)


def _skills_relevance(document: ResumeDocument, analysis: JobAnalysis) -> float:
    required = [canonical_skill(s) or s for s in (analysis.required_skills or [])]
    if not required:
        return 70.0
    resume_skills = {
        canonical_skill(s) or s for group in document.skill_groups for s in group.skills
    }
    covered = sum(1 for s in required if s in resume_skills)
    return covered / len(required) * 100


def _suggestions(missing: list[ATSKeyword], issues: list[ATSIssue], score: float) -> list[str]:
    suggestions: list[str] = []

    required_missing = [k.keyword for k in missing if k.kind == "required"][:6]
    if required_missing:
        suggestions.append(
            "The posting names these required skills that your resume does not mention: "
            + ", ".join(required_missing)
            + ". Only add them if you genuinely have them — add them to your profile first."
        )

    preferred_missing = [k.keyword for k in missing if k.kind == "preferred"][:4]
    if preferred_missing:
        suggestions.append(
            "Preferred (not required) skills you are missing: " + ", ".join(preferred_missing) + "."
        )

    for issue in issues:
        if issue.severity in ("error", "warning") and issue.suggestion:
            suggestions.append(issue.suggestion)

    if score >= 80:
        suggestions.insert(0, "Strong alignment — this resume is ready to send for this posting.")
    elif score >= 60:
        suggestions.insert(0, "Reasonable alignment. Closing the keyword gaps above would help.")
    else:
        suggestions.insert(
            0,
            "Weak alignment. Consider whether this role fits your current profile, "
            "or strengthen the underlying experience first.",
        )

    # De-duplicate while preserving order.
    return list(dict.fromkeys(suggestions))[:10]


def analyze_resume(
    document: ResumeDocument,
    resume_text: str,
    job: Job,
    analysis: JobAnalysis,
    *,
    resume_embedding: list[float] | None = None,
) -> ATSReport:
    """Score a resume against a job description."""
    keyword_score, matched, missing = _keyword_analysis(resume_text, analysis, job)
    section_score, sections_present, sections_missing, section_issues = _section_analysis(document)
    formatting_score, formatting_issues, word_count = _formatting_analysis(document, resume_text)
    experience_relevance = _experience_relevance(document, analysis)
    skills_relevance = _skills_relevance(document, analysis)

    overall = (
        keyword_score * WEIGHTS["keyword"]
        + section_score * WEIGHTS["section"]
        + formatting_score * WEIGHTS["formatting"]
        + experience_relevance * WEIGHTS["experience"]
        + skills_relevance * WEIGHTS["skills"]
    )

    # A semantic check nudges the score slightly when embeddings are available.
    if resume_embedding is not None and job.embedding is not None:
        similarity = cosine_similarity(resume_embedding, job.embedding)
        overall = min(100.0, overall + (similarity - 0.4) * 8)

    issues = [*section_issues, *formatting_issues]
    overall = max(0.0, min(100.0, overall))

    return ATSReport(
        overall_score=round(overall, 1),
        keyword_score=round(keyword_score, 1),
        section_score=round(section_score, 1),
        formatting_score=round(formatting_score, 1),
        experience_relevance=round(experience_relevance, 1),
        skills_relevance=round(skills_relevance, 1),
        matched_keywords=matched[:40],
        missing_keywords=missing[:30],
        issues=issues,
        suggestions=_suggestions(missing, issues, overall),
        sections_present=sections_present,
        sections_missing=sections_missing,
        word_count=word_count,
    )

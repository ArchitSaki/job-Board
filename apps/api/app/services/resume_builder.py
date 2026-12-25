"""Build a :class:`ResumeDocument` from the candidate profile.

This is the master resume generator. Everything it emits is copied verbatim from
profile rows, so the output is provenance-clean by construction.
"""

from __future__ import annotations

from app.models.enums import ProvenanceType
from app.models.profile import CandidateProfile
from app.schemas.resume import (
    ResumeAchievementItem,
    ResumeBullet,
    ResumeCertificationItem,
    ResumeDocument,
    ResumeEducationItem,
    ResumeExperienceItem,
    ResumeHeader,
    ResumeProjectItem,
    ResumeSkillGroup,
)
from app.services.taxonomy import canonical_skill, skill_category

#: Order used when rendering skill groups.
CATEGORY_ORDER = (
    "Programming Language",
    "Ai Ml",
    "Framework",
    "Database",
    "Cloud",
    "Devops",
    "Tool",
    "Other",
    "Soft Skill",
)

CATEGORY_LABELS = {
    "Programming Language": "Languages",
    "Ai Ml": "AI / ML",
    "Framework": "Frameworks & Libraries",
    "Database": "Databases",
    "Cloud": "Cloud",
    "Devops": "DevOps & Infrastructure",
    "Tool": "Tools & Fundamentals",
    "Other": "Other",
    "Soft Skill": "Professional",
}


def _format_date(value: object) -> str:
    if value is None:
        return ""
    return f"{value:%b %Y}" if hasattr(value, "year") else str(value)


def build_header(profile: CandidateProfile) -> ResumeHeader:
    return ResumeHeader(
        name=profile.full_name,
        email=profile.email,
        phone=profile.phone,
        location=profile.location,
        linkedin_url=profile.linkedin_url,
        github_url=profile.github_url,
        portfolio_url=profile.portfolio_url,
    )


def build_skill_groups(profile: CandidateProfile) -> list[ResumeSkillGroup]:
    """Group verified skills by category, in a stable display order."""
    grouped: dict[str, list[str]] = {}
    for skill in profile.skills:
        if not skill.is_verified:
            continue
        canonical = canonical_skill(skill.name) or skill.name.strip()
        label = skill_category(canonical).value.replace("_", " ").title()
        bucket = grouped.setdefault(label, [])
        if canonical not in bucket:
            bucket.append(canonical)

    groups: list[ResumeSkillGroup] = []
    for category in CATEGORY_ORDER:
        if category in grouped:
            groups.append(
                ResumeSkillGroup(
                    category=CATEGORY_LABELS.get(category, category), skills=grouped.pop(category)
                )
            )
    for category, skills in grouped.items():
        groups.append(ResumeSkillGroup(category=category, skills=skills))
    return groups


def build_experiences(profile: CandidateProfile) -> list[ResumeExperienceItem]:
    items: list[ResumeExperienceItem] = []
    for experience in profile.experiences:
        bullets = [
            ResumeBullet(
                text=str(text),
                source_type=ProvenanceType.EXPERIENCE,
                source_id=str(experience.id),
                verified=True,
                similarity=100.0,
            )
            for text in [*(experience.responsibilities or []), *(experience.achievements or [])]
            if str(text).strip()
        ]
        items.append(
            ResumeExperienceItem(
                source_id=str(experience.id),
                company=experience.company,
                title=experience.title,
                location=experience.location,
                employment_type=experience.employment_type,
                start_date=_format_date(experience.start_date),
                end_date="Present" if experience.is_current else _format_date(experience.end_date),
                is_current=experience.is_current,
                bullets=bullets,
                technologies=[str(t) for t in (experience.technologies or [])],
            )
        )
    return items


def build_projects(profile: CandidateProfile) -> list[ResumeProjectItem]:
    items: list[ResumeProjectItem] = []
    for project in profile.projects:
        bullets = [
            ResumeBullet(
                text=str(text),
                source_type=ProvenanceType.PROJECT,
                source_id=str(project.id),
                verified=True,
                similarity=100.0,
            )
            for text in [*(project.responsibilities or []), *(project.outcomes or [])]
            if str(text).strip()
        ]
        items.append(
            ResumeProjectItem(
                source_id=str(project.id),
                name=project.name,
                description=project.description,
                technologies=[str(t) for t in (project.technologies or [])],
                bullets=bullets,
                github_url=project.github_url,
                demo_url=project.demo_url,
            )
        )
    return items


def build_education(profile: CandidateProfile) -> list[ResumeEducationItem]:
    return [
        ResumeEducationItem(
            source_id=str(education.id),
            degree=education.degree,
            branch=education.branch,
            college=education.college,
            university=education.university,
            graduation_year=education.graduation_year,
            cgpa=education.cgpa,
            cgpa_scale=education.cgpa_scale,
            location=education.location,
        )
        for education in profile.educations
    ]


def build_document(profile: CandidateProfile) -> ResumeDocument:
    """Assemble the full master resume from the profile."""
    summary = (
        ResumeBullet(
            text=profile.summary,
            source_type=ProvenanceType.PROFILE,
            source_id=str(profile.id),
            verified=True,
            similarity=100.0,
        )
        if profile.summary
        else None
    )

    return ResumeDocument(
        header=build_header(profile),
        summary=summary,
        skill_groups=build_skill_groups(profile),
        experiences=build_experiences(profile),
        projects=build_projects(profile),
        education=build_education(profile),
        certifications=[
            ResumeCertificationItem(
                source_id=str(certification.id),
                name=certification.name,
                issuer=certification.issuer,
                issue_date=_format_date(certification.issue_date),
                url=certification.url,
            )
            for certification in profile.certifications
        ],
        achievements=[
            ResumeAchievementItem(
                source_id=str(achievement.id),
                title=achievement.title,
                description=achievement.description,
                category=achievement.category,
            )
            for achievement in profile.achievements
        ],
    )


def document_to_text(document: ResumeDocument) -> str:
    """Flatten a resume to plain text for ATS analysis, embeddings and export."""
    lines: list[str] = []
    header = document.header
    if header.name:
        lines.append(header.name)
    contact = [header.email, header.phone, header.location]
    links = [header.linkedin_url, header.github_url, header.portfolio_url]
    if any(contact):
        lines.append(" | ".join(c for c in contact if c))
    if any(links):
        lines.append(" | ".join(link for link in links if link))

    for section in document.section_order:
        if section == "summary" and document.summary:
            lines += ["", "SUMMARY", document.summary.text]
        elif section == "skills" and document.skill_groups:
            lines += ["", "SKILLS"]
            lines += [f"{g.category}: {', '.join(g.skills)}" for g in document.skill_groups]
        elif section == "experience" and document.experiences:
            lines += ["", "EXPERIENCE"]
            for experience in document.experiences:
                dates = " - ".join(d for d in (experience.start_date, experience.end_date) if d)
                lines.append(
                    f"{experience.title}, {experience.company}"
                    + (f" ({experience.location})" if experience.location else "")
                    + (f" | {dates}" if dates else "")
                )
                lines += [f"- {bullet.text}" for bullet in experience.bullets]
                if experience.technologies:
                    lines.append(f"Technologies: {', '.join(experience.technologies)}")
        elif section == "projects" and document.projects:
            lines += ["", "PROJECTS"]
            for project in document.projects:
                lines.append(project.name)
                if project.description:
                    lines.append(project.description)
                lines += [f"- {bullet.text}" for bullet in project.bullets]
                if project.technologies:
                    lines.append(f"Technologies: {', '.join(project.technologies)}")
                for url in (project.github_url, project.demo_url):
                    if url:
                        lines.append(url)
        elif section == "education" and document.education:
            lines += ["", "EDUCATION"]
            for education in document.education:
                parts = [education.degree]
                if education.branch:
                    parts.append(education.branch)
                if education.college:
                    parts.append(education.college)
                if education.graduation_year:
                    parts.append(str(education.graduation_year))
                lines.append(", ".join(parts))
                if education.cgpa:
                    lines.append(f"CGPA: {education.cgpa}/{education.cgpa_scale:g}")
        elif section == "certifications" and document.certifications:
            lines += ["", "CERTIFICATIONS"]
            lines += [
                ", ".join(p for p in (c.name, c.issuer, c.issue_date) if p)
                for c in document.certifications
            ]
        elif section == "achievements" and document.achievements:
            lines += ["", "ACHIEVEMENTS"]
            for achievement in document.achievements:
                text = achievement.title
                if achievement.description:
                    text += f" — {achievement.description}"
                lines.append(text)

    return "\n".join(lines).strip()

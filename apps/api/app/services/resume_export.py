"""Render a :class:`ResumeDocument` to PDF, DOCX or TXT.

The PDF layout is deliberately single-column with real text (no tables, no text
boxes, no images) because that is what resume parsers handle most reliably.
"""

from __future__ import annotations

import io
import re
import uuid
from pathlib import Path

from app.core.config import settings
from app.core.logging import get_logger
from app.schemas.resume import ResumeDocument
from app.services.resume_builder import document_to_text

log = get_logger(__name__)

SUPPORTED_FORMATS = ("pdf", "docx", "txt")

_SECTION_TITLES = {
    "summary": "SUMMARY",
    "skills": "SKILLS",
    "experience": "EXPERIENCE",
    "projects": "PROJECTS",
    "education": "EDUCATION",
    "certifications": "CERTIFICATIONS",
    "achievements": "ACHIEVEMENTS",
}


def _safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_")
    return cleaned[:80] or "resume"


def _date_range(start: str, end: str) -> str:
    return " – ".join(part for part in (start, end) if part)


# ------------------------------------------------------------------------ PDF
def render_pdf(document: ResumeDocument) -> bytes:
    from reportlab.lib.enums import TA_JUSTIFY  # noqa: PLC0415
    from reportlab.lib.pagesizes import A4  # noqa: PLC0415
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # noqa: PLC0415
    from reportlab.lib.units import mm  # noqa: PLC0415
    from reportlab.platypus import (  # noqa: PLC0415
        HRFlowable,
        ListFlowable,
        ListItem,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
    )

    buffer = io.BytesIO()
    pdf = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"{document.header.name} — Resume" if document.header.name else "Resume",
        author=document.header.name or "",
    )

    base = getSampleStyleSheet()
    styles = {
        "name": ParagraphStyle(
            "name", parent=base["Title"], fontSize=19, leading=23, spaceAfter=2, alignment=1
        ),
        "contact": ParagraphStyle(
            "contact", parent=base["Normal"], fontSize=8.6, leading=12, alignment=1, spaceAfter=8
        ),
        "section": ParagraphStyle(
            "section",
            parent=base["Heading2"],
            fontSize=10.5,
            leading=13,
            spaceBefore=9,
            spaceAfter=2,
            textColor="#111111",
        ),
        "entry": ParagraphStyle(
            "entry", parent=base["Normal"], fontSize=9.6, leading=12.6, spaceAfter=1
        ),
        "body": ParagraphStyle(
            "body",
            parent=base["Normal"],
            fontSize=9.2,
            leading=12.4,
            alignment=TA_JUSTIFY,
            spaceAfter=2,
        ),
        "bullet": ParagraphStyle("bullet", parent=base["Normal"], fontSize=9.2, leading=12.4),
    }

    def escape(value: str) -> str:
        return (value or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    story: list = []
    header = document.header

    if header.name:
        story.append(Paragraph(escape(header.name), styles["name"]))

    contact_bits = [b for b in (header.email, header.phone, header.location) if b]
    link_bits = [b for b in (header.linkedin_url, header.github_url, header.portfolio_url) if b]
    if contact_bits:
        story.append(Paragraph(escape(" • ".join(contact_bits)), styles["contact"]))
    if link_bits:
        story.append(Paragraph(escape(" • ".join(link_bits)), styles["contact"]))

    def section_heading(title: str) -> None:
        story.append(Paragraph(title, styles["section"]))
        story.append(HRFlowable(width="100%", thickness=0.6, color="#444444", spaceAfter=4))

    def bullet_list(texts: list[str]) -> None:
        if not texts:
            return
        story.append(
            ListFlowable(
                [ListItem(Paragraph(escape(t), styles["bullet"]), leftIndent=10) for t in texts],
                bulletType="bullet",
                start="•",
                leftIndent=12,
                bulletFontSize=8,
            )
        )
        story.append(Spacer(1, 3))

    for section in document.section_order:
        if section == "summary" and document.summary and document.summary.text:
            section_heading(_SECTION_TITLES["summary"])
            story.append(Paragraph(escape(document.summary.text), styles["body"]))

        elif section == "skills" and document.skill_groups:
            section_heading(_SECTION_TITLES["skills"])
            for group in document.skill_groups:
                story.append(
                    Paragraph(
                        f"<b>{escape(group.category)}:</b> {escape(', '.join(group.skills))}",
                        styles["body"],
                    )
                )

        elif section == "experience" and document.experiences:
            section_heading(_SECTION_TITLES["experience"])
            for experience in document.experiences:
                dates = _date_range(experience.start_date, experience.end_date)
                line = f"<b>{escape(experience.title)}</b> — {escape(experience.company)}"
                meta = " • ".join(p for p in (experience.location, dates) if p)
                if meta:
                    line += f" <font size=8.4>({escape(meta)})</font>"
                story.append(Paragraph(line, styles["entry"]))
                bullet_list([b.text for b in experience.bullets])
                if experience.technologies:
                    story.append(
                        Paragraph(
                            f"<i>Technologies: {escape(', '.join(experience.technologies))}</i>",
                            styles["body"],
                        )
                    )

        elif section == "projects" and document.projects:
            section_heading(_SECTION_TITLES["projects"])
            for project in document.projects:
                line = f"<b>{escape(project.name)}</b>"
                links = " • ".join(u for u in (project.github_url, project.demo_url) if u)
                if links:
                    line += f" <font size=8.2>{escape(links)}</font>"
                story.append(Paragraph(line, styles["entry"]))
                if project.description:
                    story.append(Paragraph(escape(project.description), styles["body"]))
                bullet_list([b.text for b in project.bullets])
                if project.technologies:
                    story.append(
                        Paragraph(
                            f"<i>Technologies: {escape(', '.join(project.technologies))}</i>",
                            styles["body"],
                        )
                    )

        elif section == "education" and document.education:
            section_heading(_SECTION_TITLES["education"])
            for education in document.education:
                degree = " ".join(p for p in (education.degree, education.branch) if p)
                line = f"<b>{escape(degree)}</b>"
                if education.college:
                    line += f" — {escape(education.college)}"
                story.append(Paragraph(line, styles["entry"]))
                details = []
                if education.graduation_year:
                    details.append(f"Graduating {education.graduation_year}")
                if education.cgpa:
                    details.append(f"CGPA {education.cgpa:g}/{education.cgpa_scale:g}")
                if education.location:
                    details.append(education.location)
                if details:
                    story.append(Paragraph(escape(" • ".join(details)), styles["body"]))

        elif section == "certifications" and document.certifications:
            section_heading(_SECTION_TITLES["certifications"])
            bullet_list(
                [
                    " — ".join(p for p in (c.name, c.issuer, c.issue_date) if p)
                    for c in document.certifications
                ]
            )

        elif section == "achievements" and document.achievements:
            section_heading(_SECTION_TITLES["achievements"])
            bullet_list(
                [
                    f"{a.title}" + (f" — {a.description}" if a.description else "")
                    for a in document.achievements
                ]
            )

    pdf.build(story)
    return buffer.getvalue()


# ----------------------------------------------------------------------- DOCX
def render_docx(document: ResumeDocument) -> bytes:
    import docx  # noqa: PLC0415
    from docx.enum.text import WD_ALIGN_PARAGRAPH  # noqa: PLC0415
    from docx.shared import Pt  # noqa: PLC0415

    doc = docx.Document()
    for section in doc.sections:
        section.top_margin = section.bottom_margin = Pt(36)
        section.left_margin = section.right_margin = Pt(40)

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10)

    header = document.header
    if header.name:
        heading = doc.add_paragraph()
        heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = heading.add_run(header.name)
        run.bold = True
        run.font.size = Pt(18)

    for line in (
        " • ".join(b for b in (header.email, header.phone, header.location) if b),
        " • ".join(b for b in (header.linkedin_url, header.github_url, header.portfolio_url) if b),
    ):
        if line:
            paragraph = doc.add_paragraph(line)
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.runs[0].font.size = Pt(8.5)

    def add_section(title: str) -> None:
        paragraph = doc.add_paragraph()
        run = paragraph.add_run(title)
        run.bold = True
        run.font.size = Pt(11)

    for section in document.section_order:
        if section == "summary" and document.summary and document.summary.text:
            add_section(_SECTION_TITLES["summary"])
            doc.add_paragraph(document.summary.text)

        elif section == "skills" and document.skill_groups:
            add_section(_SECTION_TITLES["skills"])
            for group in document.skill_groups:
                paragraph = doc.add_paragraph()
                paragraph.add_run(f"{group.category}: ").bold = True
                paragraph.add_run(", ".join(group.skills))

        elif section == "experience" and document.experiences:
            add_section(_SECTION_TITLES["experience"])
            for experience in document.experiences:
                paragraph = doc.add_paragraph()
                paragraph.add_run(f"{experience.title} — {experience.company}").bold = True
                meta = " • ".join(
                    p
                    for p in (
                        experience.location,
                        _date_range(experience.start_date, experience.end_date),
                    )
                    if p
                )
                if meta:
                    paragraph.add_run(f"  ({meta})").font.size = Pt(8.5)
                for bullet in experience.bullets:
                    doc.add_paragraph(bullet.text, style="List Bullet")
                if experience.technologies:
                    run = doc.add_paragraph().add_run(
                        f"Technologies: {', '.join(experience.technologies)}"
                    )
                    run.italic = True

        elif section == "projects" and document.projects:
            add_section(_SECTION_TITLES["projects"])
            for project in document.projects:
                paragraph = doc.add_paragraph()
                paragraph.add_run(project.name).bold = True
                links = " • ".join(u for u in (project.github_url, project.demo_url) if u)
                if links:
                    paragraph.add_run(f"  {links}").font.size = Pt(8.5)
                if project.description:
                    doc.add_paragraph(project.description)
                for bullet in project.bullets:
                    doc.add_paragraph(bullet.text, style="List Bullet")
                if project.technologies:
                    run = doc.add_paragraph().add_run(
                        f"Technologies: {', '.join(project.technologies)}"
                    )
                    run.italic = True

        elif section == "education" and document.education:
            add_section(_SECTION_TITLES["education"])
            for education in document.education:
                paragraph = doc.add_paragraph()
                degree = " ".join(p for p in (education.degree, education.branch) if p)
                paragraph.add_run(degree).bold = True
                if education.college:
                    paragraph.add_run(f" — {education.college}")
                details = []
                if education.graduation_year:
                    details.append(f"Graduating {education.graduation_year}")
                if education.cgpa:
                    details.append(f"CGPA {education.cgpa:g}/{education.cgpa_scale:g}")
                if details:
                    doc.add_paragraph(" • ".join(details))

        elif section == "certifications" and document.certifications:
            add_section(_SECTION_TITLES["certifications"])
            for certification in document.certifications:
                text = " — ".join(
                    p
                    for p in (certification.name, certification.issuer, certification.issue_date)
                    if p
                )
                doc.add_paragraph(text, style="List Bullet")

        elif section == "achievements" and document.achievements:
            add_section(_SECTION_TITLES["achievements"])
            for achievement in document.achievements:
                text = achievement.title
                if achievement.description:
                    text += f" — {achievement.description}"
                doc.add_paragraph(text, style="List Bullet")

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


# ------------------------------------------------------------------- dispatch
def render(document: ResumeDocument, export_format: str) -> tuple[bytes, str, str]:
    """Render to ``(bytes, filename, media_type)``."""
    export_format = export_format.lower()
    if export_format not in SUPPORTED_FORMATS:
        raise ValueError(f"Unsupported export format: {export_format}")

    stem = _safe_filename(document.header.name or "resume")

    if export_format == "pdf":
        return render_pdf(document), f"{stem}_resume.pdf", "application/pdf"
    if export_format == "docx":
        return (
            render_docx(document),
            f"{stem}_resume.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    return document_to_text(document).encode(), f"{stem}_resume.txt", "text/plain"


def save_export(
    document: ResumeDocument, export_format: str, version_id: uuid.UUID
) -> tuple[Path, str]:
    """Render and persist to the storage directory. Returns ``(path, filename)``."""
    data, filename, _ = render(document, export_format)
    directory = settings.storage_path / "resumes" / str(version_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / filename
    path.write_bytes(data)
    log.info("resume_exported", version_id=str(version_id), format=export_format, bytes=len(data))
    return path, filename

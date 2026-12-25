"""Parse an uploaded resume (PDF / DOCX / TXT) into structured profile hints.

Extraction is intentionally conservative. Anything pulled out of a file is
returned as a **suggestion** for the user to confirm — it is never written
straight into the candidate profile, because the profile is the source of truth
for every resume claim.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

from app.core.logging import get_logger
from app.services.taxonomy import extract_skills
from app.services.text import normalize_text, normalize_whitespace

log = get_logger(__name__)

ALLOWED_CONTENT_TYPES = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/msword": "docx",
    "text/plain": "txt",
}
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt"}

#: PDF magic bytes / ZIP (DOCX) magic bytes — checked so the extension cannot lie.
_MAGIC = {
    "pdf": b"%PDF",
    "docx": b"PK\x03\x04",
}

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE_RE = re.compile(r"(?:\+91[\s-]?)?[6-9]\d{9}\b|\+?\d[\d\s-]{8,}\d")
_LINKEDIN_RE = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[\w%-]+", re.IGNORECASE)
_GITHUB_RE = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[\w.-]+", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s)>,]+")
_CGPA_RE = re.compile(r"(?:cgpa|gpa)\D{0,10}(\d(?:\.\d{1,2})?)\s*(?:/\s*(\d{1,2}))?", re.IGNORECASE)
_GRAD_YEAR_RE = re.compile(r"\b(20[12]\d)\b")

_SECTION_KEYWORDS = {
    "experience": ("experience", "employment", "work history", "internship"),
    "education": ("education", "academic"),
    "projects": ("projects", "personal projects", "academic projects"),
    "skills": ("skills", "technical skills", "technologies"),
    "certifications": ("certification", "courses"),
    "achievements": ("achievement", "awards", "accomplishment"),
}


class ResumeParseError(Exception):
    """The uploaded file could not be read as a resume."""


@dataclass
class ParsedResume:
    """Suggestions extracted from an uploaded resume. Requires user confirmation."""

    raw_text: str = ""
    full_name: str = ""
    email: str = ""
    phone: str = ""
    linkedin_url: str = ""
    github_url: str = ""
    portfolio_url: str = ""
    skills: list[str] = field(default_factory=list)
    graduation_year: int | None = None
    cgpa: float | None = None
    cgpa_scale: float = 10.0
    sections: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def detect_file_type(filename: str, content_type: str, data: bytes) -> str:
    """Determine the file type from magic bytes, falling back to the extension.

    Magic-byte checking is what stops a ``.exe`` renamed to ``.pdf``.
    """
    for kind, magic in _MAGIC.items():
        if data.startswith(magic):
            return kind

    suffix = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    if suffix == ".txt" or content_type == "text/plain":
        try:
            data[:4096].decode("utf-8")
            return "txt"
        except UnicodeDecodeError as exc:
            raise ResumeParseError("File is not valid UTF-8 text.") from exc

    raise ResumeParseError("Unsupported file. Upload a PDF, DOCX or TXT resume.")


def extract_text(data: bytes, file_type: str) -> str:
    """Extract plain text from the uploaded bytes."""
    if file_type == "txt":
        return data.decode("utf-8", errors="replace")

    if file_type == "pdf":
        try:
            from pypdf import PdfReader  # noqa: PLC0415

            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ResumeParseError("The PDF is password protected.")
            pages = [page.extract_text() or "" for page in reader.pages[:15]]
            return "\n".join(pages)
        except ResumeParseError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ResumeParseError(f"Could not read the PDF: {exc}") from exc

    if file_type == "docx":
        try:
            import docx  # noqa: PLC0415

            document = docx.Document(io.BytesIO(data))
            parts = [p.text for p in document.paragraphs]
            for table in document.tables:
                for row in table.rows:
                    parts.append(" | ".join(cell.text for cell in row.cells))
            return "\n".join(parts)
        except Exception as exc:  # noqa: BLE001
            raise ResumeParseError(f"Could not read the DOCX file: {exc}") from exc

    raise ResumeParseError(f"Unsupported file type: {file_type}")


def _split_sections(text: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current = "header"
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        normalized = normalize_text(stripped)
        if len(normalized) <= 45:
            matched = next(
                (
                    name
                    for name, keywords in _SECTION_KEYWORDS.items()
                    if any(normalized.startswith(k) or normalized == k for k in keywords)
                ),
                None,
            )
            if matched:
                current = matched
                sections.setdefault(current, [])
                continue
        sections.setdefault(current, []).append(stripped)
    return {name: "\n".join(lines) for name, lines in sections.items()}


def _guess_name(text: str, email: str) -> str:
    """The name is almost always the first substantial non-contact line."""
    for line in text.splitlines()[:8]:
        candidate = normalize_whitespace(line)
        if not candidate or len(candidate) > 60:
            continue
        if _EMAIL_RE.search(candidate) or _PHONE_RE.search(candidate) or _URL_RE.search(candidate):
            continue
        words = candidate.split()
        if 1 < len(words) <= 5 and all(
            w[0].isupper() or w.isupper() for w in words if w[0].isalpha()
        ):
            return candidate.title() if candidate.isupper() else candidate

    if email:
        local = email.split("@")[0]
        cleaned = re.sub(r"[._\d-]+", " ", local).strip()
        if cleaned:
            return cleaned.title()
    return ""


def parse_resume(data: bytes, filename: str, content_type: str) -> ParsedResume:
    """Parse an uploaded resume into confirmable suggestions."""
    file_type = detect_file_type(filename, content_type, data)
    text = extract_text(data, file_type)

    if len(text.strip()) < 50:
        raise ResumeParseError(
            "Could not extract text from this file. If it is a scanned image, "
            "please upload a text-based PDF or enter your details manually."
        )

    parsed = ParsedResume(raw_text=text)

    email_match = _EMAIL_RE.search(text)
    parsed.email = email_match.group(0) if email_match else ""

    phone_match = _PHONE_RE.search(text)
    if phone_match:
        parsed.phone = normalize_whitespace(phone_match.group(0))

    linkedin_match = _LINKEDIN_RE.search(text)
    if linkedin_match:
        url = linkedin_match.group(0)
        parsed.linkedin_url = url if url.startswith("http") else f"https://{url}"

    github_match = _GITHUB_RE.search(text)
    if github_match:
        url = github_match.group(0)
        parsed.github_url = url if url.startswith("http") else f"https://{url}"

    for url in _URL_RE.findall(text):
        if "linkedin.com" not in url and "github.com" not in url:
            parsed.portfolio_url = url.rstrip(".,)")
            break

    parsed.full_name = _guess_name(text, parsed.email)
    parsed.sections = _split_sections(text)

    skills_text = parsed.sections.get("skills", "")
    parsed.skills = extract_skills(skills_text) if skills_text else []
    if len(parsed.skills) < 5:
        # Fall back to the whole document when the skills section is thin.
        parsed.skills = extract_skills(text)

    cgpa_match = _CGPA_RE.search(text)
    if cgpa_match:
        try:
            parsed.cgpa = float(cgpa_match.group(1))
            if cgpa_match.group(2):
                parsed.cgpa_scale = float(cgpa_match.group(2))
        except ValueError:
            pass

    education_text = parsed.sections.get("education", "") or text
    years = [int(y) for y in _GRAD_YEAR_RE.findall(education_text)]
    if years:
        parsed.graduation_year = max(years)

    if not parsed.email:
        parsed.warnings.append("No email address found in the file.")
    if not parsed.skills:
        parsed.warnings.append("No recognised skills found; add them manually.")
    if "experience" not in parsed.sections:
        parsed.warnings.append("No experience section detected.")

    return parsed

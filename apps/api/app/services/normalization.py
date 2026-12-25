"""Job normalisation: turn heterogeneous connector output into a uniform record.

Every parser here is deterministic and independently unit-tested. Connectors
supply whatever their API gives; :func:`enrich_job` fills the gaps by reading the
title, location string and description.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from app.models.enums import EmploymentType, RemoteType, Seniority
from app.schemas.job import NormalizedJob
from app.services.taxonomy import (
    INDIA_TOKENS,
    canonical_location,
    canonical_skill,
    extract_skills,
)
from app.services.text import (
    canonicalize_url,
    content_hash,
    normalize_company,
    normalize_text,
    normalize_title,
    strip_html,
)

# ------------------------------------------------------------------ salary
_LPA_RE = re.compile(
    r"(?:(?:inr|rs\.?|₹)\s*)?(\d+(?:\.\d+)?)\s*(?:-|to|–)?\s*(\d+(?:\.\d+)?)?\s*"
    r"(lpa|lacs?|lakhs?)(\s*(?:per\s*annum|p\.?\s*a\.?|annually))?",
    re.IGNORECASE,
)

#: Words that establish a number is about pay, e.g. "CTC: 5 lakhs".
_SALARY_CONTEXT_RE = re.compile(
    r"(salary|ctc|compensation|package|remuneration|pay|paying|stipend|budget|offer)",
    re.IGNORECASE,
)
#: How far back to look for that context.
_SALARY_CONTEXT_WINDOW = 45
_INR_AMOUNT_RE = re.compile(
    r"(?:inr|rs\.?|₹)\s*([\d,]{5,})(?:\s*(?:-|to|–)\s*(?:inr|rs\.?|₹)?\s*([\d,]{5,}))?",
    re.IGNORECASE,
)
_USD_AMOUNT_RE = re.compile(
    r"(?:usd|\$)\s*([\d,]{4,})(?:\s*(?:-|to|–)\s*(?:usd|\$)?\s*([\d,]{4,}))?",
    re.IGNORECASE,
)

_CURRENCY_SYMBOLS = {"₹": "INR", "$": "USD", "€": "EUR", "£": "GBP"}


def _to_int(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(float(value.replace(",", "")))
    except ValueError:
        return None


def parse_salary(text: str) -> tuple[int | None, int | None, str, str]:
    """Extract ``(min, max, currency, period)`` from free text.

    Indian postings usually quote LPA (lakhs per annum); those are converted to
    absolute annual INR so all salaries are comparable.
    """
    if not text:
        return None, None, "", "YEAR"

    for match in _LPA_RE.finditer(text):
        low = float(match.group(1))
        high = float(match.group(2)) if match.group(2) else None
        unit = (match.group(3) or "").lower()
        has_annum_suffix = bool(match.group(4))

        # "5 lakh users" is not a salary. A bare "lakh(s)" only counts as pay
        # when it is annualised or sits next to a compensation keyword; "LPA"
        # and "lac" are unambiguous on their own.
        preceding = text[max(0, match.start() - _SALARY_CONTEXT_WINDOW) : match.start()]
        is_salary = (
            unit.startswith("lpa")
            or unit.startswith("lac")
            or has_annum_suffix
            or bool(_SALARY_CONTEXT_RE.search(preceding))
        )
        if is_salary and 1 <= low <= 200:
            return (
                int(low * 100_000),
                int(high * 100_000) if high and high >= low else None,
                "INR",
                "YEAR",
            )

    match = _INR_AMOUNT_RE.search(text)
    if match:
        low = _to_int(match.group(1))
        high = _to_int(match.group(2))
        if low and low >= 10_000:
            return low, high, "INR", "YEAR"

    match = _USD_AMOUNT_RE.search(text)
    if match:
        low = _to_int(match.group(1))
        high = _to_int(match.group(2))
        if low and low >= 1_000:
            return low, high, "USD", "YEAR"

    return None, None, "", "YEAR"


def normalize_salary_range(
    salary_min: int | None, salary_max: int | None, currency: str, period: str
) -> tuple[int | None, int | None, str, str]:
    """Convert monthly/hourly figures to an annual basis and order the bounds."""
    factor = {"MONTH": 12, "HOUR": 2080, "DAY": 260, "WEEK": 52, "YEAR": 1}.get(
        (period or "YEAR").upper(), 1
    )
    low = salary_min * factor if salary_min else None
    high = salary_max * factor if salary_max else None
    if low and high and low > high:
        low, high = high, low
    return low, high, (currency or "").upper(), "YEAR"


# --------------------------------------------------------------- remote type
_REMOTE_PATTERNS = (
    "remote",
    "work from home",
    "wfh",
    "distributed team",
    "anywhere",
)
_HYBRID_PATTERNS = ("hybrid", "partially remote", "flexible location", "2 days in office")
# Patterns are compared against normalised text, where punctuation has already
# become whitespace — so "on-site" must be written here as "on site".
_ONSITE_PATTERNS = ("on site", "onsite", "in office", "work from office", "wfo")


def detect_remote_type(*texts: str) -> RemoteType:
    blob = normalize_text(" ".join(t for t in texts if t))
    if any(p in blob for p in _HYBRID_PATTERNS):
        return RemoteType.HYBRID
    if any(p in blob for p in _REMOTE_PATTERNS):
        return RemoteType.REMOTE
    if any(p in blob for p in _ONSITE_PATTERNS):
        return RemoteType.ONSITE
    return RemoteType.UNKNOWN


# ----------------------------------------------------------- employment type
_EMPLOYMENT_PATTERNS: tuple[tuple[EmploymentType, tuple[str, ...]], ...] = (
    (EmploymentType.INTERNSHIP, ("internship", "intern ", " intern", "trainee", "apprentice")),
    (EmploymentType.CONTRACT, ("contract", "contractor", "freelance", "consultant", "c2h")),
    (EmploymentType.PART_TIME, ("part-time", "part time", "parttime")),
    (EmploymentType.TEMPORARY, ("temporary", "temp ", "seasonal")),
    (EmploymentType.FULL_TIME, ("full-time", "full time", "fulltime", "permanent")),
)


def detect_employment_type(*texts: str) -> EmploymentType:
    blob = f" {normalize_text(' '.join(t for t in texts if t))} "
    for employment_type, patterns in _EMPLOYMENT_PATTERNS:
        if any(p in blob for p in patterns):
            return employment_type
    return EmploymentType.UNKNOWN


# ------------------------------------------------------------------ seniority
_SENIORITY_PATTERNS: tuple[tuple[Seniority, tuple[str, ...]], ...] = (
    (Seniority.INTERN, ("intern", "trainee", "apprentice")),
    (
        Seniority.LEAD,
        ("lead", "principal", "staff engineer", "architect", "head of", "manager", "director"),
    ),
    (Seniority.SENIOR, ("senior", "sr.", "sr ", "iii", "specialist")),
    (
        Seniority.ENTRY,
        (
            "junior",
            "jr.",
            "entry level",
            "entry-level",
            "fresher",
            "graduate",
            "associate",
            "campus",
            "new grad",
            "0-1 year",
            "0-2 year",
        ),
    ),
    (Seniority.MID, ("mid-level", "mid level", "ii ")),
)


def detect_seniority(title: str, description: str = "") -> Seniority:
    title_blob = f" {normalize_text(title)} "
    for seniority, patterns in _SENIORITY_PATTERNS:
        if any(p in title_blob for p in patterns):
            return seniority
    description_blob = f" {normalize_text(description[:1500])} "
    for seniority, patterns in _SENIORITY_PATTERNS:
        if any(p in description_blob for p in patterns):
            return seniority
    return Seniority.UNKNOWN


# ----------------------------------------------------------------- experience
_EXPERIENCE_RANGE_RE = re.compile(
    r"(\d{1,2})\s*(?:\+)?\s*(?:-|to|–)\s*(\d{1,2})\s*\+?\s*(?:years?|yrs?)", re.IGNORECASE
)
_EXPERIENCE_MIN_RE = re.compile(
    r"(?:minimum|min\.?|at least|over)?\s*(\d{1,2})\s*\+\s*(?:years?|yrs?)", re.IGNORECASE
)
_EXPERIENCE_SINGLE_RE = re.compile(
    r"(\d{1,2})\s*(?:years?|yrs?)\s+(?:of\s+)?(?:relevant\s+|professional\s+|hands-on\s+)?experience",
    re.IGNORECASE,
)
_FRESHER_RE = re.compile(
    r"\b(fresher|freshers|no prior experience|0\s*(?:-|to)\s*1\s*years?|entry[- ]level)\b",
    re.IGNORECASE,
)


def parse_experience_range(text: str) -> tuple[float | None, float | None]:
    """Extract ``(min_years, max_years)`` demanded by a posting."""
    if not text:
        return None, None
    window = text[:6000]

    match = _EXPERIENCE_RANGE_RE.search(window)
    if match:
        low, high = float(match.group(1)), float(match.group(2))
        if low <= high <= 40:
            return low, high

    match = _EXPERIENCE_MIN_RE.search(window)
    if match:
        low = float(match.group(1))
        if low <= 40:
            return low, None

    match = _EXPERIENCE_SINGLE_RE.search(window)
    if match:
        low = float(match.group(1))
        if low <= 40:
            return low, None

    if _FRESHER_RE.search(window):
        return 0.0, 1.0

    return None, None


# ------------------------------------------------------------ graduation year
_GRAD_YEAR_RE = re.compile(
    r"\b(?:batch|class|graduat\w*|passing\s*out|pass[- ]?out)\D{0,20}(20\d{2})"
    r"(?:\s*(?:-|/|,|and|&|to)\s*(20\d{2}))?",
    re.IGNORECASE,
)
# Matches a run of years that *precedes* the keyword, e.g. "2026 and 2027 batch".
_GRAD_YEAR_REVERSE_RE = re.compile(
    r"((?:20\d{2}\s*(?:,|/|-|–|and|&|to)\s*)*20\d{2})\s*(?:batch|graduates?|pass[- ]?outs?)\b",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"20\d{2}")


def parse_graduation_years(text: str) -> list[int]:
    """Find graduation-year eligibility, e.g. '2026/2027 batch'."""
    if not text:
        return []
    years: set[int] = set()
    window = text[:6000]
    for match in _GRAD_YEAR_RE.finditer(window):
        for group in match.groups():
            if group:
                years.add(int(group))
    for match in _GRAD_YEAR_REVERSE_RE.finditer(window):
        years.update(int(y) for y in _YEAR_RE.findall(match.group(1)))
    current_year = datetime.now(UTC).year
    return sorted(y for y in years if current_year - 8 <= y <= current_year + 8)


# ------------------------------------------------------- education / country
_DEGREE_PATTERNS = (
    "b.e.",
    "be/btech",
    "b.tech",
    "btech",
    "bachelor",
    "b.sc",
    "bsc",
    "bca",
    "m.tech",
    "mtech",
    "master",
    "m.sc",
    "msc",
    "mca",
    "phd",
    "ph.d",
    "mba",
)


def parse_education_requirements(text: str) -> list[str]:
    if not text:
        return []
    blob = normalize_text(text[:6000])
    found = [d.upper() for d in _DEGREE_PATTERNS if normalize_text(d) in blob]
    # De-duplicate while preserving order.
    seen: list[str] = []
    for item in found:
        if item not in seen:
            seen.append(item)
    return seen[:8]


def detect_country(location: str, description: str = "") -> str:
    blob = normalize_text(f"{location} {description[:500]}")
    tokens = set(blob.split())
    if tokens & INDIA_TOKENS or canonical_location(location) in {
        "Bangalore",
        "Pune",
        "Hyderabad",
        "Mumbai",
        "Delhi NCR",
        "Chennai",
        "Kolkata",
        "Ahmedabad",
    }:
        return "India"
    for name in ("united states", "usa", "united kingdom", "germany", "canada", "singapore"):
        if name in blob:
            return name.title()
    return ""


def _merge_skills(raw_tags: list[str], text: str, *, limit: int = 40) -> list[str]:
    """Canonicalise connector tags and union them with skills found in the text.

    Only tags that map onto the curated taxonomy survive; unrecognised tags are
    dropped rather than presented to the user as skills.
    """
    skills: list[str] = []
    for tag in raw_tags or []:
        canonical = canonical_skill(str(tag))
        if canonical and canonical not in skills:
            skills.append(canonical)

    for skill in extract_skills(text):
        if skill not in skills:
            skills.append(skill)

    return skills[:limit]


# ------------------------------------------------------------------- enrich
def enrich_job(job: NormalizedJob) -> NormalizedJob:
    """Fill in every field a connector could not supply, deterministically."""
    description = strip_html(job.description)
    haystack = f"{job.title}\n{job.location}\n{description}"

    if job.remote_type == RemoteType.UNKNOWN:
        job.remote_type = detect_remote_type(job.title, job.location, description[:3000])
    if job.employment_type == EmploymentType.UNKNOWN:
        job.employment_type = detect_employment_type(job.title, job.job_type, description[:3000])
    if job.seniority == Seniority.UNKNOWN:
        job.seniority = detect_seniority(job.title, description)

    if job.experience_min is None and job.experience_max is None:
        job.experience_min, job.experience_max = parse_experience_range(description)

    if job.salary_min is None and job.salary_max is None:
        low, high, currency, period = parse_salary(f"{job.title}\n{description[:4000]}")
        job.salary_min, job.salary_max, job.salary_currency, job.salary_period = (
            low,
            high,
            currency or job.salary_currency,
            period,
        )
    else:
        job.salary_min, job.salary_max, job.salary_currency, job.salary_period = (
            normalize_salary_range(
                job.salary_min, job.salary_max, job.salary_currency, job.salary_period
            )
        )

    # Connector-supplied tags are noisy — aggregators emit things like "chat",
    # "apple" or "exec" as tags. Keep only tags that resolve to a real skill in
    # the taxonomy, then union with what we extract from the posting text.
    # Without this, garbage tags would crowd out genuine skills in matching.
    job.skills = _merge_skills(job.skills, haystack)
    if not job.graduation_years:
        job.graduation_years = parse_graduation_years(description)
    if not job.education_requirements:
        job.education_requirements = parse_education_requirements(description)
    if not job.country:
        job.country = detect_country(job.location, description)

    job.description = description
    job.application_url = job.application_url or job.source_url
    return job


def build_job_fields(job: NormalizedJob) -> dict:
    """Derived, indexed columns computed once at ingestion time."""
    return {
        "company_normalized": normalize_company(job.company),
        "title_normalized": normalize_title(job.title),
        "location_normalized": canonical_location(job.location),
        "canonical_url": canonicalize_url(job.application_url or job.source_url),
        "description_hash": content_hash(job.description[:5000]),
    }

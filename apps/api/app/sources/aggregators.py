"""Public job-board APIs that require no credentials.

Each of these publishes an open JSON endpoint intended for programmatic use.
We call only those documented endpoints, at a polite rate, with attribution
where the provider asks for it.
"""

from __future__ import annotations

import html
from datetime import UTC, datetime
from typing import Any

from app.models.enums import EmploymentType, RemoteType
from app.schemas.job import NormalizedJob
from app.services.text import normalize_whitespace, strip_html
from app.sources.base import JobSource, SourceError


def _parse_date(value: Any) -> datetime | None:
    """Accept ISO strings, epoch seconds and epoch milliseconds."""
    if value in (None, "", 0):
        return None
    if isinstance(value, int | float):
        seconds = float(value)
        if seconds > 1e11:  # milliseconds
            seconds /= 1000
        try:
            return datetime.fromtimestamp(seconds, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip().replace("Z", "+00:00")
    for candidate in (text, text.split(".")[0], text[:19]):
        try:
            parsed = datetime.fromisoformat(candidate)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def _first_str(value: Any) -> str:
    if isinstance(value, list):
        return str(value[0]) if value else ""
    return str(value or "")


class RemotiveSource(JobSource):
    """https://remotive.com/api/remote-jobs — public, documented, no key."""

    slug = "remotive"
    name = "Remotive"
    description = "Public remote-jobs API covering software, data and AI roles."
    homepage = "https://remotive.com"
    health_url = "https://remotive.com/api/remote-jobs?limit=1"

    API_URL = "https://remotive.com/api/remote-jobs"

    def search_jobs(
        self, query: str = "", location: str = "", limit: int = 100
    ) -> list[NormalizedJob]:
        params: dict[str, Any] = {"limit": min(limit, 100)}
        if query:
            params["search"] = query
        payload = self.get_json(self.API_URL, params=params)
        records = payload.get("jobs", []) if isinstance(payload, dict) else []
        return self._normalize_many(records, limit)

    def normalize_job(self, raw: dict[str, Any]) -> NormalizedJob | None:
        external_id = str(raw.get("id") or "")
        title = normalize_whitespace(raw.get("title") or "")
        company = normalize_whitespace(raw.get("company_name") or "")
        if not external_id or not title or not company:
            return None

        job_type = (raw.get("job_type") or "").lower()
        employment = {
            "full_time": EmploymentType.FULL_TIME,
            "part_time": EmploymentType.PART_TIME,
            "contract": EmploymentType.CONTRACT,
            "internship": EmploymentType.INTERNSHIP,
            "freelance": EmploymentType.CONTRACT,
        }.get(job_type, EmploymentType.UNKNOWN)

        return NormalizedJob(
            external_id=external_id,
            source=self.slug,
            source_url=raw.get("url") or "",
            application_url=raw.get("url") or "",
            company=company,
            company_logo=raw.get("company_logo") or "",
            title=title,
            description=strip_html(raw.get("description") or ""),
            location=normalize_whitespace(raw.get("candidate_required_location") or "Remote"),
            remote_type=RemoteType.REMOTE,
            employment_type=employment,
            skills=[str(t) for t in (raw.get("tags") or []) if t][:25],
            posting_date=_parse_date(raw.get("publication_date")),
            department=raw.get("category") or "",
            job_type=raw.get("job_type") or "",
            raw_job_data=raw,
        )


class ArbeitnowSource(JobSource):
    """https://www.arbeitnow.com/api/job-board-api — public job board feed."""

    slug = "arbeitnow"
    name = "Arbeitnow"
    description = "Open job-board API with a broad mix of engineering roles."
    homepage = "https://www.arbeitnow.com"
    health_url = "https://arbeitnow.com/api/job-board-api"

    API_URL = "https://arbeitnow.com/api/job-board-api"
    MAX_PAGES = 2

    def search_jobs(
        self, query: str = "", location: str = "", limit: int = 100
    ) -> list[NormalizedJob]:
        collected: list[dict[str, Any]] = []
        needle = query.lower().strip()
        place = location.lower().strip()

        for page in range(1, self.MAX_PAGES + 1):
            try:
                payload = self.get_json(self.API_URL, params={"page": page})
            except SourceError as exc:
                if "429" in str(exc):
                    break
                raise
            records = payload.get("data", []) if isinstance(payload, dict) else []
            if not records:
                break
            for raw in records:
                haystack = " ".join(
                    [
                        str(raw.get("title") or ""),
                        str(raw.get("description") or "")[:2000],
                        " ".join(str(t) for t in raw.get("tags") or []),
                    ]
                ).lower()
                if needle and needle not in haystack:
                    continue
                if place and place not in str(raw.get("location") or "").lower():
                    continue
                collected.append(raw)
            if len(collected) >= limit:
                break

        return self._normalize_many(collected, limit)

    def normalize_job(self, raw: dict[str, Any]) -> NormalizedJob | None:
        slug = str(raw.get("slug") or "")
        title = normalize_whitespace(raw.get("title") or "")
        company = normalize_whitespace(raw.get("company_name") or "")
        if not slug or not title or not company:
            return None

        job_types = [str(t).lower() for t in raw.get("job_types") or []]
        employment = EmploymentType.UNKNOWN
        if any("intern" in t for t in job_types):
            employment = EmploymentType.INTERNSHIP
        elif any("full" in t for t in job_types):
            employment = EmploymentType.FULL_TIME
        elif any("part" in t for t in job_types):
            employment = EmploymentType.PART_TIME
        elif any("contract" in t for t in job_types):
            employment = EmploymentType.CONTRACT

        return NormalizedJob(
            external_id=slug,
            source=self.slug,
            source_url=raw.get("url") or "",
            application_url=raw.get("url") or "",
            company=company,
            title=title,
            description=strip_html(raw.get("description") or ""),
            location=normalize_whitespace(raw.get("location") or ""),
            remote_type=RemoteType.REMOTE if raw.get("remote") else RemoteType.UNKNOWN,
            employment_type=employment,
            skills=[str(t) for t in (raw.get("tags") or []) if t][:25],
            posting_date=_parse_date(raw.get("created_at")),
            raw_job_data=raw,
        )


class JobicySource(JobSource):
    """https://jobicy.com/api/v2/remote-jobs — public remote-jobs feed."""

    slug = "jobicy"
    name = "Jobicy"
    description = "Remote job feed with geo and industry filters."
    homepage = "https://jobicy.com"
    health_url = "https://jobicy.com/api/v2/remote-jobs?count=1"

    API_URL = "https://jobicy.com/api/v2/remote-jobs"

    #: Jobicy only accepts region slugs, not countries — an unknown value is a
    #: hard 400, so anything unrecognised is simply omitted.
    GEO_REGIONS: dict[str, str] = {
        "india": "apac",
        "asia": "apac",
        "apac": "apac",
        "singapore": "apac",
        "australia": "apac",
        "remote": "anywhere",
        "anywhere": "anywhere",
        "europe": "europe",
        "uk": "uk",
        "usa": "usa",
        "united states": "usa",
        "canada": "canada",
        "emea": "emea",
        "latam": "latam",
    }

    def _geo_for(self, location: str) -> str:
        blob = (location or "").strip().lower()
        if not blob:
            return ""
        for keyword, region in self.GEO_REGIONS.items():
            if keyword in blob:
                return region
        return ""

    def search_jobs(
        self, query: str = "", location: str = "", limit: int = 100
    ) -> list[NormalizedJob]:
        params: dict[str, Any] = {"count": min(max(limit, 2), 50)}
        if query:
            params["tag"] = query
        geo = self._geo_for(location)
        if geo:
            params["geo"] = geo

        payload = self.get_json(self.API_URL, params=params)
        records = payload.get("jobs", []) if isinstance(payload, dict) else []
        return self._normalize_many(records, limit)

    def normalize_job(self, raw: dict[str, Any]) -> NormalizedJob | None:
        external_id = str(raw.get("id") or raw.get("jobSlug") or "")
        title = normalize_whitespace(raw.get("jobTitle") or "")
        company = normalize_whitespace(raw.get("companyName") or "")
        if not external_id or not title or not company:
            return None

        job_type = _first_str(raw.get("jobType")).lower()
        employment = {
            "full-time": EmploymentType.FULL_TIME,
            "part-time": EmploymentType.PART_TIME,
            "contract": EmploymentType.CONTRACT,
            "internship": EmploymentType.INTERNSHIP,
        }.get(job_type, EmploymentType.UNKNOWN)

        def _to_int(value: Any) -> int | None:
            try:
                return int(float(value)) if value not in (None, "", 0) else None
            except (TypeError, ValueError):
                return None

        description = strip_html(raw.get("jobDescription") or raw.get("jobExcerpt") or "")

        return NormalizedJob(
            external_id=external_id,
            source=self.slug,
            source_url=raw.get("url") or "",
            application_url=raw.get("url") or "",
            company=company,
            company_logo=raw.get("companyLogo") or "",
            title=title,
            description=description,
            location=normalize_whitespace(raw.get("jobGeo") or "Remote"),
            remote_type=RemoteType.REMOTE,
            employment_type=employment,
            salary_min=_to_int(raw.get("annualSalaryMin")),
            salary_max=_to_int(raw.get("annualSalaryMax")),
            salary_currency=str(raw.get("salaryCurrency") or ""),
            salary_period="YEAR",
            industry=_first_str(raw.get("jobIndustry")),
            posting_date=_parse_date(raw.get("pubDate")),
            raw_job_data=raw,
        )


class RemoteOKSource(JobSource):
    """https://remoteok.com/api — public feed.

    RemoteOK asks API consumers to credit the source and link back to the
    posting; we always store and display ``source_url`` for that reason.
    """

    slug = "remoteok"
    name = "RemoteOK"
    description = "Public remote-jobs feed (attribution required; we link back to each posting)."
    homepage = "https://remoteok.com"
    health_url = "https://remoteok.com/api"

    API_URL = "https://remoteok.com/api"

    def search_jobs(
        self, query: str = "", location: str = "", limit: int = 100
    ) -> list[NormalizedJob]:
        payload = self.get_json(self.API_URL)
        if not isinstance(payload, list):
            return []
        # The first element is the provider's legal/attribution notice.
        records = [r for r in payload if isinstance(r, dict) and r.get("id")]
        needle = query.lower().strip()
        if needle:
            records = [
                r
                for r in records
                if needle
                in (
                    f"{r.get('position', '')} "
                    f"{' '.join(str(t) for t in r.get('tags') or [])}"
                ).lower()
            ]
        return self._normalize_many(records, limit)

    def normalize_job(self, raw: dict[str, Any]) -> NormalizedJob | None:
        external_id = str(raw.get("id") or "")
        title = normalize_whitespace(raw.get("position") or "")
        company = normalize_whitespace(raw.get("company") or "")
        if not external_id or not title or not company:
            return None

        def _to_int(value: Any) -> int | None:
            try:
                return int(value) if value else None
            except (TypeError, ValueError):
                return None

        return NormalizedJob(
            external_id=external_id,
            source=self.slug,
            source_url=raw.get("url") or "",
            application_url=raw.get("apply_url") or raw.get("url") or "",
            company=company,
            company_logo=raw.get("company_logo") or raw.get("logo") or "",
            title=title,
            description=strip_html(raw.get("description") or ""),
            location=normalize_whitespace(raw.get("location") or "Remote"),
            remote_type=RemoteType.REMOTE,
            salary_min=_to_int(raw.get("salary_min")),
            salary_max=_to_int(raw.get("salary_max")),
            salary_currency="USD" if raw.get("salary_min") else "",
            skills=[str(t) for t in (raw.get("tags") or []) if t][:25],
            posting_date=_parse_date(raw.get("date") or raw.get("epoch")),
            raw_job_data=raw,
        )


def unescape_html(value: str) -> str:
    """Greenhouse returns HTML that is additionally entity-escaped."""
    return strip_html(html.unescape(value or ""))

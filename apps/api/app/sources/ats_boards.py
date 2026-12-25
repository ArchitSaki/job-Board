"""Company career-page connectors (Greenhouse, Lever, Ashby).

These are the highest-signal sources: they are the employer's own board, so the
posting is first-party, always current, and links straight to the real
application form. Each provider publishes a documented public job-board API.

The user lists which company boards to poll via ``GREENHOUSE_BOARDS``,
``LEVER_COMPANIES`` and ``ASHBY_ORGS``.
"""

from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.core.logging import get_logger
from app.models.enums import EmploymentType, RemoteType
from app.schemas.job import NormalizedJob
from app.services.text import normalize_whitespace, strip_html
from app.sources.aggregators import _parse_date, unescape_html
from app.sources.base import JobSource, SourceError

log = get_logger(__name__)


class _MultiBoardSource(JobSource):
    """Shared plumbing for connectors that poll a list of company boards.

    Each board gets its own :class:`CircuitBreaker` so a single failing tenant
    cannot cascade and block all subsequent ones.
    """

    #: Per-board circuit breakers keyed by board identifier.
    _board_breakers: dict[str, Any]
    #: In-memory cache of fetched board records per board during this instance's lifetime
    _records_cache: dict[str, list[dict[str, Any]]]

    def __init__(self) -> None:
        super().__init__()
        self._board_breakers = {}
        self._records_cache = {}

    def _breaker_for(self, board: str):  # -> CircuitBreaker
        from app.sources.base import CircuitBreaker  # noqa: PLC0415
        if board not in self._board_breakers:
            self._board_breakers[board] = CircuitBreaker()
        return self._board_breakers[board]

    @property
    def boards(self) -> list[str]:
        raise NotImplementedError

    @property
    def is_configured(self) -> bool:
        return bool(self.boards)

    def _board_records(self, board: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    def search_jobs(
        self, query: str = "", location: str = "", limit: int = 100
    ) -> list[NormalizedJob]:
        if not self.is_configured:
            return []

        needle = query.lower().strip()
        place = location.lower().strip()
        collected: list[dict[str, Any]] = []

        for board in self.boards:
            if len(collected) >= limit:
                break

            breaker = self._breaker_for(board)
            if breaker.is_open:
                log.debug("board_circuit_open", source=self.slug, board=board)
                continue

            if board in self._records_cache:
                records = self._records_cache[board]
            else:
                try:
                    records = self._board_records(board)
                    self._records_cache[board] = records
                    breaker.record_success()
                except Exception as exc:  # noqa: BLE001
                    # One bad/misconfigured/offline board must not sink the whole source.
                    breaker.record_failure()
                    self._records_cache[board] = []
                    log.warning(
                        "board_fetch_failed",
                        source=self.slug,
                        board=board,
                        error=str(exc)[:200],
                    )
                    continue

            for raw in records:
                raw["_board"] = board
                haystack = self._haystack(raw).lower()
                if needle and needle not in haystack:
                    continue
                if place and place not in self._location_of(raw).lower():
                    continue
                collected.append(raw)

        return self._normalize_many(collected, limit)

    def _haystack(self, raw: dict[str, Any]) -> str:
        raise NotImplementedError

    def _location_of(self, raw: dict[str, Any]) -> str:
        raise NotImplementedError


class GreenhouseSource(_MultiBoardSource):
    """https://boards-api.greenhouse.io/v1/boards/{token}/jobs — public board API."""

    slug = "greenhouse"
    name = "Greenhouse boards"
    description = "First-party career pages hosted on Greenhouse. Configure GREENHOUSE_BOARDS."
    homepage = "https://www.greenhouse.io"

    BASE_URL = "https://boards-api.greenhouse.io/v1/boards"

    @property
    def boards(self) -> list[str]:
        return settings.greenhouse_boards

    def _board_records(self, board: str) -> list[dict[str, Any]]:
        payload = self.get_json(f"{self.BASE_URL}/{board}/jobs", params={"content": "true"})
        return payload.get("jobs", []) if isinstance(payload, dict) else []

    def _haystack(self, raw: dict[str, Any]) -> str:
        return f"{raw.get('title', '')} {str(raw.get('content', ''))[:3000]}"

    def _location_of(self, raw: dict[str, Any]) -> str:
        return str((raw.get("location") or {}).get("name") or "")

    def health_check(self) -> tuple[bool, str]:
        if not self.is_configured:
            return False, "No Greenhouse boards configured (set GREENHOUSE_BOARDS)."
        try:
            self.get_json(f"{self.BASE_URL}/{self.boards[0]}/jobs")
            return True, f"Board '{self.boards[0]}' reachable."
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)[:300]

    def normalize_job(self, raw: dict[str, Any]) -> NormalizedJob | None:
        external_id = str(raw.get("id") or "")
        title = normalize_whitespace(raw.get("title") or "")
        if not external_id or not title:
            return None

        board = str(raw.get("_board") or "")
        departments = [d.get("name", "") for d in raw.get("departments") or [] if d]
        offices = [o.get("name", "") for o in raw.get("offices") or [] if o]
        company = normalize_whitespace(
            raw.get("company_name") or board.replace("-", " ").replace("_", " ").title()
        )

        return NormalizedJob(
            external_id=f"{board}:{external_id}",
            source=self.slug,
            source_url=raw.get("absolute_url") or "",
            application_url=raw.get("absolute_url") or "",
            company=company,
            title=title,
            description=unescape_html(raw.get("content") or ""),
            location=normalize_whitespace(self._location_of(raw) or ", ".join(offices)),
            department=departments[0] if departments else "",
            posting_date=_parse_date(raw.get("first_published") or raw.get("updated_at")),
            raw_job_data=raw,
        )


class LeverSource(_MultiBoardSource):
    """https://api.lever.co/v0/postings/{company}?mode=json — public postings API."""

    slug = "lever"
    name = "Lever boards"
    description = "First-party career pages hosted on Lever. Configure LEVER_COMPANIES."
    homepage = "https://www.lever.co"

    BASE_URL = "https://api.lever.co/v0/postings"

    @property
    def boards(self) -> list[str]:
        return settings.lever_companies

    def _board_records(self, board: str) -> list[dict[str, Any]]:
        payload = self.get_json(f"{self.BASE_URL}/{board}", params={"mode": "json"})
        return payload if isinstance(payload, list) else []

    def _haystack(self, raw: dict[str, Any]) -> str:
        return f"{raw.get('text', '')} {str(raw.get('descriptionPlain', ''))[:3000]}"

    def _location_of(self, raw: dict[str, Any]) -> str:
        return str((raw.get("categories") or {}).get("location") or "")

    def health_check(self) -> tuple[bool, str]:
        if not self.is_configured:
            return False, "No Lever companies configured (set LEVER_COMPANIES)."
        try:
            self._board_records(self.boards[0])
            return True, f"Company '{self.boards[0]}' reachable."
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)[:300]

    def normalize_job(self, raw: dict[str, Any]) -> NormalizedJob | None:
        external_id = str(raw.get("id") or "")
        title = normalize_whitespace(raw.get("text") or "")
        if not external_id or not title:
            return None

        board = str(raw.get("_board") or "")
        categories = raw.get("categories") or {}
        commitment = str(categories.get("commitment") or "").lower()

        employment = EmploymentType.UNKNOWN
        if "intern" in commitment:
            employment = EmploymentType.INTERNSHIP
        elif "full" in commitment:
            employment = EmploymentType.FULL_TIME
        elif "part" in commitment:
            employment = EmploymentType.PART_TIME
        elif "contract" in commitment:
            employment = EmploymentType.CONTRACT

        # Lever splits requirements into `lists`; concatenate for a complete JD.
        sections = [str(raw.get("descriptionPlain") or raw.get("description") or "")]
        for block in raw.get("lists") or []:
            sections.append(f"\n{block.get('text', '')}\n{strip_html(block.get('content', ''))}")
        sections.append(str(raw.get("additionalPlain") or ""))

        workplace = str(raw.get("workplaceType") or "").lower()
        remote_type = {
            "remote": RemoteType.REMOTE,
            "hybrid": RemoteType.HYBRID,
            "onsite": RemoteType.ONSITE,
            "on-site": RemoteType.ONSITE,
        }.get(workplace, RemoteType.UNKNOWN)

        return NormalizedJob(
            external_id=f"{board}:{external_id}",
            source=self.slug,
            source_url=raw.get("hostedUrl") or "",
            application_url=raw.get("applyUrl") or raw.get("hostedUrl") or "",
            company=normalize_whitespace(board.replace("-", " ").title()),
            title=title,
            description=strip_html("\n".join(s for s in sections if s.strip())),
            location=normalize_whitespace(self._location_of(raw)),
            remote_type=remote_type,
            employment_type=employment,
            department=str(categories.get("department") or categories.get("team") or ""),
            posting_date=_parse_date(raw.get("createdAt")),
            raw_job_data=raw,
        )


class AshbySource(_MultiBoardSource):
    """https://api.ashbyhq.com/posting-api/job-board/{org} — public job-board API."""

    slug = "ashby"
    name = "Ashby boards"
    description = "First-party career pages hosted on Ashby. Configure ASHBY_ORGS."
    homepage = "https://www.ashbyhq.com"

    BASE_URL = "https://api.ashbyhq.com/posting-api/job-board"

    @property
    def boards(self) -> list[str]:
        return settings.ashby_orgs

    def _board_records(self, board: str) -> list[dict[str, Any]]:
        payload = self.get_json(f"{self.BASE_URL}/{board}", params={"includeCompensation": "true"})
        return payload.get("jobs", []) if isinstance(payload, dict) else []

    def _haystack(self, raw: dict[str, Any]) -> str:
        return f"{raw.get('title', '')} {str(raw.get('descriptionPlain', ''))[:3000]}"

    def _location_of(self, raw: dict[str, Any]) -> str:
        return str(raw.get("location") or "")

    def health_check(self) -> tuple[bool, str]:
        if not self.is_configured:
            return False, "No Ashby organisations configured (set ASHBY_ORGS)."
        try:
            self._board_records(self.boards[0])
            return True, f"Organisation '{self.boards[0]}' reachable."
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)[:300]

    def normalize_job(self, raw: dict[str, Any]) -> NormalizedJob | None:
        external_id = str(raw.get("id") or "")
        title = normalize_whitespace(raw.get("title") or "")
        if not external_id or not title:
            return None

        board = str(raw.get("_board") or "")
        employment_raw = str(raw.get("employmentType") or "").lower()
        employment = {
            "fulltime": EmploymentType.FULL_TIME,
            "full-time": EmploymentType.FULL_TIME,
            "parttime": EmploymentType.PART_TIME,
            "intern": EmploymentType.INTERNSHIP,
            "internship": EmploymentType.INTERNSHIP,
            "contract": EmploymentType.CONTRACT,
            "temporary": EmploymentType.TEMPORARY,
        }.get(employment_raw, EmploymentType.UNKNOWN)

        description = raw.get("descriptionPlain") or ""
        if not description:
            description = strip_html(raw.get("descriptionHtml") or "")

        return NormalizedJob(
            external_id=f"{board}:{external_id}",
            source=self.slug,
            source_url=raw.get("jobUrl") or "",
            application_url=raw.get("applyUrl") or raw.get("jobUrl") or "",
            company=normalize_whitespace(
                raw.get("organizationName") or board.replace("-", " ").title()
            ),
            title=title,
            description=strip_html(description),
            location=normalize_whitespace(self._location_of(raw)),
            remote_type=RemoteType.REMOTE if raw.get("isRemote") else RemoteType.UNKNOWN,
            employment_type=employment,
            department=str(raw.get("department") or raw.get("team") or ""),
            posting_date=_parse_date(raw.get("publishedAt")),
            raw_job_data=raw,
        )


class AdzunaSource(JobSource):
    """https://api.adzuna.com — keyed aggregator with strong India coverage.

    Optional: only active when ``ADZUNA_APP_ID`` and ``ADZUNA_APP_KEY`` are set.
    """

    slug = "adzuna"
    name = "Adzuna"
    description = "Aggregator API with good India coverage. Requires a free API key."
    homepage = "https://developer.adzuna.com"
    requires_api_key = True

    BASE_URL = "https://api.adzuna.com/v1/api/jobs"

    @property
    def is_configured(self) -> bool:
        return bool(settings.adzuna_app_id and settings.adzuna_app_key)

    def _params(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        params = {
            "app_id": settings.adzuna_app_id,
            "app_key": settings.adzuna_app_key,
            "content-type": "application/json",
        }
        params.update(extra or {})
        return params

    def health_check(self) -> tuple[bool, str]:
        if not self.is_configured:
            return False, "Adzuna API credentials not set (ADZUNA_APP_ID / ADZUNA_APP_KEY)."
        try:
            self.get_json(
                f"{self.BASE_URL}/{settings.adzuna_country}/search/1",
                params=self._params({"results_per_page": 1}),
            )
            return True, "Adzuna reachable."
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)[:300]

    def search_jobs(
        self, query: str = "", location: str = "", limit: int = 100
    ) -> list[NormalizedJob]:
        if not self.is_configured:
            return []

        collected: list[dict[str, Any]] = []
        page = 1
        while len(collected) < limit and page <= 5:
            extra: dict[str, Any] = {"results_per_page": min(50, limit)}
            if query:
                extra["what"] = query
            if location:
                extra["where"] = location
            payload = self.get_json(
                f"{self.BASE_URL}/{settings.adzuna_country}/search/{page}",
                params=self._params(extra),
            )
            records = payload.get("results", []) if isinstance(payload, dict) else []
            if not records:
                break
            collected.extend(records)
            page += 1

        return self._normalize_many(collected, limit)

    def normalize_job(self, raw: dict[str, Any]) -> NormalizedJob | None:
        external_id = str(raw.get("id") or "")
        title = normalize_whitespace(raw.get("title") or "")
        company = normalize_whitespace((raw.get("company") or {}).get("display_name") or "")
        if not external_id or not title or not company:
            return None

        contract_time = str(raw.get("contract_time") or "").lower()
        contract_type = str(raw.get("contract_type") or "").lower()
        employment = EmploymentType.UNKNOWN
        if "part" in contract_time:
            employment = EmploymentType.PART_TIME
        elif "full" in contract_time:
            employment = EmploymentType.FULL_TIME
        if "contract" in contract_type:
            employment = EmploymentType.CONTRACT

        def _to_int(value: Any) -> int | None:
            try:
                return int(float(value)) if value else None
            except (TypeError, ValueError):
                return None

        currency = {"in": "INR", "us": "USD", "gb": "GBP"}.get(settings.adzuna_country, "")

        return NormalizedJob(
            external_id=external_id,
            source=self.slug,
            source_url=raw.get("redirect_url") or "",
            application_url=raw.get("redirect_url") or "",
            company=company,
            title=title,
            description=strip_html(raw.get("description") or ""),
            location=normalize_whitespace((raw.get("location") or {}).get("display_name") or ""),
            employment_type=employment,
            salary_min=_to_int(raw.get("salary_min")),
            salary_max=_to_int(raw.get("salary_max")),
            salary_currency=currency,
            salary_period="YEAR",
            industry=str((raw.get("category") or {}).get("label") or ""),
            posting_date=_parse_date(raw.get("created")),
            raw_job_data=raw,
        )


# ---------------------------------------------------------------------------
# Workday CXS (60+ MNCs / GCCs with major India presence)
# ---------------------------------------------------------------------------
#: (tenant_slug, instance_id, site_name)
#:
#: Find these from the careers URL:
#:   https://<tenant>.<instance>.myworkdayjobs.com/<site_name>
#:
#: Verify / add more at https://www.workday.com/en-us/customer-stories.html
#: or simply look at the company's careers page URL.
WORKDAY_TENANTS: list[tuple[str, str, str]] = [
    # ---- Big Tech (major India GCCs) ----
    ("microsoft", "wd5", "Microsoft_Global_Jobs"),
    ("amazon", "wd1", "Amazon_Global_Jobs"),
    ("nvidia", "wd5", "NVIDIAExternalCareerSite"),
    ("adobe", "wd5", "external_experienced"),
    ("salesforce", "wd1", "External_Career_Site"),
    ("oracle", "wd1", "oracle-ext"),
    ("sap", "wd3", "SAP_External_Jobs"),
    ("intel", "wd1", "jobsearch"),
    ("qualcomm", "wd5", "External"),
    ("cisco", "wd5", "Cisco_Careers"),
    ("broadcom", "wd5", "External_Career_Site"),
    # ---- Enterprise SaaS ----
    ("servicenow", "wd5", "External"),
    ("workday", "wd5", "workday_external_career_site"),
    ("intuit", "wd5", "careers"),
    ("zendesk", "wd5", "Zendesk_External"),
    ("atlassian", "wd5", "Atlassian_External_Career_Site"),
    # ---- FinTech / Payments ----
    ("paypal", "wd1", "External"),
    ("mastercard", "wd1", "External_Campus"),
    ("visa", "wd5", "Visa"),
    ("americanexpress", "wd5", "AmexGBT"),
    ("citi", "wd5", "External_Career_Site"),
    ("wellsfargo", "wd5", "WFJobOpenings"),
    ("goldmansachs", "wd1", "external_career_site"),
    ("morganstanley", "wd1", "External"),
    ("jpmc", "wd1", "jpmchase"),
    ("northerntrust", "wd1", "northerntrust"),
    ("barclays", "wd3", "barclaysexternalcareers"),
    ("standardchartered", "wd3", "SCBExternalCareers"),
    ("hsbc", "wd3", "ExternalCareers"),
    # ---- Healthcare / Pharma ----
    ("jnj", "wd5", "JnJExternalCareerSite"),
    ("pfizer", "wd1", "Pfizer_Non_PBA"),
    ("merck", "wd1", "External"),
    ("abbvie", "wd1", "Global"),
    # ---- Industrial / Engineering ----
    ("siemens", "wd3", "global"),
    ("bosch", "wd3", "bosch_ext"),
    ("honeywell", "wd5", "HoneywellCareers"),
    ("schneiderelectric", "wd3", "Careers"),
    ("abb", "wd3", "ABB"),
    ("ge", "wd5", "GE_Jobs"),
    ("maersk", "wd3", "maersk"),
    ("dell", "wd1", "External"),
    ("hpe", "wd5", "External"),
    ("ibm", "wd5", "External"),
    # ---- IT Services / Consulting ----
    ("accenture", "wd3", "AccentureIndiaCareer"),
    ("deloitte", "wd5", "dttl_ext"),
    ("pwc", "wd3", "Global_External_Careers"),
    ("ey", "wd5", "ERX"),
    ("cognizant", "wd1", "Cognizant_Careers"),
    ("capgemini", "wd3", "Capgemini"),
    ("wipro", "wd3", "wipro"),
    ("hcltech", "wd3", "HCLTech_External"),
    ("ltimindtree", "wd3", "LTIMindtree_External"),
    ("mphasis", "wd3", "mphasis"),
    ("hexaware", "wd3", "hexaware"),
    ("kpmg", "wd3", "External"),
    ("mckinsey", "wd3", "mckinsey-campus"),
    ("bain", "wd1", "Bain"),
    # ---- Media / Consumer / E-Commerce ----
    ("disney", "wd5", "disneycareer"),
    ("comcast", "wd5", "Comcast_Careers"),
    ("reddit", "wd5", "reddit"),
    ("duolingo", "wd5", "Duolingo"),
    ("toast", "wd5", "External"),
    ("affirm", "wd5", "External"),
    ("coinbase", "wd5", "External"),
]


class WorkdaySource(_MultiBoardSource):
    """Workday CXS REST JSON API — covers 60+ enterprise MNCs & GCCs.

    Each Workday tenant exposes a documented JSON endpoint:
        POST https://{tenant}.{instance}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs

    No scraping, no CAPTCHA, no login required — this is the same JSON feed
    the Workday SPA itself calls.  Configure ``WORKDAY_TENANTS`` in settings or
    use the default list above.
    """

    slug = "workday"
    name = "Workday career boards"
    description = (
        "Company career pages hosted on Workday (enterprise MNCs, GCCs). "
        "Uses the documented Workday CXS REST endpoint."
    )
    homepage = "https://www.myworkdayjobs.com"

    BASE = "https://{tenant}.{instance}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs"

    @property
    def boards(self) -> list[str]:
        # Each "board" is encoded as "tenant|instance|site" for the base-class plumbing.
        custom = settings.workday_tenants  # user-added tenants from env
        base = [f"{t}|{i}|{s}" for t, i, s in WORKDAY_TENANTS]
        seen: dict[str, None] = {}
        for item in [*base, *custom]:
            seen[item] = None
        return list(seen)

    @property
    def is_configured(self) -> bool:
        return True  # ships with a default tenant list

    def _board_records(self, board: str) -> list[dict[str, Any]]:
        parts = board.split("|")
        if len(parts) != 3:  # noqa: PLR2004
            return []
        tenant, instance, site = parts
        url = self.BASE.format(tenant=tenant, instance=instance, site=site)
        try:
            response = self._request(
                "POST",
                url,
                json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "India"},
                headers={"Content-Type": "application/json"},
            )
            payload = response.json()
        except Exception as exc:  # noqa: BLE001
            raise SourceError(f"workday/{tenant}: {exc}") from exc
        jobs = (payload.get("jobPostings") or []) if isinstance(payload, dict) else []
        for job in jobs:
            job["_tenant"] = tenant
            job["_instance"] = instance
            job["_site"] = site
        return jobs

    def _haystack(self, raw: dict[str, Any]) -> str:
        return f"{raw.get('title', '')} {raw.get('locationsText', '')} {str(raw.get('jobDescription', ''))[:2000]}"

    def _location_of(self, raw: dict[str, Any]) -> str:
        return str(raw.get("locationsText") or raw.get("primaryLocation") or "")

    def health_check(self) -> tuple[bool, str]:
        try:
            records = self._board_records(self.boards[0])
            return True, f"Workday/{self.boards[0].split('|')[0]}: {len(records)} postings."
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)[:300]

    def normalize_job(self, raw: dict[str, Any]) -> NormalizedJob | None:
        external_id = str(raw.get("bulletFields", [None])[0] or raw.get("externalPath") or "")
        if not external_id:
            external_id = str(raw.get("title", ""))[:80]
        title = normalize_whitespace(raw.get("title") or "")
        if not title:
            return None

        tenant = str(raw.get("_tenant") or "")
        instance = str(raw.get("_instance") or "")
        site = str(raw.get("_site") or "")
        ext_path = str(raw.get("externalPath") or "")
        source_url = (
            f"https://{tenant}.{instance}.myworkdayjobs.com/{site}{ext_path}"
            if ext_path
            else ""
        )

        return NormalizedJob(
            external_id=f"workday:{tenant}:{external_id}",
            source=self.slug,
            source_url=source_url,
            application_url=source_url,
            company=normalize_whitespace(tenant.replace("-", " ").replace("_", " ").title()),
            title=title,
            description=strip_html(raw.get("jobDescription") or raw.get("shortDescription") or ""),
            location=normalize_whitespace(self._location_of(raw)),
            department=normalize_whitespace(raw.get("jobFamilyGroup") or raw.get("jobFamily") or ""),
            posting_date=_parse_date(raw.get("postedOn") or raw.get("startDate")),
            raw_job_data=raw,
        )


# ---------------------------------------------------------------------------
# SmartRecruiters (mid-market + GCCs: Bosch, Visa alts, consultancies…)
# ---------------------------------------------------------------------------
#: Company IDs as they appear in the SmartRecruiters URL:
#:   https://careers.smartrecruiters.com/<company_id>
#: Or found via their API: https://api.smartrecruiters.com/v1/companies/<company_id>/postings
SMARTRECRUITERS_COMPANIES: list[str] = [
    # ---- Tech / product companies ----
    "Bosch",
    "VisaInc",
    "PublicisSapient",
    "Fractal",
    "Tredence",
    "TigerAnalytics",
    "MuSigma",
    "LatentView",
    "Sigmoid",
    "Quantiphi",
    "Skechers",
    "CarrefourGroup",
    # ---- Indian unicorns / GCCs ----
    "Zendesk",
    "Mindtickle",
    "HighRadius",
    "Whatfix",
    "Darwinbox",
    "Innovaccer",
    "BrowserStack",
    "Sprinklr",
]


class SmartRecruitersSource(_MultiBoardSource):
    """https://api.smartrecruiters.com/v1/companies/{company}/postings — public job-board API.

    SmartRecruiters exposes all active postings without authentication.
    Configure ``SMARTRECRUITERS_COMPANIES`` to add/override the default list.
    """

    slug = "smartrecruiters"
    name = "SmartRecruiters boards"
    description = (
        "First-party career pages on SmartRecruiters (Bosch, Fractal, Tredence, etc.). "
        "Configure SMARTRECRUITERS_COMPANIES."
    )
    homepage = "https://www.smartrecruiters.com"

    BASE_URL = "https://api.smartrecruiters.com/v1/companies"

    @property
    def boards(self) -> list[str]:
        custom = settings.smartrecruiters_companies
        seen: dict[str, None] = {}
        for item in [*SMARTRECRUITERS_COMPANIES, *custom]:
            seen[item] = None
        return list(seen)

    @property
    def is_configured(self) -> bool:
        return True  # ships with a default company list

    def _board_records(self, company: str) -> list[dict[str, Any]]:
        payload = self.get_json(
            f"{self.BASE_URL}/{company}/postings",
            params={"status": "PUBLIC", "limit": 100},
        )
        jobs = payload.get("content", []) if isinstance(payload, dict) else []
        for job in jobs:
            job["_company"] = company
        return jobs

    def _haystack(self, raw: dict[str, Any]) -> str:
        return (
            f"{raw.get('name', '')} "
            f"{raw.get('department', {}).get('label', '')} "
            f"{str(raw.get('jobAd', {}).get('sections', {}).get('jobDescription', {}).get('text', ''))[:2000]}"
        )

    def _location_of(self, raw: dict[str, Any]) -> str:
        loc = raw.get("location") or {}
        parts = [
            loc.get("city") or "",
            loc.get("region") or "",
            loc.get("country") or "",
        ]
        return ", ".join(p for p in parts if p)

    def health_check(self) -> tuple[bool, str]:
        if not self.boards:
            return False, "No SmartRecruiters companies configured."
        try:
            recs = self._board_records(self.boards[0])
            return True, f"SmartRecruiters/{self.boards[0]}: {len(recs)} postings."
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)[:300]

    def normalize_job(self, raw: dict[str, Any]) -> NormalizedJob | None:
        external_id = str(raw.get("id") or "")
        title = normalize_whitespace(raw.get("name") or "")
        company_name = normalize_whitespace(
            (raw.get("company") or {}).get("name") or str(raw.get("_company") or "")
        )
        if not external_id or not title:
            return None

        location_str = self._location_of(raw)
        job_ad = raw.get("jobAd") or {}
        sections = job_ad.get("sections") or {}
        description_parts = [
            sections.get("jobDescription", {}).get("text") or "",
            sections.get("qualifications", {}).get("text") or "",
            sections.get("additionalInformation", {}).get("text") or "",
        ]
        description = strip_html("\n".join(p for p in description_parts if p))

        type_label = str((raw.get("typeOfEmployment") or {}).get("label") or "").lower()
        employment = {
            "permanent": EmploymentType.FULL_TIME,
            "full-time": EmploymentType.FULL_TIME,
            "part-time": EmploymentType.PART_TIME,
            "temporary": EmploymentType.TEMPORARY,
            "contract": EmploymentType.CONTRACT,
            "internship": EmploymentType.INTERNSHIP,
        }.get(type_label, EmploymentType.UNKNOWN)

        return NormalizedJob(
            external_id=f"{raw.get('_company', '')}:{external_id}",
            source=self.slug,
            source_url=raw.get("ref") or "",
            application_url=raw.get("ref") or "",
            company=company_name,
            title=title,
            description=description,
            location=normalize_whitespace(location_str),
            department=str((raw.get("department") or {}).get("label") or ""),
            employment_type=employment,
            posting_date=_parse_date(raw.get("releasedDate") or raw.get("updatedOn")),
            raw_job_data=raw,
        )

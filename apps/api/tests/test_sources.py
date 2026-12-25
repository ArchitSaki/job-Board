"""Connector normalisation, tested against recorded API payload shapes.

No network calls: each test feeds a representative raw record straight into the
connector's ``normalize_job``. This keeps the suite fast, deterministic and
offline while still catching field-mapping regressions.
"""

from __future__ import annotations

from app.models.enums import EmploymentType, RemoteType
from app.sources.aggregators import (
    ArbeitnowSource,
    JobicySource,
    RemoteOKSource,
    RemotiveSource,
)
from app.sources.ats_boards import AdzunaSource, AshbySource, GreenhouseSource, LeverSource
from app.sources.base import CircuitBreaker, RateLimiter
from app.sources.registry import available_sources, enabled_sources, get_source


class TestRemotive:
    RAW = {
        "id": 1234,
        "url": "https://remotive.com/remote-jobs/software-dev/ai-engineer-1234",
        "title": "AI Engineer",
        "company_name": "Acme AI",
        "company_logo": "https://remotive.com/logo.png",
        "category": "Software Development",
        "job_type": "full_time",
        "publication_date": "2026-08-01T10:00:00",
        "candidate_required_location": "India",
        "description": "<p>Requirements</p><ul><li>Python</li><li>RAG</li></ul>",
        "tags": ["python", "rag"],
    }

    def test_normalize(self) -> None:
        job = RemotiveSource().normalize_job(self.RAW)
        assert job is not None
        assert job.external_id == "1234"
        assert job.company == "Acme AI"
        assert job.employment_type == EmploymentType.FULL_TIME
        assert job.remote_type == RemoteType.REMOTE
        assert job.posting_date is not None
        assert "<" not in job.description

    def test_record_without_company_is_skipped(self) -> None:
        assert RemotiveSource().normalize_job({**self.RAW, "company_name": ""}) is None


class TestArbeitnow:
    RAW = {
        "slug": "ai-engineer-acme-123",
        "company_name": "Acme",
        "title": "AI Engineer",
        "description": "<p>Python and FastAPI</p>",
        "remote": True,
        "url": "https://www.arbeitnow.com/jobs/ai-engineer-acme-123",
        "tags": ["python"],
        "job_types": ["full_time"],
        "location": "Berlin",
        "created_at": 1754035200,
    }

    def test_normalize(self) -> None:
        job = ArbeitnowSource().normalize_job(self.RAW)
        assert job is not None
        assert job.external_id == "ai-engineer-acme-123"
        assert job.remote_type == RemoteType.REMOTE
        assert job.employment_type == EmploymentType.FULL_TIME
        assert job.posting_date is not None


class TestJobicy:
    RAW = {
        "id": 99,
        "url": "https://jobicy.com/jobs/99",
        "jobTitle": "Machine Learning Engineer",
        "companyName": "Globex",
        "companyLogo": "https://jobicy.com/logo.png",
        "jobIndustry": ["Engineering"],
        "jobType": ["full-time"],
        "jobGeo": "India",
        "jobDescription": "<p>PyTorch experience</p>",
        "pubDate": "2026-08-10 12:00:00",
        "annualSalaryMin": "1200000",
        "annualSalaryMax": "1800000",
        "salaryCurrency": "INR",
    }

    def test_normalize(self) -> None:
        job = JobicySource().normalize_job(self.RAW)
        assert job is not None
        assert job.salary_min == 1_200_000
        assert job.salary_max == 1_800_000
        assert job.salary_currency == "INR"
        assert job.industry == "Engineering"


class TestRemoteOK:
    RAW = {
        "id": "77",
        "slug": "backend-engineer",
        "company": "Initech",
        "company_logo": "https://remoteok.com/logo.png",
        "position": "Backend Engineer",
        "tags": ["python", "fastapi"],
        "description": "Backend role",
        "location": "Worldwide",
        "salary_min": 60000,
        "salary_max": 90000,
        "date": "2026-08-05T00:00:00+00:00",
        "url": "https://remoteok.com/remote-jobs/77",
        "apply_url": "https://remoteok.com/l/77",
    }

    def test_normalize_prefers_apply_url(self) -> None:
        job = RemoteOKSource().normalize_job(self.RAW)
        assert job is not None
        assert job.application_url == "https://remoteok.com/l/77"
        # Attribution: the original posting URL is always retained.
        assert job.source_url == "https://remoteok.com/remote-jobs/77"
        assert job.salary_currency == "USD"


class TestGreenhouse:
    RAW = {
        "id": 5001,
        "title": "AI Engineer",
        "absolute_url": "https://boards.greenhouse.io/acme/jobs/5001",
        "location": {"name": "Pune, India"},
        "departments": [{"name": "Engineering"}],
        "offices": [{"name": "Pune"}],
        "updated_at": "2026-08-12T09:00:00Z",
        "content": "&lt;p&gt;Requirements&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Python&lt;/li&gt;&lt;/ul&gt;",
        "_board": "acme",
    }

    def test_normalize_unescapes_double_encoded_html(self) -> None:
        job = GreenhouseSource().normalize_job(self.RAW)
        assert job is not None
        assert job.external_id == "acme:5001"
        assert job.location == "Pune, India"
        assert job.department == "Engineering"
        assert "Requirements" in job.description
        assert "&lt;" not in job.description
        assert "<p>" not in job.description

    def test_company_falls_back_to_board_slug(self) -> None:
        job = GreenhouseSource().normalize_job({**self.RAW, "_board": "acme-corp"})
        assert job is not None
        assert job.company == "Acme Corp"


class TestLever:
    RAW = {
        "id": "abc-123",
        "text": "Backend Engineer",
        "hostedUrl": "https://jobs.lever.co/initech/abc-123",
        "applyUrl": "https://jobs.lever.co/initech/abc-123/apply",
        "categories": {
            "commitment": "Full-time",
            "department": "Engineering",
            "location": "Remote",
        },
        "workplaceType": "remote",
        "createdAt": 1754035200000,
        "descriptionPlain": "Build backend services.",
        "lists": [{"text": "Requirements", "content": "<li>Python</li><li>FastAPI</li>"}],
        "additionalPlain": "Nice to have: Docker",
        "_board": "initech",
    }

    def test_normalize_concatenates_list_sections(self) -> None:
        job = LeverSource().normalize_job(self.RAW)
        assert job is not None
        assert job.external_id == "initech:abc-123"
        assert job.employment_type == EmploymentType.FULL_TIME
        assert job.remote_type == RemoteType.REMOTE
        assert job.application_url.endswith("/apply")
        # Requirements live in `lists`, so they must survive into the JD text.
        assert "Requirements" in job.description
        assert "Python" in job.description
        assert "Docker" in job.description


class TestAshby:
    RAW = {
        "id": "xyz-9",
        "title": "ML Engineer",
        "location": "Bangalore, India",
        "department": "AI",
        "employmentType": "FullTime",
        "publishedAt": "2026-08-14T08:30:00Z",
        "jobUrl": "https://jobs.ashbyhq.com/acme/xyz-9",
        "applyUrl": "https://jobs.ashbyhq.com/acme/xyz-9/application",
        "descriptionPlain": "PyTorch and Kubernetes",
        "isRemote": False,
        "organizationName": "Acme",
        "_board": "acme",
    }

    def test_normalize(self) -> None:
        job = AshbySource().normalize_job(self.RAW)
        assert job is not None
        assert job.external_id == "acme:xyz-9"
        assert job.employment_type == EmploymentType.FULL_TIME
        assert job.company == "Acme"
        assert job.department == "AI"


class TestAdzuna:
    RAW = {
        "id": "4001",
        "title": "Python Developer",
        "description": "Django and PostgreSQL",
        "created": "2026-08-15T06:00:00Z",
        "redirect_url": "https://www.adzuna.in/details/4001",
        "company": {"display_name": "Wayne Enterprises"},
        "location": {"display_name": "Mumbai, Maharashtra"},
        "salary_min": 900000,
        "salary_max": 1400000,
        "contract_time": "full_time",
        "category": {"label": "IT Jobs"},
    }

    def test_normalize(self) -> None:
        job = AdzunaSource().normalize_job(self.RAW)
        assert job is not None
        assert job.company == "Wayne Enterprises"
        assert job.salary_min == 900_000
        assert job.salary_currency == "INR"
        assert job.employment_type == EmploymentType.FULL_TIME


class TestRegistry:
    def test_all_sources_are_registered(self) -> None:
        slugs = {source.slug for source in available_sources()}
        assert {
            "remotive",
            "arbeitnow",
            "jobicy",
            "remoteok",
            "greenhouse",
            "lever",
            "ashby",
            "adzuna",
        } <= slugs

    def test_keyed_sources_report_unconfigured(self) -> None:
        assert get_source("adzuna").is_configured is False
        assert get_source("greenhouse").is_configured is False
        assert get_source("remotive").is_configured is True

    def test_enabled_sources_respect_the_disable_list(self) -> None:
        # The test environment sets JOB_SOURCES_ENABLED to empty.
        assert enabled_sources() == []

    def test_every_source_declares_metadata(self) -> None:
        for source in available_sources():
            assert source.slug and source.name
            assert source.homepage.startswith("http")


class TestResilience:
    def test_circuit_breaker_opens_after_threshold(self) -> None:
        breaker = CircuitBreaker(threshold=2, reset_seconds=60)
        assert not breaker.is_open
        breaker.record_failure()
        assert not breaker.is_open
        breaker.record_failure()
        assert breaker.is_open

    def test_success_resets_the_breaker(self) -> None:
        breaker = CircuitBreaker(threshold=2, reset_seconds=60)
        breaker.record_failure()
        breaker.record_success()
        breaker.record_failure()
        assert not breaker.is_open

    def test_rate_limiter_spaces_requests(self) -> None:
        import time

        limiter = RateLimiter(requests_per_second=20)
        started = time.monotonic()
        limiter.acquire()
        limiter.acquire()
        assert time.monotonic() - started >= 0.04

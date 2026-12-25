"""Deterministic parsing: text, taxonomy and job normalisation."""

from __future__ import annotations

import pytest

from app.models.enums import EmploymentType, RemoteType, Seniority
from app.schemas.job import NormalizedJob
from app.services.normalization import (
    detect_country,
    detect_employment_type,
    detect_remote_type,
    detect_seniority,
    enrich_job,
    normalize_salary_range,
    parse_education_requirements,
    parse_experience_range,
    parse_graduation_years,
    parse_salary,
)
from app.services.taxonomy import (
    canonical_location,
    canonical_skill,
    extract_locations,
    extract_roles,
    extract_skills,
)
from app.services.text import (
    canonicalize_url,
    normalize_company,
    normalize_text,
    normalize_title,
    strip_html,
    tokenize,
)


class TestText:
    def test_strip_html_preserves_structure(self) -> None:
        html = "<p>Requirements:</p><ul><li>Python</li><li>FastAPI</li></ul>"
        result = strip_html(html)
        assert "Requirements:" in result
        assert "- Python" in result
        assert "- FastAPI" in result
        assert "<" not in result

    def test_strip_html_decodes_entities(self) -> None:
        assert "R&D" in strip_html("<p>R&amp;D team</p>")

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Node.js", "node.js"),
            ("C++", "c++"),
            ("C#", "c#"),
            ("and AWS.", "and aws"),
            ("Café", "cafe"),
        ],
    )
    def test_normalize_text_keeps_tech_punctuation(self, raw: str, expected: str) -> None:
        assert normalize_text(raw) == expected

    def test_tokenize_preserves_tech_tokens(self) -> None:
        assert "c++" in tokenize("We use C++ and Python")

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Acme Technologies Pvt Ltd", "acme"),
            ("Globex Private Limited", "globex"),
            ("Initech India", "initech"),
        ],
    )
    def test_normalize_company_strips_suffixes(self, raw: str, expected: str) -> None:
        assert normalize_company(raw) == expected

    def test_normalize_title_drops_noise(self) -> None:
        assert normalize_title("Senior Engineer (Remote) [Req #1234]") == "senior engineer"

    def test_canonicalize_url_strips_tracking(self) -> None:
        assert (
            canonicalize_url("https://www.Example.com/jobs/1/?utm_source=x&gh_src=y&id=5#apply")
            == "https://example.com/jobs/1?id=5"
        )

    def test_canonicalize_url_is_stable_across_schemes(self) -> None:
        assert canonicalize_url("http://example.com/a/") == canonicalize_url(
            "https://www.example.com/a"
        )


class TestTaxonomy:
    def test_extract_skills_finds_canonical_names(self) -> None:
        skills = extract_skills("Strong Python, experience with RAG pipelines, pgvector and AWS.")
        assert {"Python", "RAG", "AWS", "Vector Databases"} <= set(skills)

    def test_extract_skills_resolves_aliases(self) -> None:
        assert "Large Language Models" in extract_skills("Experience with LLMs required")
        assert "Kubernetes" in extract_skills("k8s in production")

    def test_extract_skills_respects_word_boundaries(self) -> None:
        # "R" must not match inside "React".
        assert "R" not in extract_skills("We use React on the frontend")

    @pytest.mark.parametrize(
        "text",
        [
            "Provide excellent customer service and express yourself clearly",
            "Aviation technician for express freight operations",
            "Go the extra mile for every customer",
            "Vitamin C supplements and general retail duties",
        ],
    )
    def test_ambiguous_skill_names_do_not_match_plain_english(self, text: str) -> None:
        """'Go', 'C', 'R' and 'Express' are ordinary words as well as skills.

        Matching them in non-technical prose would put fake skills on job cards.
        """
        found = extract_skills(text)
        assert not ({"Go", "C", "R", "Express"} & set(found)), found

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Strong C/C++ and embedded C experience", "C"),
            ("Golang microservices in production", "Go"),
            ("R programming for statistical analysis", "R"),
            ("Node.js with Express.js", "Express"),
        ],
    )
    def test_ambiguous_skills_still_match_unambiguous_phrasings(
        self, text: str, expected: str
    ) -> None:
        assert expected in extract_skills(text)

    def test_connector_tags_are_filtered_to_real_skills(self) -> None:
        """Aggregator tags are noisy; only taxonomy skills should survive."""
        from app.services.normalization import _merge_skills

        merged = _merge_skills(
            ["chat", "apple", "wordpress", "exec", "python"],
            "Build RAG pipelines with FastAPI",
        )
        assert "Python" in merged
        assert "RAG" in merged
        assert "FastAPI" in merged
        for junk in ("chat", "apple", "exec", "wordpress"):
            assert junk not in merged

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [("golang", "Go"), ("sklearn", "scikit-learn"), ("postgres", "PostgreSQL")],
    )
    def test_canonical_skill(self, raw: str, expected: str) -> None:
        assert canonical_skill(raw) == expected

    def test_extract_roles(self) -> None:
        roles = extract_roles("Senior Machine Learning Engineer / Backend Developer")
        assert "ML Engineer" in roles
        assert "Backend Engineer" in roles

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Bengaluru, Karnataka, India", "Bangalore"),
            ("Gurgaon", "Delhi NCR"),
            ("Work From Home", "Remote"),
            ("Hinjewadi, Pune", "Pune"),
        ],
    )
    def test_canonical_location(self, raw: str, expected: str) -> None:
        assert canonical_location(raw) == expected

    def test_extract_locations_multiple(self) -> None:
        assert set(extract_locations("Roles in Pune and Bengaluru")) == {"Pune", "Bangalore"}


class TestSalary:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Compensation: 12-18 LPA", (1_200_000, 1_800_000, "INR")),
            ("Salary 8 LPA", (800_000, None, "INR")),
            ("CTC: 15 lakhs per annum", (1_500_000, None, "INR")),
            ("INR 900000 per year", (900_000, None, "INR")),
            ("$120,000 - $150,000", (120_000, 150_000, "USD")),
        ],
    )
    def test_parse_salary(self, text: str, expected: tuple) -> None:
        low, high, currency, period = parse_salary(text)
        assert (low, high, currency) == expected
        assert period == "YEAR"

    def test_parse_salary_ignores_non_salary_numbers(self) -> None:
        assert parse_salary("Serving 5 lakh users daily")[0] is None

    def test_normalize_salary_range_annualises_monthly(self) -> None:
        assert normalize_salary_range(50_000, 70_000, "INR", "MONTH") == (
            600_000,
            840_000,
            "INR",
            "YEAR",
        )

    def test_normalize_salary_range_orders_bounds(self) -> None:
        low, high, _, _ = normalize_salary_range(900_000, 500_000, "INR", "YEAR")
        assert (low, high) == (500_000, 900_000)


class TestExperience:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Looking for 2-4 years of relevant experience", (2.0, 4.0)),
            ("Minimum 5+ years", (5.0, None)),
            ("3 years of professional experience required", (3.0, None)),
            ("Freshers welcome", (0.0, 1.0)),
            ("No experience details here", (None, None)),
        ],
    )
    def test_parse_experience_range(self, text: str, expected: tuple) -> None:
        assert parse_experience_range(text) == expected


class TestGraduationYear:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Open to 2026 and 2027 batch graduates", [2026, 2027]),
            ("2027 batch only", [2027]),
            ("Graduating in 2028", [2028]),
            ("Passing out 2025/2026", [2025, 2026]),
            ("No year mentioned", []),
        ],
    )
    def test_parse_graduation_years(self, text: str, expected: list[int]) -> None:
        assert parse_graduation_years(text) == expected


class TestClassification:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Fully remote role", RemoteType.REMOTE),
            ("Hybrid - 3 days in office", RemoteType.HYBRID),
            ("This is an on-site position", RemoteType.ONSITE),
            ("Great team", RemoteType.UNKNOWN),
        ],
    )
    def test_detect_remote_type(self, text: str, expected: RemoteType) -> None:
        assert detect_remote_type(text) == expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Software Engineering Internship", EmploymentType.INTERNSHIP),
            ("Full-time permanent role", EmploymentType.FULL_TIME),
            ("6 month contract", EmploymentType.CONTRACT),
        ],
    )
    def test_detect_employment_type(self, text: str, expected: EmploymentType) -> None:
        assert detect_employment_type(text) == expected

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("Senior Backend Engineer", Seniority.SENIOR),
            ("Software Engineering Intern", Seniority.INTERN),
            ("Principal Architect", Seniority.LEAD),
            ("Graduate Software Engineer", Seniority.ENTRY),
        ],
    )
    def test_detect_seniority(self, title: str, expected: Seniority) -> None:
        assert detect_seniority(title) == expected

    def test_detect_country_india(self) -> None:
        assert detect_country("Pune, Maharashtra, India") == "India"
        assert detect_country("Bengaluru") == "India"

    def test_parse_education_requirements(self) -> None:
        found = parse_education_requirements("Must hold a B.E./B.Tech or equivalent degree")
        assert any("B.TECH" in f or "B.E." in f for f in found)


class TestEnrichJob:
    def test_enrich_fills_every_derived_field(self) -> None:
        job = enrich_job(
            NormalizedJob(
                external_id="1",
                source="test",
                company="Acme",
                title="AI Engineer",
                location="Pune, India",
                description=(
                    "<p>Remote-friendly role.</p>"
                    "<ul><li>Python and RAG required</li>"
                    "<li>0-1 years of experience</li>"
                    "<li>2027 batch</li></ul>"
                    "<p>Compensation: 10-14 LPA</p>"
                ),
            )
        )
        assert job.remote_type == RemoteType.REMOTE
        assert job.experience_min == 0.0
        assert job.experience_max == 1.0
        assert job.salary_min == 1_000_000
        assert job.salary_currency == "INR"
        assert job.graduation_years == [2027]
        assert {"Python", "RAG"} <= set(job.skills)
        assert job.country == "India"
        assert "<" not in job.description

    def test_enrich_does_not_override_connector_values(self) -> None:
        job = enrich_job(
            NormalizedJob(
                external_id="1",
                source="test",
                company="Acme",
                title="Engineer",
                remote_type=RemoteType.ONSITE,
                salary_min=500_000,
                salary_currency="INR",
                description="Remote work available. Salary 20 LPA.",
            )
        )
        assert job.remote_type == RemoteType.ONSITE
        assert job.salary_min == 500_000

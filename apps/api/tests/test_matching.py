"""JD analysis, hybrid matching, ranking and deduplication."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models.enums import Recommendation
from app.models.profile import CandidateProfile
from app.services.dedup import compare_jobs, deduplicate_job
from app.services.jd_analysis import analyze_heuristic, analyze_job, split_sections
from app.services.matching import (
    DEFAULT_WEIGHTS,
    build_candidate_snapshot,
    compute_match,
    compute_rank_score,
    score_education,
    score_experience,
    score_location,
    score_salary,
    upsert_match,
)


class TestJDAnalysis:
    def test_split_sections_separates_required_and_preferred(self) -> None:
        sections = split_sections(
            "Requirements:\n- Python\n- RAG\n\nNice to have:\n- AWS\n\n"
            "Responsibilities:\n- Build pipelines\n"
        )
        assert "Python" in sections["requirements"]
        assert "AWS" in sections["preferred"]
        assert "Build pipelines" in sections["responsibilities"]

    def test_preferred_skills_are_not_treated_as_required(self, db: Session, job_factory) -> None:
        job = job_factory(
            description=(
                "Requirements:\n- Strong Python\n- FastAPI\n\n"
                "Nice to have:\n- AWS\n- Kubernetes\n"
            )
        )
        analysis = analyze_heuristic(job)
        assert "Python" in analysis["required_skills"]
        assert "AWS" in analysis["preferred_skills"]
        assert "AWS" not in analysis["required_skills"]

    def test_analysis_is_cached(self, db: Session, ai_job) -> None:
        first = analyze_job(db, ai_job, use_llm=False)
        db.commit()
        second = analyze_job(db, ai_job, use_llm=False)
        assert first.id == second.id

    def test_analysis_extracts_graduation_requirement(self, db: Session, ai_job) -> None:
        analysis = analyze_job(db, ai_job, use_llm=False)
        assert any("2027" in item for item in analysis.graduation_requirements)


class TestMatching:
    def test_strong_match_for_aligned_fresher_role(
        self, db: Session, profile: CandidateProfile, ai_job
    ) -> None:
        analysis = analyze_job(db, ai_job, use_llm=False)
        result = compute_match(build_candidate_snapshot(profile), ai_job, analysis, use_llm=False)

        assert result["match_score"] >= 70
        assert result["recommendation"] in (
            Recommendation.STRONG_APPLY.value,
            Recommendation.APPLY.value,
        )
        assert "Python" in result["matched_skills"]
        assert result["explanation"]

    def test_senior_role_scores_low_for_fresher(
        self, db: Session, profile: CandidateProfile, job_factory
    ) -> None:
        job = job_factory(
            title="Senior Machine Learning Engineer",
            description=(
                "Requirements:\n- 8+ years of experience\n- PyTorch\n- Kubernetes\n- AWS\n"
            ),
        )
        analysis = analyze_job(db, job, use_llm=False)
        result = compute_match(build_candidate_snapshot(profile), job, analysis, use_llm=False)

        assert result["recommendation"] == Recommendation.NOT_ELIGIBLE.value
        assert result["match_score"] <= 40

    def test_graduation_year_mismatch_blocks_eligibility(
        self, db: Session, profile: CandidateProfile, job_factory
    ) -> None:
        job = job_factory(
            title="Graduate Engineer",
            description="Requirements:\n- Python\n- Only 2024 batch graduates are eligible\n",
        )
        analysis = analyze_job(db, job, use_llm=False)
        result = compute_match(build_candidate_snapshot(profile), job, analysis, use_llm=False)

        assert result["recommendation"] == Recommendation.NOT_ELIGIBLE.value
        assert any("2027" in concern or "batch" in concern for concern in result["concerns"])

    def test_excluded_company_is_not_eligible(
        self, db: Session, profile: CandidateProfile, job_factory
    ) -> None:
        profile.preference.excluded_companies = ["Example Corp"]
        db.commit()
        job = job_factory(company="Example Corp", description="Requirements:\n- Python\n")

        analysis = analyze_job(db, job, use_llm=False)
        result = compute_match(build_candidate_snapshot(profile), job, analysis, use_llm=False)

        assert result["recommendation"] == Recommendation.NOT_ELIGIBLE.value

    def test_component_scores_are_all_reported(
        self, db: Session, profile: CandidateProfile, ai_job
    ) -> None:
        analysis = analyze_job(db, ai_job, use_llm=False)
        result = compute_match(build_candidate_snapshot(profile), ai_job, analysis, use_llm=False)

        for component in DEFAULT_WEIGHTS:
            assert component in result["component_scores"]
            assert 0.0 <= result["component_scores"][component] <= 1.0

    def test_custom_weights_change_the_score(
        self, db: Session, profile: CandidateProfile, job_factory
    ) -> None:
        """A candidate strong on skills but wrong on location should score
        differently when location weight is raised."""
        job = job_factory(
            location="Chennai, India",
            description="Requirements:\n- Python\n- RAG\n- FastAPI\n",
        )
        analysis = analyze_job(db, job, use_llm=False)

        baseline = compute_match(build_candidate_snapshot(profile), job, analysis, use_llm=False)[
            "match_score"
        ]

        profile.preference.match_weights = {"location": 0.5, "skills": 0.2}
        db.commit()
        db.refresh(profile)
        weighted = compute_match(build_candidate_snapshot(profile), job, analysis, use_llm=False)[
            "match_score"
        ]

        assert weighted < baseline

    def test_score_is_bounded(self, db: Session, profile: CandidateProfile, ai_job) -> None:
        analysis = analyze_job(db, ai_job, use_llm=False)
        result = compute_match(build_candidate_snapshot(profile), ai_job, analysis, use_llm=False)
        assert 0.0 <= result["match_score"] <= 100.0
        assert 0.0 <= result["confidence"] <= 1.0

    def test_upsert_match_is_idempotent(
        self, db: Session, profile: CandidateProfile, ai_job
    ) -> None:
        analysis = analyze_job(db, ai_job, use_llm=False)
        snapshot = build_candidate_snapshot(profile)
        first = upsert_match(db, snapshot, ai_job, analysis, use_llm=False)
        db.commit()
        second = upsert_match(db, snapshot, ai_job, analysis, use_llm=False)
        db.commit()
        assert first.id == second.id


class TestComponentScores:
    def test_missing_salary_is_neutral_not_zero(
        self, db: Session, profile: CandidateProfile, job_factory
    ) -> None:
        """Most postings hide pay; that must not look like a bad match."""
        job = job_factory(description="Requirements:\n- Python\n")
        result = score_salary(build_candidate_snapshot(profile), job)
        assert 0.4 <= result.score <= 0.8
        assert any("not disclosed" in c.lower() for c in result.concerns)

    def test_salary_above_floor_scores_full(
        self, db: Session, profile: CandidateProfile, job_factory
    ) -> None:
        job = job_factory(description="Requirements:\n- Python\nCompensation: 20 LPA\n")
        assert score_salary(build_candidate_snapshot(profile), job).score == 1.0

    def test_preferred_location_scores_full(
        self, db: Session, profile: CandidateProfile, job_factory
    ) -> None:
        job = job_factory(location="Pune, India")
        assert score_location(build_candidate_snapshot(profile), job).score == 1.0

    def test_foreign_location_scores_low(
        self, db: Session, profile: CandidateProfile, job_factory
    ) -> None:
        job = job_factory(location="Berlin, Germany", description="On site role in Germany")
        assert score_location(build_candidate_snapshot(profile), job).score < 0.5

    def test_entry_level_posting_scores_experience_full(
        self, db: Session, profile: CandidateProfile, job_factory
    ) -> None:
        job = job_factory(
            title="Graduate Software Engineer", description="Requirements:\n- Python\n"
        )
        analysis = analyze_job(db, job, use_llm=False)
        assert score_experience(build_candidate_snapshot(profile), job, analysis).score == 1.0

    def test_matching_graduation_year_is_a_strength(
        self, db: Session, profile: CandidateProfile, ai_job
    ) -> None:
        analysis = analyze_job(db, ai_job, use_llm=False)
        result = score_education(build_candidate_snapshot(profile), ai_job, analysis)
        assert result.score == 1.0
        assert any("2027" in s for s in result.strengths)


class TestRanking:
    def test_fresh_posting_outranks_stale_one(
        self, db: Session, profile: CandidateProfile, job_factory
    ) -> None:
        analysis_source = "Requirements:\n- Python\n- RAG\n"
        fresh = job_factory(description=analysis_source, external_id="fresh")
        stale = job_factory(description=analysis_source, external_id="stale")
        stale.posting_date = datetime.now(UTC) - timedelta(days=90)
        db.commit()

        snapshot = build_candidate_snapshot(profile)
        fresh_match = upsert_match(
            db, snapshot, fresh, analyze_job(db, fresh, use_llm=False), use_llm=False
        )
        stale_match = upsert_match(
            db, snapshot, stale, analyze_job(db, stale, use_llm=False), use_llm=False
        )
        db.commit()

        assert compute_rank_score(fresh_match, fresh) > compute_rank_score(stale_match, stale)

    def test_ineligible_jobs_are_pushed_down(
        self, db: Session, profile: CandidateProfile, job_factory
    ) -> None:
        job = job_factory(description="Requirements:\n- Python\n")
        analysis = analyze_job(db, job, use_llm=False)
        match = upsert_match(db, build_candidate_snapshot(profile), job, analysis, use_llm=False)
        db.commit()

        eligible_rank = compute_rank_score(match, job)
        match.recommendation = Recommendation.NOT_ELIGIBLE.value
        assert compute_rank_score(match, job) < eligible_rank


class TestDeduplication:
    def test_identical_canonical_url_is_duplicate(self, db: Session, job_factory) -> None:
        first = job_factory(source="greenhouse", source_url="https://example.com/jobs/1")
        second = job_factory(
            source="remotive", external_id="other", source_url="https://www.example.com/jobs/1/"
        )
        verdict = compare_jobs(first, second)
        assert verdict.is_duplicate
        assert verdict.confidence == 1.0

    def test_same_role_across_sources_is_duplicate(self, db: Session, job_factory) -> None:
        description = (
            "Requirements:\n- Python\n- RAG\n- FastAPI\n"
            "Responsibilities:\n- Build retrieval augmented generation pipelines\n"
        )
        first = job_factory(
            source="greenhouse",
            company="Acme Technologies Pvt Ltd",
            title="AI Engineer",
            location="Pune, India",
            description=description,
            source_url="https://boards.greenhouse.io/acme/jobs/1",
        )
        second = job_factory(
            source="remotive",
            external_id="rem-1",
            company="Acme Technologies",
            title="AI Engineer (Remote)",
            location="Pune",
            description=description,
            source_url="https://remotive.com/jobs/99",
        )
        assert compare_jobs(first, second).is_duplicate

    def test_different_companies_are_not_duplicates(self, db: Session, job_factory) -> None:
        first = job_factory(company="Acme", title="AI Engineer")
        second = job_factory(
            company="Globex",
            title="AI Engineer",
            external_id="g-1",
            source_url="https://globex.com/jobs/1",
        )
        assert not compare_jobs(first, second).is_duplicate

    def test_different_locations_reduce_confidence(self, db: Session, job_factory) -> None:
        first = job_factory(company="Acme", title="AI Engineer", location="Pune, India")
        second = job_factory(
            company="Acme",
            title="AI Engineer",
            location="Chennai, India",
            external_id="a-2",
            source_url="https://acme.com/jobs/2",
        )
        assert not compare_jobs(first, second).is_duplicate

    def test_deduplicate_prefers_first_party_board_as_canonical(
        self, db: Session, job_factory
    ) -> None:
        description = "Requirements:\n- Python\n- RAG\n- FastAPI\n- PostgreSQL\n- Docker\n"
        aggregator = job_factory(
            source="remotive",
            company="Acme",
            title="AI Engineer",
            location="Pune",
            description=description,
            source_url="https://remotive.com/jobs/1",
        )
        first_party = job_factory(
            source="greenhouse",
            external_id="gh-1",
            company="Acme",
            title="AI Engineer",
            location="Pune",
            description=description,
            source_url="https://boards.greenhouse.io/acme/jobs/1",
        )

        group = deduplicate_job(db, first_party)
        db.commit()

        assert group is not None
        assert group.canonical_job_id == first_party.id
        assert str(aggregator.id) in group.duplicate_job_ids
        assert set(group.sources) == {"greenhouse", "remotive"}

        db.refresh(aggregator)
        assert aggregator.is_active is False
        assert aggregator.duplicate_of_id == first_party.id

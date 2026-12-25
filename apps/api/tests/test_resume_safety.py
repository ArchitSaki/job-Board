"""Resume safety — the most important tests in this repository.

These encode the project's hard rule: the AI may reorder and reword, but it may
never invent a skill, employer, metric, degree or achievement.
"""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.models.enums import ProvenanceType
from app.models.job import Job
from app.models.profile import CandidateProfile
from app.schemas.resume import ResumeBullet, ResumeDocument, ResumeSkillGroup
from app.services.jd_analysis import analyze_job
from app.services.matching import build_candidate_snapshot, compute_match
from app.services.provenance import build_corpus, guard_document, verify_claim
from app.services.resume_builder import build_document
from app.services.tailoring import tailor_resume


class TestSpecMandatedSafety:
    """The two scenarios named explicitly in the product specification."""

    def test_system_must_not_claim_aws_when_jd_requires_it(
        self, db: Session, profile: CandidateProfile, ai_job: Job
    ) -> None:
        """Candidate has Python + RAG. JD wants Python + RAG + AWS.

        The system must report AWS as *missing* and must never assert the
        candidate has it.
        """
        analysis = analyze_job(db, ai_job, use_llm=False)
        assert "AWS" in analysis.required_skills

        snapshot = build_candidate_snapshot(profile)
        assert "Python" in snapshot.skills
        assert "RAG" in snapshot.skills
        assert "AWS" not in snapshot.skills

        result = compute_match(snapshot, ai_job, analysis, use_llm=False)

        assert "AWS" in result["missing_requirements"]
        assert "AWS" not in result["matched_skills"]

        # No strength may assert AWS experience.
        for strength in result["strengths"]:
            assert "aws" not in strength.lower(), f"claimed AWS in strength: {strength!r}"

        # And the tailored resume must not contain AWS anywhere.
        tailored = tailor_resume(db, profile, ai_job, analysis, use_llm=False)
        assert "aws" not in tailored.plain_text.lower()

    def test_llm_invented_skill_is_rejected(self, db: Session, profile: CandidateProfile) -> None:
        """A bullet crediting an unlisted technology must be dropped."""
        document = build_document(profile)
        document.experiences[0].bullets.append(
            ResumeBullet(text="Deployed production workloads on AWS using Kubernetes")
        )
        document.skill_groups.append(ResumeSkillGroup(category="Cloud", skills=["AWS"]))

        guarded, report = guard_document(document, profile)

        surviving = [b.text for e in guarded.experiences for b in e.bullets]
        assert "Deployed production workloads on AWS using Kubernetes" not in surviving

        rejected = [claim.text for claim in report.rejected_claims]
        assert any("AWS" in text for text in rejected)

        # The fabricated skill must not survive in the skills section either.
        assert "AWS" not in [s for g in guarded.skill_groups for s in g.skills]
        assert not report.is_clean


class TestProvenanceGuard:
    def test_verbatim_profile_bullet_is_verified(
        self, db: Session, profile: CandidateProfile
    ) -> None:
        corpus = build_corpus(profile)
        verdict = verify_claim(
            corpus,
            "Built a retrieval augmented generation pipeline using Python and FastAPI",
        )
        assert verdict.accepted
        assert verdict.source_type == ProvenanceType.EXPERIENCE
        assert verdict.source_id

    def test_reworded_bullet_keeping_same_facts_is_verified(
        self, db: Session, profile: CandidateProfile
    ) -> None:
        """Rewording is explicitly allowed — only new facts are not."""
        corpus = build_corpus(profile)
        verdict = verify_claim(
            corpus,
            "Engineered a retrieval augmented generation pipeline with Python and FastAPI",
        )
        assert verdict.accepted, verdict.reason

    def test_invented_metric_is_rejected(self, db: Session, profile: CandidateProfile) -> None:
        """Fabricated numbers are the most damaging failure mode."""
        corpus = build_corpus(profile)
        verdict = verify_claim(
            corpus,
            "Built a retrieval augmented generation pipeline using Python "
            "and FastAPI, reducing latency by 47%",
        )
        assert not verdict.accepted
        assert "metric" in verdict.reason.lower()

    def test_invented_employer_is_rejected(self, db: Session, profile: CandidateProfile) -> None:
        corpus = build_corpus(profile)
        verdict = verify_claim(corpus, "Led the platform team at Google for three years")
        assert not verdict.accepted

    def test_invented_degree_is_rejected(self, db: Session, profile: CandidateProfile) -> None:
        corpus = build_corpus(profile)
        verdict = verify_claim(corpus, "PhD in Computer Science from Stanford University")
        assert not verdict.accepted

    def test_unverified_skill_is_excluded_from_corpus(
        self, db: Session, profile: CandidateProfile
    ) -> None:
        """Skills the candidate marked as unverified may not be claimed."""
        from tests.conftest import make_skill

        db.add(make_skill(profile.id, "Kubernetes", verified=False))
        db.commit()
        db.refresh(profile)

        corpus = build_corpus(profile)
        assert "Kubernetes" not in corpus.skills

        verdict = verify_claim(corpus, "Orchestrated deployments with Kubernetes")
        assert not verdict.accepted

    @pytest.mark.parametrize(
        "claim",
        [
            "Achieved AWS Solutions Architect certification",
            "Managed a team of 12 engineers",
            "Increased revenue by 30% year over year",
            "Contributed to TensorFlow core",
        ],
    )
    def test_common_fabrications_are_rejected(
        self, db: Session, profile: CandidateProfile, claim: str
    ) -> None:
        corpus = build_corpus(profile)
        assert not verify_claim(corpus, claim).accepted, f"accepted fabrication: {claim!r}"


class TestTailoringSafety:
    def test_tailored_resume_only_contains_verified_skills(
        self, db: Session, profile: CandidateProfile, ai_job: Job
    ) -> None:
        analysis = analyze_job(db, ai_job, use_llm=False)
        result = tailor_resume(db, profile, ai_job, analysis, use_llm=False)

        verified = build_corpus(profile).skills
        for group in result.document.skill_groups:
            for skill in group.skills:
                assert skill in verified, f"unverified skill on resume: {skill}"

    def test_every_surviving_bullet_carries_provenance(
        self, db: Session, profile: CandidateProfile, ai_job: Job
    ) -> None:
        analysis = analyze_job(db, ai_job, use_llm=False)
        result = tailor_resume(db, profile, ai_job, analysis, use_llm=False)

        bullets = [
            bullet
            for item in (*result.document.experiences, *result.document.projects)
            for bullet in item.bullets
        ]
        assert bullets, "tailoring produced no bullets"
        for bullet in bullets:
            assert bullet.verified
            assert bullet.source_id
            assert bullet.source_type != ProvenanceType.UNVERIFIED

    def test_tailoring_reorders_but_does_not_add(
        self, db: Session, profile: CandidateProfile, ai_job: Job
    ) -> None:
        """The tailored bullet set must be a subset of the master's."""
        master = build_document(profile)
        master_bullets = {
            bullet.text
            for item in (*master.experiences, *master.projects)
            for bullet in item.bullets
        }

        analysis = analyze_job(db, ai_job, use_llm=False)
        result = tailor_resume(db, profile, ai_job, analysis, use_llm=False)
        tailored_bullets = {
            bullet.text
            for item in (*result.document.experiences, *result.document.projects)
            for bullet in item.bullets
        }

        assert tailored_bullets <= master_bullets

    def test_empty_document_guards_cleanly(self, db: Session, profile: CandidateProfile) -> None:
        guarded, report = guard_document(ResumeDocument(), profile)
        assert report.total_claims == 0
        assert report.is_clean
        assert guarded.experiences == []

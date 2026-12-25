"""Application lifecycle, human-in-the-loop gates, ATS and analytics."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.application import Reminder
from app.models.enums import ApplicationStatus, ReminderStatus, ResumeVersionStatus
from app.models.profile import CandidateProfile
from app.services.analytics import build_overview, compute_metrics
from app.services.applications import (
    TransitionError,
    applications_needing_follow_up,
    can_transition,
    change_status,
    create_application,
    mark_applied,
)
from app.services.ats import analyze_resume
from app.services.jd_analysis import analyze_job
from app.services.resume_builder import build_document, document_to_text


class TestStateTransitions:
    def test_forward_transitions_are_allowed(self) -> None:
        assert can_transition(ApplicationStatus.SAVED, ApplicationStatus.APPLIED)
        assert can_transition(ApplicationStatus.APPLIED, ApplicationStatus.OA)
        assert can_transition(ApplicationStatus.OA, ApplicationStatus.INTERVIEW)

    def test_terminal_states_only_reopen_into_the_pipeline(self) -> None:
        assert not can_transition(ApplicationStatus.REJECTED, ApplicationStatus.OFFER)
        assert can_transition(ApplicationStatus.REJECTED, ApplicationStatus.SAVED)
        assert can_transition(ApplicationStatus.WITHDRAWN, ApplicationStatus.APPLIED)

    def test_invalid_transition_raises(self, db: Session, user, job_factory) -> None:
        job = job_factory()
        application = create_application(db, user.id, job)
        db.commit()
        change_status(db, application, ApplicationStatus.REJECTED)
        db.commit()

        with pytest.raises(TransitionError):
            change_status(db, application, ApplicationStatus.OFFER)

    def test_applying_records_timestamp_and_event(self, db: Session, user, job_factory) -> None:
        job = job_factory()
        application = create_application(db, user.id, job)
        db.commit()

        change_status(db, application, ApplicationStatus.APPLIED)
        db.commit()

        assert application.applied_at is not None
        assert any(e.to_status == ApplicationStatus.APPLIED.value for e in application.events)

    def test_first_response_timestamp_is_set_once(self, db: Session, user, job_factory) -> None:
        job = job_factory()
        application = create_application(db, user.id, job)
        change_status(db, application, ApplicationStatus.APPLIED)
        db.commit()

        change_status(db, application, ApplicationStatus.OA)
        db.commit()
        first_response = application.first_response_at
        assert first_response is not None

        change_status(db, application, ApplicationStatus.INTERVIEW)
        db.commit()
        assert application.first_response_at == first_response

    def test_applying_schedules_a_follow_up_reminder(self, db: Session, user, job_factory) -> None:
        job = job_factory()
        application = create_application(db, user.id, job)
        change_status(db, application, ApplicationStatus.APPLIED)
        db.commit()

        reminders = db.query(Reminder).filter(Reminder.application_id == application.id).all()
        assert reminders
        assert reminders[0].status == ReminderStatus.PENDING.value

    def test_rejection_dismisses_pending_follow_ups(self, db: Session, user, job_factory) -> None:
        job = job_factory()
        application = create_application(db, user.id, job)
        change_status(db, application, ApplicationStatus.APPLIED)
        db.commit()

        change_status(db, application, ApplicationStatus.REJECTED)
        db.commit()

        reminders = db.query(Reminder).filter(Reminder.application_id == application.id).all()
        assert all(r.status != ReminderStatus.PENDING.value for r in reminders)
        assert application.closed_at is not None

    def test_interview_status_creates_an_interview_record(
        self, db: Session, user, job_factory
    ) -> None:
        job = job_factory()
        application = create_application(db, user.id, job)
        change_status(db, application, ApplicationStatus.TECHNICAL_INTERVIEW)
        db.commit()
        db.refresh(application)
        assert application.interviews

    def test_follow_up_detection_uses_elapsed_time(self, db: Session, user, job_factory) -> None:
        job = job_factory()
        application = create_application(db, user.id, job)
        mark_applied(db, application)
        application.applied_at = datetime.now(UTC) - timedelta(days=10)
        db.commit()

        assert application in applications_needing_follow_up(db, user.id)

    def test_creating_an_application_twice_returns_the_same_row(
        self, db: Session, user, job_factory
    ) -> None:
        job = job_factory()
        first = create_application(db, user.id, job)
        db.commit()
        second = create_application(db, user.id, job)
        db.commit()
        assert first.id == second.id


class TestHumanInTheLoop:
    def test_marking_applied_requires_confirmation(
        self, client: TestClient, auth_headers, job_factory
    ) -> None:
        job = job_factory()
        created = client.post(
            "/api/v1/applications", headers=auth_headers, json={"job_id": str(job.id)}
        ).json()

        refused = client.post(
            f"/api/v1/applications/{created['id']}/applied",
            headers=auth_headers,
            json={"confirm": False},
        )
        assert refused.status_code == 422
        assert "does not submit applications" in refused.json()["error"]["message"]

        accepted = client.post(
            f"/api/v1/applications/{created['id']}/applied",
            headers=auth_headers,
            json={"confirm": True},
        )
        assert accepted.status_code == 200
        assert accepted.json()["status"] == ApplicationStatus.APPLIED.value

    def test_resume_export_requires_approval(
        self, client: TestClient, auth_headers, job_factory
    ) -> None:
        job = job_factory(description="Requirements:\n- Python\n- RAG\n")

        client.post("/api/v1/profile/skills", headers=auth_headers, json={"name": "Python"})
        client.post(
            "/api/v1/profile/experience",
            headers=auth_headers,
            json={
                "company": "Acme",
                "title": "Intern",
                "responsibilities": ["Built services with Python"],
                "technologies": ["Python"],
            },
        )

        version = client.post(
            "/api/v1/resumes/tailor/sync", headers=auth_headers, json={"job_id": str(job.id)}
        )
        assert version.status_code == 200
        version_id = version.json()["id"]
        assert version.json()["status"] == ResumeVersionStatus.DRAFT.value

        blocked = client.post(
            f"/api/v1/resumes/versions/{version_id}/export",
            headers=auth_headers,
            json={"format": "pdf"},
        )
        assert blocked.status_code == 422
        assert "approve" in blocked.json()["error"]["message"].lower()

        assert (
            client.post(
                f"/api/v1/resumes/versions/{version_id}/approve",
                headers=auth_headers,
                json={"confirm": True},
            ).status_code
            == 200
        )

        exported = client.post(
            f"/api/v1/resumes/versions/{version_id}/export",
            headers=auth_headers,
            json={"format": "pdf"},
        )
        assert exported.status_code == 200
        assert exported.content.startswith(b"%PDF")

    def test_approval_requires_explicit_confirm(
        self, client: TestClient, auth_headers, job_factory
    ) -> None:
        job = job_factory()
        client.post("/api/v1/profile/skills", headers=auth_headers, json={"name": "Python"})
        version = client.post(
            "/api/v1/resumes/tailor/sync", headers=auth_headers, json={"job_id": str(job.id)}
        ).json()

        response = client.post(
            f"/api/v1/resumes/versions/{version['id']}/approve",
            headers=auth_headers,
            json={"confirm": False},
        )
        assert response.status_code == 422

    def test_editing_a_version_revokes_approval(
        self, client: TestClient, auth_headers, job_factory
    ) -> None:
        job = job_factory()
        client.post("/api/v1/profile/skills", headers=auth_headers, json={"name": "Python"})
        version = client.post(
            "/api/v1/resumes/tailor/sync", headers=auth_headers, json={"job_id": str(job.id)}
        ).json()

        client.post(
            f"/api/v1/resumes/versions/{version['id']}/approve",
            headers=auth_headers,
            json={"confirm": True},
        )
        edited = client.put(
            f"/api/v1/resumes/versions/{version['id']}",
            headers=auth_headers,
            json={"content": version["content"]},
        )
        assert edited.status_code == 200
        assert edited.json()["approved_at"] is None
        assert edited.json()["status"] == ResumeVersionStatus.DRAFT.value


class TestATS:
    def test_report_scores_and_lists_missing_keywords(
        self, db: Session, profile: CandidateProfile, ai_job
    ) -> None:
        document = build_document(profile)
        analysis = analyze_job(db, ai_job, use_llm=False)
        report = analyze_resume(document, document_to_text(document), ai_job, analysis)

        assert 0 <= report.overall_score <= 100
        assert "AWS" in [k.keyword for k in report.missing_keywords]
        assert "Python" in [k.keyword for k in report.matched_keywords]
        assert report.suggestions
        assert "does not reproduce" in report.disclaimer

    def test_missing_sections_are_flagged(
        self, db: Session, profile: CandidateProfile, ai_job
    ) -> None:
        from app.schemas.resume import ResumeDocument

        analysis = analyze_job(db, ai_job, use_llm=False)
        report = analyze_resume(ResumeDocument(), "", ai_job, analysis)

        assert "experience" in report.sections_missing
        assert any(issue.severity == "error" for issue in report.issues)
        assert report.overall_score < 50

    def test_suggestions_do_not_encourage_lying(
        self, db: Session, profile: CandidateProfile, ai_job
    ) -> None:
        document = build_document(profile)
        analysis = analyze_job(db, ai_job, use_llm=False)
        report = analyze_resume(document, document_to_text(document), ai_job, analysis)

        joined = " ".join(report.suggestions).lower()
        assert "only add them if you genuinely have them" in joined


class TestAnalytics:
    def test_small_samples_are_marked_insignificant(self, db: Session, user, job_factory) -> None:
        job = job_factory()
        application = create_application(db, user.id, job)
        mark_applied(db, application)
        db.commit()

        metrics = {m.key: m for m in compute_metrics([application])}
        assert metrics["response_rate"].is_significant is False
        assert metrics["response_rate"].sample_size == 1

    def test_overview_reports_sample_size_warning(self, db: Session, user, job_factory) -> None:
        job = job_factory()
        application = create_application(db, user.id, job)
        mark_applied(db, application)
        db.commit()

        overview = build_overview(db, user.id)
        assert overview.min_sample_size >= 1
        assert any(not insight.is_significant for insight in overview.insights)

    def test_no_applications_yields_an_honest_message(self, db: Session, user) -> None:
        overview = build_overview(db, user.id)
        assert overview.insights[0].sample_size == 0
        assert overview.insights[0].is_significant is False
        assert "No applications tracked yet" in overview.insights[0].title

    def test_funnel_counts_are_monotonic(self, db: Session, user, job_factory) -> None:
        for index in range(3):
            job = job_factory(external_id=f"funnel-{index}")
            application = create_application(db, user.id, job)
            mark_applied(db, application)
        db.commit()

        overview = build_overview(db, user.id)
        counts = [stage.count for stage in overview.funnel]
        assert counts == sorted(counts, reverse=True)


class TestKanban:
    def test_board_groups_by_status(self, client: TestClient, auth_headers, job_factory) -> None:
        job = job_factory()
        created = client.post(
            "/api/v1/applications", headers=auth_headers, json={"job_id": str(job.id)}
        ).json()
        client.patch(
            f"/api/v1/applications/{created['id']}",
            headers=auth_headers,
            json={"status": "SHORTLISTED"},
        )

        board = client.get("/api/v1/applications/board", headers=auth_headers).json()
        lanes = {column["status"]: column["count"] for column in board["columns"]}
        assert lanes["SHORTLISTED"] == 1
        assert board["total"] == 1
        assert [c["status"] for c in board["terminal"]] == ["REJECTED", "WITHDRAWN"]

    def test_reorder_persists_positions(
        self, client: TestClient, auth_headers, job_factory
    ) -> None:
        ids = []
        for index in range(2):
            job = job_factory(external_id=f"board-{index}")
            ids.append(
                client.post(
                    "/api/v1/applications", headers=auth_headers, json={"job_id": str(job.id)}
                ).json()["id"]
            )

        response = client.post(
            "/api/v1/applications/board/reorder",
            headers=auth_headers,
            json={"status": "SAVED", "application_ids": list(reversed(ids))},
        )
        assert response.status_code == 200

    def test_today_actions_endpoint(self, client: TestClient, auth_headers) -> None:
        response = client.get("/api/v1/applications/today", headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["summary"]

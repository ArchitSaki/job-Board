"""API contract tests: authentication, authorisation and the main flows."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session


class TestAuth:
    def test_register_returns_tokens_and_creates_profile(self, client: TestClient) -> None:
        response = client.post(
            "/api/v1/auth/register",
            json={"email": "new@example.com", "password": "Str0ngPass!23", "full_name": "New User"},
        )
        assert response.status_code == 201
        body = response.json()
        assert body["tokens"]["access_token"]
        assert body["user"]["email"] == "new@example.com"
        # The first account is the instance owner.
        assert body["user"]["is_superuser"] is True

        headers = {"Authorization": f"Bearer {body['tokens']['access_token']}"}
        assert client.get("/api/v1/profile", headers=headers).status_code == 200

    def test_duplicate_email_conflicts(self, client: TestClient) -> None:
        payload = {"email": "dup@example.com", "password": "Str0ngPass!23"}
        assert client.post("/api/v1/auth/register", json=payload).status_code == 201
        response = client.post("/api/v1/auth/register", json=payload)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "conflict"

    def test_weak_password_is_rejected(self, client: TestClient) -> None:
        response = client.post(
            "/api/v1/auth/register", json={"email": "weak@example.com", "password": "password"}
        )
        assert response.status_code == 422

    def test_login_with_wrong_password_fails(self, client: TestClient) -> None:
        client.post(
            "/api/v1/auth/register",
            json={"email": "login@example.com", "password": "Str0ngPass!23"},
        )
        response = client.post(
            "/api/v1/auth/login", json={"email": "login@example.com", "password": "WrongPass!23"}
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_credentials"
        # The message must not reveal whether the account exists.
        assert "email or password" in response.json()["error"]["message"].lower()

    def test_login_with_unknown_email_gives_same_error(self, client: TestClient) -> None:
        response = client.post(
            "/api/v1/auth/login", json={"email": "nobody@example.com", "password": "Str0ngPass!23"}
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_credentials"

    def test_refresh_issues_new_tokens(self, client: TestClient) -> None:
        registered = client.post(
            "/api/v1/auth/register",
            json={"email": "refresh@example.com", "password": "Str0ngPass!23"},
        ).json()
        response = client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": registered["tokens"]["refresh_token"]},
        )
        assert response.status_code == 200
        assert response.json()["access_token"]

    def test_access_token_cannot_be_used_as_refresh_token(self, client: TestClient) -> None:
        registered = client.post(
            "/api/v1/auth/register",
            json={"email": "swap@example.com", "password": "Str0ngPass!23"},
        ).json()
        response = client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": registered["tokens"]["access_token"]},
        )
        assert response.status_code == 400


class TestAuthorization:
    def test_protected_routes_require_a_token(self, client: TestClient) -> None:
        for path in (
            "/api/v1/profile",
            "/api/v1/jobs",
            "/api/v1/applications",
            "/api/v1/dashboard",
        ):
            assert client.get(path).status_code == 401, path

    def test_invalid_token_is_rejected(self, client: TestClient) -> None:
        response = client.get(
            "/api/v1/profile", headers={"Authorization": "Bearer not-a-real-token"}
        )
        assert response.status_code == 401

    def test_users_cannot_read_each_others_applications(
        self, client: TestClient, db: Session, job_factory
    ) -> None:
        job = job_factory()

        first = client.post(
            "/api/v1/auth/register",
            json={"email": "owner@example.com", "password": "Str0ngPass!23"},
        ).json()
        second = client.post(
            "/api/v1/auth/register",
            json={"email": "intruder@example.com", "password": "Str0ngPass!23"},
        ).json()

        owner_headers = {"Authorization": f"Bearer {first['tokens']['access_token']}"}
        intruder_headers = {"Authorization": f"Bearer {second['tokens']['access_token']}"}

        created = client.post(
            "/api/v1/applications", headers=owner_headers, json={"job_id": str(job.id)}
        )
        assert created.status_code == 201
        application_id = created.json()["id"]

        assert (
            client.get(
                f"/api/v1/applications/{application_id}", headers=intruder_headers
            ).status_code
            == 404
        )
        assert (
            client.delete(
                f"/api/v1/applications/{application_id}", headers=intruder_headers
            ).status_code
            == 404
        )

    def test_unknown_resource_returns_404(self, client: TestClient, auth_headers) -> None:
        response = client.get(f"/api/v1/jobs/{uuid.uuid4()}", headers=auth_headers)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


class TestProfileApi:
    def test_profile_crud_round_trip(self, client: TestClient, auth_headers) -> None:
        updated = client.put(
            "/api/v1/profile",
            headers=auth_headers,
            json={"full_name": "KC", "location": "Pune", "summary": "Student"},
        )
        assert updated.status_code == 200
        assert updated.json()["full_name"] == "KC"

        education = client.post(
            "/api/v1/profile/education",
            headers=auth_headers,
            json={"degree": "B.E.", "branch": "Computer", "graduation_year": 2027},
        )
        assert education.status_code == 201

        skill = client.post("/api/v1/profile/skills", headers=auth_headers, json={"name": "python"})
        assert skill.status_code == 201
        # Skill names are canonicalised on write.
        assert skill.json()["name"] == "Python"

        profile = client.get("/api/v1/profile", headers=auth_headers).json()
        assert len(profile["educations"]) == 1
        assert len(profile["skills"]) == 1

    def test_duplicate_skill_is_merged_not_duplicated(
        self, client: TestClient, auth_headers
    ) -> None:
        client.post("/api/v1/profile/skills", headers=auth_headers, json={"name": "Python"})
        client.post(
            "/api/v1/profile/skills",
            headers=auth_headers,
            json={"name": "python", "proficiency": "EXPERT"},
        )
        skills = client.get("/api/v1/profile/skills", headers=auth_headers).json()
        assert len(skills) == 1
        assert skills[0]["proficiency"] == "EXPERT"

    def test_years_of_experience_is_derived_from_experiences(
        self, client: TestClient, auth_headers
    ) -> None:
        client.post(
            "/api/v1/profile/experience",
            headers=auth_headers,
            json={
                "company": "Acme",
                "title": "Intern",
                "start_date": "2025-01-01",
                "end_date": "2025-07-01",
            },
        )
        profile = client.get("/api/v1/profile", headers=auth_headers).json()
        assert profile["years_of_experience"] == 0.5

    def test_completeness_reports_missing_items(self, client: TestClient, auth_headers) -> None:
        response = client.get("/api/v1/profile/completeness", headers=auth_headers)
        assert response.status_code == 200
        body = response.json()
        assert body["score"] < 100
        assert body["missing"]
        assert body["ready_for_matching"] is False

    def test_preferences_round_trip(self, client: TestClient, auth_headers) -> None:
        response = client.put(
            "/api/v1/profile/preferences",
            headers=auth_headers,
            json={
                "target_roles": ["AI Engineer"],
                "locations": ["Pune"],
                "min_salary": 800000,
                "remote_preference": "REMOTE",
            },
        )
        assert response.status_code == 200
        assert response.json()["target_roles"] == ["AI Engineer"]


class TestJobsApi:
    def test_list_and_detail(self, client: TestClient, auth_headers, job_factory) -> None:
        job = job_factory()
        listing = client.get("/api/v1/jobs", headers=auth_headers)
        assert listing.status_code == 200
        assert listing.json()["total"] == 1

        detail = client.get(f"/api/v1/jobs/{job.id}", headers=auth_headers)
        assert detail.status_code == 200
        assert detail.json()["company"] == job.company

    def test_save_and_unsave(self, client: TestClient, auth_headers, job_factory) -> None:
        job = job_factory()
        assert client.post(f"/api/v1/jobs/{job.id}/save", headers=auth_headers).status_code == 200

        saved = client.get("/api/v1/jobs/saved", headers=auth_headers).json()
        assert saved["total"] == 1
        assert saved["items"][0]["is_saved"] is True

        assert client.delete(f"/api/v1/jobs/{job.id}/save", headers=auth_headers).status_code == 200
        assert client.get("/api/v1/jobs/saved", headers=auth_headers).json()["total"] == 0

    def test_analyze_and_match_endpoints(
        self, client: TestClient, auth_headers, job_factory
    ) -> None:
        job = job_factory()
        analysis = client.post(f"/api/v1/jobs/{job.id}/analyze", headers=auth_headers)
        assert analysis.status_code == 200
        assert analysis.json()["required_skills"]

        match = client.post(f"/api/v1/jobs/{job.id}/match", headers=auth_headers)
        assert match.status_code == 200
        assert 0 <= match.json()["match_score"] <= 100

    def test_natural_language_search_reports_interpretation(
        self, client: TestClient, auth_headers
    ) -> None:
        response = client.post(
            "/api/v1/jobs/search/parse",
            headers=auth_headers,
            json={"query": "Find AI/ML fresher jobs in Pune and Bangalore paying at least 8 LPA"},
        )
        assert response.status_code == 200
        body = response.json()
        assert "AI Engineer" in body["filters"]["roles"]
        assert set(body["filters"]["locations"]) == {"Pune", "Bangalore"}
        assert body["filters"]["min_salary"] == 800_000
        assert body["filters"]["max_experience_years"] == 1.0
        assert body["interpretation"]

    def test_saved_search_round_trip(self, client: TestClient, auth_headers) -> None:
        created = client.post(
            "/api/v1/jobs/saved-searches",
            headers=auth_headers,
            json={"name": "AI roles in Pune", "filters": {"roles": ["AI Engineer"]}},
        )
        assert created.status_code == 201
        listed = client.get("/api/v1/jobs/saved-searches", headers=auth_headers).json()
        assert len(listed) == 1
        assert (
            client.delete(
                f"/api/v1/jobs/saved-searches/{created.json()['id']}", headers=auth_headers
            ).status_code
            == 200
        )

    def test_sources_are_listed_and_toggleable(self, client: TestClient, auth_headers) -> None:
        sources = client.get("/api/v1/jobs/sources", headers=auth_headers).json()
        assert sources
        slug = sources[0]["slug"]
        response = client.patch(
            f"/api/v1/jobs/sources/{slug}", headers=auth_headers, json={"is_enabled": False}
        )
        assert response.status_code == 200
        assert response.json()["is_enabled"] is False


class TestSystemApi:
    def test_health_is_public(self, client: TestClient) -> None:
        assert client.get("/health").status_code == 200

    def test_config_never_leaks_secrets(self, client: TestClient, auth_headers) -> None:
        body = client.get("/api/v1/system/config", headers=auth_headers).json()
        serialised = str(body).lower()
        for secret in ("api_key", "jwt_secret", "password", "sk-"):
            assert secret not in serialised

    def test_status_reports_degraded_capabilities_honestly(
        self, client: TestClient, auth_headers
    ) -> None:
        body = client.get("/api/v1/system/status", headers=auth_headers).json()
        assert body["llm_provider"] == "heuristic"
        assert body["llm_configured"] is False
        assert body["queue_mode"] == "inline"

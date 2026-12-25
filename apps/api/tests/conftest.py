"""Shared pytest fixtures.

Each test runs against a fresh in-file SQLite database so the suite never
touches a developer's real data and never needs Docker.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

# Configure the environment before any application module is imported.
_TMP_DIR = Path(tempfile.mkdtemp(prefix="jobpilot-tests-"))
os.environ.update(
    APP_ENV="test",
    DATABASE_URL=f"sqlite:///{(_TMP_DIR / 'test.db').as_posix()}",
    REDIS_URL="",
    JWT_SECRET="test-secret-key-that-is-definitely-long-enough-1234567890",
    LLM_PROVIDER="heuristic",
    EMBEDDING_PROVIDER="hashing",
    JOB_SOURCES_ENABLED="",
    STORAGE_DIR=str(_TMP_DIR / "storage"),
    RATE_LIMIT_PER_MINUTE="0",
    LOG_LEVEL="WARNING",
    MIN_SAMPLE_SIZE="8",
)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.job import Job  # noqa: E402
from app.models.profile import (  # noqa: E402
    CandidateProfile,
    Education,
    Experience,
    Preference,
    Project,
    Skill,
)
from app.models.user import User  # noqa: E402
from app.schemas.job import NormalizedJob  # noqa: E402
from app.services.normalization import build_job_fields, enrich_job  # noqa: E402
from app.services.text import normalize_text  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _create_schema() -> Iterator[None]:
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture(autouse=True)
def _clean_tables() -> Iterator[None]:
    """Truncate every table between tests for full isolation."""
    yield
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.exec_driver_sql(f'DELETE FROM "{table.name}"')


@pytest.fixture
def db() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="session")
def app():  # noqa: ANN201
    return create_app()


@pytest.fixture
def client(app) -> Iterator[TestClient]:  # noqa: ANN001
    with TestClient(app) as test_client:
        yield test_client


# --------------------------------------------------------------- factories
@pytest.fixture
def user(db: Session) -> User:
    account = User(
        email=f"user-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("Str0ngPass!23"),
        full_name="Test Candidate",
    )
    db.add(account)
    db.commit()
    return account


@pytest.fixture
def auth_headers(client: TestClient) -> dict[str, str]:
    """Register a user through the API and return bearer headers."""
    email = f"user-{uuid.uuid4().hex[:8]}@example.com"
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Str0ngPass!23", "full_name": "Test Candidate"},
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['tokens']['access_token']}"}


def make_skill(profile_id: uuid.UUID, name: str, *, verified: bool = True) -> Skill:
    return Skill(
        profile_id=profile_id,
        name=name,
        normalized_name=normalize_text(name),
        is_verified=verified,
    )


@pytest.fixture
def profile(db: Session, user: User) -> CandidateProfile:
    """A realistic fresher profile: Python + RAG, no AWS.

    The absence of AWS is load-bearing — several safety tests assert the system
    never claims it.
    """
    candidate = CandidateProfile(
        user_id=user.id,
        full_name="Test Candidate",
        email=user.email,
        phone="+91 9876543210",
        location="Pune",
        country="India",
        github_url="https://github.com/testcandidate",
        linkedin_url="https://linkedin.com/in/testcandidate",
        summary="Computer Engineering student building RAG systems with Python.",
        years_of_experience=0.5,
    )
    db.add(candidate)
    db.flush()

    db.add(
        Education(
            profile_id=candidate.id,
            degree="B.E.",
            branch="Computer Engineering",
            college="Test Institute of Technology",
            university="Test University",
            graduation_year=2027,
            cgpa=8.5,
        )
    )
    for name in ("Python", "RAG", "FastAPI", "PostgreSQL"):
        db.add(make_skill(candidate.id, name))

    db.add(
        Experience(
            profile_id=candidate.id,
            company="Acme Labs",
            title="AI Engineering Intern",
            employment_type="INTERNSHIP",
            start_date=date(2025, 6, 1),
            end_date=date(2025, 12, 1),
            responsibilities=[
                "Built a retrieval augmented generation pipeline using Python and FastAPI",
                "Designed PostgreSQL schemas for document storage",
            ],
            achievements=["Improved answer quality for the internal support assistant"],
            technologies=["Python", "RAG", "FastAPI", "PostgreSQL"],
        )
    )
    db.add(
        Project(
            profile_id=candidate.id,
            name="Document QA Bot",
            description="A retrieval augmented question answering bot over PDFs",
            technologies=["Python", "RAG"],
            responsibilities=["Implemented chunking and retrieval with Python"],
            outcomes=["Answered questions over a personal document library"],
        )
    )
    db.add(
        Preference(
            profile_id=candidate.id,
            target_roles=["AI Engineer", "ML Engineer", "Backend Engineer"],
            locations=["Pune", "Bangalore", "Remote"],
            remote_preference="REMOTE",
            min_salary=800000,
            salary_currency="INR",
            max_experience_years=2.0,
            employment_types=["FULL_TIME", "INTERNSHIP"],
            graduation_year=2027,
        )
    )
    db.commit()
    db.refresh(candidate)
    return candidate


def build_job(db: Session, **overrides) -> Job:  # noqa: ANN003
    """Insert a normalized job. Development fixture data only."""
    payload = {
        "external_id": f"fixture-{uuid.uuid4().hex[:8]}",
        "source": "greenhouse",
        "source_url": "https://boards.greenhouse.io/example/jobs/1",
        "company": "Example Corp",
        "title": "AI Engineer",
        "location": "Pune, India",
        "description": "Requirements:\n- Python\n- RAG\n- AWS\n",
    }
    payload.update(overrides)

    normalized = enrich_job(NormalizedJob(**payload))
    job = Job(
        source=normalized.source,
        external_id=normalized.external_id,
        company=normalized.company,
        title=normalized.title,
        description=normalized.description,
        location=normalized.location,
        country=normalized.country,
        remote_type=normalized.remote_type.value,
        employment_type=normalized.employment_type.value,
        seniority=normalized.seniority.value,
        experience_min=normalized.experience_min,
        experience_max=normalized.experience_max,
        salary_min=normalized.salary_min,
        salary_max=normalized.salary_max,
        salary_currency=normalized.salary_currency,
        salary_period=normalized.salary_period,
        skills=normalized.skills,
        education_requirements=normalized.education_requirements,
        graduation_years=normalized.graduation_years,
        source_url=normalized.source_url,
        application_url=normalized.application_url,
        posting_date=datetime.now(UTC),
        scraped_at=datetime.now(UTC),
        raw_job_data={},
        normalized_job_data=normalized.model_dump(mode="json"),
        **build_job_fields(normalized),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


@pytest.fixture
def job_factory(db: Session):  # noqa: ANN201
    def factory(**overrides):  # noqa: ANN003, ANN202
        return build_job(db, **overrides)

    return factory


@pytest.fixture
def ai_job(db: Session) -> Job:
    """A JD requiring Python, RAG **and** AWS — the candidate lacks AWS."""
    return build_job(
        db,
        title="AI Engineer (Fresher)",
        company="Acme AI",
        location="Pune, India",
        description=(
            "About the role\n"
            "We are hiring an AI Engineer.\n\n"
            "Requirements:\n"
            "- Strong Python programming\n"
            "- Experience building RAG applications\n"
            "- AWS deployment experience\n"
            "- 0-1 years of experience\n"
            "- B.E./B.Tech, 2027 batch\n\n"
            "Responsibilities:\n"
            "- Build retrieval augmented generation pipelines\n"
            "Compensation: 12-18 LPA\n"
        ),
    )

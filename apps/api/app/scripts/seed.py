"""Development seed data.

⚠️  EVERYTHING THIS SCRIPT CREATES IS FAKE DEMO DATA.

Every seeded job's ``source`` starts with ``demo-`` and its ``raw_job_data``
carries an explicit warning, so demo rows can always be told apart from real
ingested postings and removed. It exists purely so the UI can be developed
without hitting live job APIs.

Run with:  python -m app.scripts.seed [--reset]

The script refuses to run when ``APP_ENV=production``.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import delete, select

from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.core.security import hash_password
from app.db.session import session_scope
from app.models.application import Application
from app.models.enums import ApplicationStatus
from app.models.job import Job, JobMatch, SavedJob
from app.models.profile import (
    CandidateProfile,
    Certification,
    Education,
    Experience,
    Preference,
    Project,
    Skill,
)
from app.models.user import User
from app.schemas.job import NormalizedJob
from app.services.applications import change_status, create_application
from app.services.dedup import deduplicate_job
from app.services.ingestion import embed_job, sync_source_registry
from app.services.jd_analysis import analyze_job
from app.services.matching import build_candidate_snapshot, upsert_match
from app.services.normalization import build_job_fields, enrich_job
from app.services.text import normalize_text

log = get_logger(__name__)

#: Every seeded job's `source` starts with this, so demo rows are always
#: distinguishable from real ingested postings and can be deleted safely.
DEMO_SOURCE_PREFIX = "demo-"
DEMO_MARKER = "demo-fixture"
DEMO_EMAIL = "demo@jobpilot.com"
DEMO_PASSWORD = "DemoPass!23"

DEMO_SKILLS: list[tuple[str, str, str]] = [
    ("Python", "PROGRAMMING_LANGUAGE", "ADVANCED"),
    ("SQL", "PROGRAMMING_LANGUAGE", "INTERMEDIATE"),
    ("JavaScript", "PROGRAMMING_LANGUAGE", "INTERMEDIATE"),
    ("FastAPI", "FRAMEWORK", "ADVANCED"),
    ("React", "FRAMEWORK", "INTERMEDIATE"),
    ("RAG", "AI_ML", "ADVANCED"),
    ("Large Language Models", "AI_ML", "ADVANCED"),
    ("LangGraph", "AI_ML", "INTERMEDIATE"),
    ("Machine Learning", "AI_ML", "INTERMEDIATE"),
    ("PyTorch", "AI_ML", "BEGINNER"),
    ("PostgreSQL", "DATABASE", "INTERMEDIATE"),
    ("Redis", "DATABASE", "BEGINNER"),
    ("Docker", "DEVOPS", "INTERMEDIATE"),
    ("Git", "TOOL", "ADVANCED"),
    ("Data Structures", "TOOL", "ADVANCED"),
]

DEMO_JOBS: list[dict] = [
    {
        "external_id": "demo-1",
        "company": "Nimbus AI",
        "title": "AI Engineer (2027 Batch)",
        "location": "Pune, India",
        "source_url": "https://example.invalid/demo/1",
        "description": (
            "About Nimbus AI\nWe build retrieval systems for enterprises.\n\n"
            "Requirements:\n"
            "- Strong Python programming\n"
            "- Hands-on experience with RAG and LLM applications\n"
            "- FastAPI and PostgreSQL\n"
            "- 0-1 years of experience\n"
            "- B.E./B.Tech, 2027 batch\n\n"
            "Nice to have:\n- AWS\n- Docker\n\n"
            "Responsibilities:\n"
            "- Build retrieval augmented generation pipelines\n"
            "- Evaluate and improve answer quality\n\n"
            "Compensation: 12-18 LPA\n"
        ),
    },
    {
        # Deliberately the same posting as demo-1 on a second source, so the
        # deduplication path and the "Found on 2 sources" badge are exercised.
        "external_id": "demo-2",
        "company": "Nimbus AI Technologies Pvt Ltd",
        "title": "AI Engineer (2027 Batch)",
        "location": "Pune, India",
        "source": f"{DEMO_SOURCE_PREFIX}remotive",
        "source_url": "https://example.invalid/demo/2",
        "description": (
            "Requirements:\n"
            "- Strong Python programming\n"
            "- Hands-on experience with RAG and LLM applications\n"
            "- FastAPI and PostgreSQL\n"
            "- 0-1 years of experience\n"
            "- B.E./B.Tech, 2027 batch\n\n"
            "Responsibilities:\n"
            "- Build retrieval augmented generation pipelines\n"
            "- Evaluate and improve answer quality\n"
        ),
    },
    {
        "external_id": "demo-3",
        "company": "Stackline Systems",
        "title": "Backend Engineer (Fresher)",
        "location": "Bengaluru, India",
        "source_url": "https://example.invalid/demo/3",
        "description": (
            "Requirements:\n- Python or Java\n- REST APIs\n- PostgreSQL\n"
            "- Docker\n- 0-2 years of experience\n\n"
            "Responsibilities:\n- Build and maintain backend services\n\n"
            "Salary: 9-12 LPA\n"
        ),
    },
    {
        "external_id": "demo-4",
        "company": "Vertex Labs",
        "title": "Senior Machine Learning Engineer",
        "location": "Hyderabad, India",
        "source_url": "https://example.invalid/demo/4",
        "description": (
            "Requirements:\n- 7+ years of experience in machine learning\n"
            "- PyTorch, TensorFlow\n- Kubernetes and AWS\n- Master's degree preferred\n\n"
            "Responsibilities:\n- Lead the ML platform team\n"
        ),
    },
    {
        "external_id": "demo-5",
        "company": "Orbit Analytics",
        "title": "Data Scientist Intern",
        "location": "Remote",
        "source_url": "https://example.invalid/demo/5",
        "description": (
            "Requirements:\n- Python, Pandas, NumPy\n- Statistics\n- SQL\n"
            "- Currently pursuing a Bachelor's degree, 2027 batch\n\n"
            "Responsibilities:\n- Analyse product usage data\n\n"
            "Stipend: 40000 per month\n"
        ),
    },
    {
        "external_id": "demo-6",
        "company": "Helios Fintech",
        "title": "GenAI Engineer",
        "location": "Mumbai, India",
        "source_url": "https://example.invalid/demo/6",
        "description": (
            "Requirements:\n- Python\n- LLM application development\n"
            "- Prompt engineering\n- Vector databases\n- 1-3 years of experience\n\n"
            "Nice to have:\n- LangChain\n- AWS\n\n"
            "Responsibilities:\n- Ship customer-facing GenAI features\n\n"
            "CTC: 15-22 LPA\n"
        ),
    },
]


def _reset_demo_data(session) -> None:  # noqa: ANN001
    """Remove previously seeded demo rows. Never touches non-demo data."""
    demo_jobs = list(
        session.execute(select(Job).where(Job.source.like(f"{DEMO_SOURCE_PREFIX}%"))).scalars()
    )
    demo_job_ids = [job.id for job in demo_jobs]

    if demo_job_ids:
        session.execute(delete(JobMatch).where(JobMatch.job_id.in_(demo_job_ids)))
        session.execute(delete(SavedJob).where(SavedJob.job_id.in_(demo_job_ids)))
        session.execute(delete(Application).where(Application.job_id.in_(demo_job_ids)))
        session.execute(delete(Job).where(Job.id.in_(demo_job_ids)))

    demo_user = session.execute(select(User).where(User.email == DEMO_EMAIL)).scalar_one_or_none()
    if demo_user is not None:
        session.delete(demo_user)

    session.flush()
    log.info("demo_data_reset", jobs_removed=len(demo_job_ids))


def _seed_user(session) -> User:  # noqa: ANN001
    user = session.execute(select(User).where(User.email == DEMO_EMAIL)).scalar_one_or_none()
    if user is not None:
        return user

    user = User(
        email=DEMO_EMAIL,
        password_hash=hash_password(DEMO_PASSWORD),
        full_name="Demo Candidate (FAKE DATA)",
    )
    session.add(user)
    session.flush()
    return user


def _seed_profile(session, user: User) -> CandidateProfile:  # noqa: ANN001
    profile = session.execute(
        select(CandidateProfile).where(CandidateProfile.user_id == user.id)
    ).scalar_one_or_none()
    if profile is not None:
        return profile

    profile = CandidateProfile(
        user_id=user.id,
        full_name="Demo Candidate",
        email=DEMO_EMAIL,
        phone="+91 90000 00000",
        location="Pune",
        country="India",
        github_url="https://github.com/demo-candidate",
        linkedin_url="https://linkedin.com/in/demo-candidate",
        headline="Final-year Computer Engineering student — AI/ML",
        summary=(
            "Final-year Computer Engineering student building retrieval augmented "
            "generation systems with Python, FastAPI and PostgreSQL."
        ),
        years_of_experience=0.5,
    )
    session.add(profile)
    session.flush()

    session.add(
        Education(
            profile_id=profile.id,
            degree="B.E.",
            branch="Computer Engineering",
            college="Demo Institute of Engineering",
            university="Demo University",
            start_year=2023,
            graduation_year=2027,
            cgpa=8.6,
            location="Pune",
            coursework=["Data Structures", "Operating Systems", "Machine Learning"],
        )
    )

    for name, category, proficiency in DEMO_SKILLS:
        session.add(
            Skill(
                profile_id=profile.id,
                name=name,
                normalized_name=normalize_text(name),
                category=category,
                proficiency=proficiency,
            )
        )

    session.add(
        Experience(
            profile_id=profile.id,
            company="Northwind Software",
            title="AI Engineering Intern",
            location="Pune",
            employment_type="INTERNSHIP",
            start_date=date(2025, 6, 1),
            end_date=date(2025, 12, 1),
            responsibilities=[
                "Built a retrieval augmented generation pipeline over internal "
                "documentation using Python and FastAPI",
                "Designed PostgreSQL schemas and wrote migrations for the service",
                "Containerised the application with Docker for deployment",
            ],
            achievements=[
                "Improved answer relevance for the internal support assistant",
            ],
            technologies=["Python", "FastAPI", "RAG", "PostgreSQL", "Docker"],
            sort_order=0,
        )
    )

    session.add(
        Project(
            profile_id=profile.id,
            name="Agentic Job Search Assistant",
            description=(
                "A LangGraph agent that discovers job postings, scores them against "
                "a candidate profile and tailors a resume"
            ),
            architecture="LangGraph pipeline with a FastAPI backend and PostgreSQL storage",
            technologies=["Python", "LangGraph", "FastAPI", "PostgreSQL", "RAG"],
            responsibilities=[
                "Implemented the LangGraph discovery and ranking pipeline",
                "Built the deterministic candidate-job matching engine in Python",
            ],
            outcomes=["Automated a weekly job search workflow"],
            github_url="https://github.com/demo-candidate/jobpilot",
            sort_order=0,
        )
    )
    session.add(
        Project(
            profile_id=profile.id,
            name="Document QA Bot",
            description="A question answering bot over personal PDFs using RAG",
            technologies=["Python", "RAG", "Vector Databases"],
            responsibilities=["Implemented chunking and retrieval with Python"],
            outcomes=["Answered questions across a personal document library"],
            sort_order=1,
        )
    )

    session.add(
        Certification(
            profile_id=profile.id,
            name="Machine Learning Specialization",
            issuer="Demo Online Academy",
            issue_date=date(2025, 3, 1),
        )
    )

    session.add(
        Preference(
            profile_id=profile.id,
            target_roles=[
                "AI Engineer",
                "ML Engineer",
                "GenAI Engineer",
                "Backend Engineer",
                "Software Engineer",
            ],
            locations=["Pune", "Bangalore", "Hyderabad", "Remote"],
            remote_preference="REMOTE",
            min_salary=800_000,
            salary_currency="INR",
            max_experience_years=2.0,
            employment_types=["FULL_TIME", "INTERNSHIP"],
            graduation_year=2027,
        )
    )

    session.flush()
    return profile


def _seed_jobs(session) -> list[Job]:  # noqa: ANN001
    jobs: list[Job] = []
    for index, payload in enumerate(DEMO_JOBS):
        data = dict(payload)
        # Every seeded job is unmistakably demo data.
        source = data.pop("source", f"{DEMO_SOURCE_PREFIX}greenhouse")
        normalized = enrich_job(
            NormalizedJob(
                source=source,
                raw_job_data={
                    "demo": True,
                    "warning": "FAKE DEMO DATA - not a real job posting",
                },
                **data,
            )
        )
        existing = session.execute(
            select(Job).where(Job.source == source, Job.external_id == normalized.external_id)
        ).scalar_one_or_none()
        if existing is not None:
            jobs.append(existing)
            continue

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
            application_url=normalized.source_url,
            posting_date=datetime.now(UTC) - timedelta(days=index * 2),
            scraped_at=datetime.now(UTC),
            raw_job_data=normalized.raw_job_data,
            normalized_job_data=normalized.model_dump(mode="json"),
            **build_job_fields(normalized),
        )
        session.add(job)
        session.flush()
        jobs.append(job)

    return jobs


def seed(reset: bool = False) -> None:
    """Create the demo user, profile, jobs, matches and a sample pipeline."""
    if settings.is_production:
        sys.exit("Refusing to seed demo data with APP_ENV=production.")

    configure_logging()

    with session_scope() as session:
        if reset:
            _reset_demo_data(session)

        sync_source_registry(session)
        user = _seed_user(session)
        profile = _seed_profile(session, user)
        jobs = _seed_jobs(session)
        session.flush()

        # Demo jobs 1 and 2 are the same role on two sources — this exercises
        # the "found on 2 sources" deduplication path.
        for job in jobs:
            deduplicate_job(session, job)
        session.flush()

        snapshot = build_candidate_snapshot(profile)
        scored = 0
        for job in jobs:
            if not job.is_active:
                continue
            embed_job(job)
            analysis = analyze_job(session, job, user_id=user.id, use_llm=False)
            upsert_match(session, snapshot, job, analysis, use_llm=False)
            scored += 1

        # A small application pipeline so the Kanban board and analytics render.
        active_jobs = [job for job in jobs if job.is_active]
        pipeline = [
            (ApplicationStatus.SAVED, 0),
            (ApplicationStatus.APPLIED, 12),
            (ApplicationStatus.OA, 20),
            (ApplicationStatus.INTERVIEW, 25),
        ]
        for (target_status, days_ago), job in zip(pipeline, active_jobs, strict=False):
            application = create_application(session, user.id, job)
            if target_status != ApplicationStatus.SAVED:
                change_status(session, application, ApplicationStatus.APPLIED)
                application.applied_at = datetime.now(UTC) - timedelta(days=days_ago)
                if target_status != ApplicationStatus.APPLIED:
                    change_status(session, application, target_status)

        session.add(SavedJob(user_id=user.id, job_id=active_jobs[0].id))

        log.info(
            "seed_complete",
            user=DEMO_EMAIL,
            jobs=len(jobs),
            active_jobs=len(active_jobs),
            matches=scored,
        )

    print("\n" + "=" * 66)
    print("  DEMO DATA SEEDED — ALL OF IT IS FAKE")
    print("=" * 66)
    print(f"  Login:    {DEMO_EMAIL}")
    print(f"  Password: {DEMO_PASSWORD}")
    print(f"  Jobs are tagged source='{DEMO_SOURCE_PREFIX}*'.")
    print("  Remove them with:  python -m app.scripts.seed --reset")
    print("=" * 66 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed development-only demo data.")
    parser.add_argument(
        "--reset", action="store_true", help="Delete existing demo data before seeding."
    )
    parser.add_argument("--clear-only", action="store_true", help="Delete demo data and exit.")
    args = parser.parse_args()

    if args.clear_only:
        if settings.is_production:
            sys.exit("Refusing to modify data with APP_ENV=production.")
        configure_logging()
        with session_scope() as session:
            _reset_demo_data(session)
        print("Demo data removed.")
        return

    seed(reset=args.reset)


if __name__ == "__main__":
    main()

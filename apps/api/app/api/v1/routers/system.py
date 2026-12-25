"""System status and configuration introspection.

Deliberately reports *whether* things are configured, never the secrets
themselves.
"""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.core.cache import cache
from app.core.config import settings
from app.db.session import check_database
from app.llm.client import get_llm_client
from app.models.job import JobSource
from app.schemas.analytics import SystemStatus
from app.services.ingestion import sync_source_registry
from app.workers.queue import registered_tasks

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/health")
def health() -> dict:
    """Liveness/readiness probe. Unauthenticated by design."""
    database_ok = check_database()
    return {
        "status": "ok" if database_ok else "degraded",
        "database": database_ok,
        "cache": cache.backend,
        "environment": settings.app_env,
    }


@router.get("/status", response_model=SystemStatus)
def status(session: DbSession, user: CurrentUser) -> SystemStatus:
    """Detailed status for the settings page."""
    sync_source_registry(session)
    session.commit()

    sources = session.execute(select(JobSource).order_by(JobSource.name)).scalars()
    client = get_llm_client()

    return SystemStatus(
        database_ok=check_database(),
        redis_ok=cache.ping(),
        queue_mode="celery" if settings.queue_enabled else "inline",
        llm_provider=settings.effective_llm_provider,
        llm_configured=client.provider.available,
        embedding_provider=settings.effective_embedding_provider,
        sources=[
            {
                "slug": s.slug,
                "name": s.name,
                "enabled": s.is_enabled,
                "configured": s.is_configured,
                "requires_api_key": s.requires_api_key,
                "healthy": s.last_health_ok,
                "jobs_ingested": s.total_jobs_ingested,
                "last_error": s.last_error,
            }
            for s in sources
        ],
    )


@router.get("/config")
def public_config(user: CurrentUser) -> dict:
    """Non-secret configuration the UI needs to render accurate copy."""
    client = get_llm_client()
    return {
        "app_env": settings.app_env,
        "llm": {
            "provider": settings.effective_llm_provider,
            "configured": client.provider.available,
            "fast_model": settings.llm_fast_model if client.provider.available else "",
            "strong_model": settings.llm_strong_model if client.provider.available else "",
            "monthly_budget_usd": settings.ai_monthly_budget_usd,
            "budget_exhausted": client.budget_exhausted(),
            "notice": (
                "No AI provider is configured. Every feature still works using "
                "deterministic analysis."
                if not client.provider.available
                else ""
            ),
        },
        "embeddings": {
            "provider": settings.effective_embedding_provider,
            "dimensions": settings.embedding_dimensions,
            "notice": (
                "Using offline lexical hashing embeddings. Set EMBEDDING_PROVIDER "
                "to openai or gemini for semantic embeddings."
                if settings.effective_embedding_provider == "hashing"
                else ""
            ),
        },
        "queue": {
            "mode": "celery" if settings.queue_enabled else "inline",
            "tasks": registered_tasks(),
        },
        "limits": {
            "max_upload_mb": settings.max_upload_mb,
            "rate_limit_per_minute": settings.rate_limit_per_minute,
            "min_sample_size": settings.min_sample_size,
        },
        "sources_enabled": settings.job_sources_enabled,
    }

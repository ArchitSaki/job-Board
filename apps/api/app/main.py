"""JobPilot API application factory."""

from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.core.middleware import register_middleware
from app.db.session import check_database, ensure_pgvector_extension
from app.workers import tasks as _tasks  # noqa: F401 - registers background tasks

log = get_logger(__name__)

VERSION = "1.0.0"

DESCRIPTION = """
AI-powered job search, matching, resume tailoring and application tracking.

**Human-in-the-loop by design.** JobPilot never submits applications, never
edits your candidate profile on its own, and never exports a resume you have not
explicitly approved.

**Works without an AI provider.** Every feature has a deterministic
implementation; configuring an LLM improves quality but is never required.
"""


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    configure_logging()

    problems = settings.validate_production()
    if problems:
        for problem in problems:
            log.error("invalid_production_config", problem=problem)
        sys.exit(
            "Refusing to start in production with an invalid configuration:\n  - "
            + "\n  - ".join(problems)
        )

    if not check_database():
        log.error(
            "database_unreachable_at_startup",
            hint="Check DATABASE_URL, or run `docker compose up postgres`.",
        )
    else:
        ensure_pgvector_extension()

    log.info(
        "api_started",
        version=VERSION,
        environment=settings.app_env,
        database="postgresql" if not settings.is_sqlite else "sqlite",
        queue="celery" if settings.queue_enabled else "inline",
        llm_provider=settings.effective_llm_provider,
        embedding_provider=settings.effective_embedding_provider,
    )

    yield

    log.info("api_stopped")


def create_app() -> FastAPI:
    app = FastAPI(
        title="JobPilot API",
        description=DESCRIPTION,
        version=VERSION,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "Content-Disposition"],
    )
    register_middleware(app)
    register_exception_handlers(app)
    app.include_router(api_router)

    @app.get("/health", tags=["system"])
    def health() -> dict:
        """Container/liveness probe."""
        return {"status": "ok", "version": VERSION}

    @app.get("/", tags=["system"])
    def root() -> dict:
        return {
            "name": "JobPilot API",
            "version": VERSION,
            "docs": "/docs",
        }

    return app


app = create_app()

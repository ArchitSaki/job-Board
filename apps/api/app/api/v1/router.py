"""v1 API router aggregation."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.routers import analytics, applications, auth, jobs, profile, resumes, system

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth.router)
api_router.include_router(profile.router)
api_router.include_router(jobs.router)
api_router.include_router(resumes.router)
api_router.include_router(applications.router)
api_router.include_router(analytics.router)
api_router.include_router(system.router)

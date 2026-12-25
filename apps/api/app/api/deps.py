"""Shared FastAPI dependencies: authentication, profile loading, pagination."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import user_id_var
from app.core.security import TokenError, decode_token
from app.db.session import get_db
from app.models.profile import CandidateProfile, Preference
from app.models.user import User
from app.schemas.common import PaginationParams

_bearer = HTTPBearer(auto_error=False, description="JWT access token")

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    request: Request,
    session: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)] = None,
) -> User:
    """Resolve the authenticated user from the bearer token."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_token(credentials.credentials, "access")
    except TokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    try:
        user_id = uuid.UUID(payload["sub"])
    except (ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Malformed token subject."
        ) from exc

    user = session.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Account not found or disabled."
        )

    user_id_var.set(str(user.id))
    request.state.user_id = str(user.id)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_or_create_profile(session: Session, user: User) -> CandidateProfile:
    """Every user has exactly one profile; create it lazily on first access."""
    profile = session.execute(
        select(CandidateProfile).where(CandidateProfile.user_id == user.id)
    ).scalar_one_or_none()

    if profile is None:
        profile = CandidateProfile(user_id=user.id, full_name=user.full_name, email=user.email)
        session.add(profile)
        session.flush()

    if profile.preference is None:
        session.add(Preference(profile_id=profile.id))
        session.flush()
        session.refresh(profile)

    return profile


def get_profile(session: DbSession, user: CurrentUser) -> CandidateProfile:
    profile = get_or_create_profile(session, user)
    session.commit()
    return profile


CurrentProfile = Annotated[CandidateProfile, Depends(get_profile)]


def pagination(page: int = 1, page_size: int = 20) -> PaginationParams:
    return PaginationParams(page=page, page_size=page_size)


Pagination = Annotated[PaginationParams, Depends(pagination)]


def require_superuser(user: CurrentUser) -> User:
    if not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access required."
        )
    return user


SuperUser = Annotated[User, Depends(require_superuser)]

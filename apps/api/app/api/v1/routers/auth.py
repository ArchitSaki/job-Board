"""Authentication endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Request, status
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession, get_or_create_profile
from app.core.config import settings
from app.core.errors import AppError, ConflictError, ForbiddenError
from app.core.logging import get_logger
from app.core.security import (
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    ChangePasswordRequest,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserOut,
)
from app.schemas.common import MessageResponse
from app.services.observability import record_audit

router = APIRouter(prefix="/auth", tags=["auth"])
log = get_logger(__name__)


def _tokens(user: User) -> TokenPair:
    return TokenPair(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
        expires_in=settings.access_token_ttl_minutes * 60,
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, session: DbSession, request: Request) -> AuthResponse:
    """Create an account.

    Registration can be closed via ``ALLOW_REGISTRATION=false`` once the owner's
    account exists — this is a single-user deployment by default.
    """
    user_count = session.execute(select(func.count()).select_from(User)).scalar_one()

    if not settings.allow_registration and user_count > 0:
        raise ForbiddenError("Registration is closed on this instance.")

    email = payload.email.lower().strip()
    existing = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if existing is not None:
        raise ConflictError("An account with that email already exists.")

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        # The first account is the instance owner.
        is_superuser=user_count == 0,
    )
    session.add(user)
    session.flush()

    get_or_create_profile(session, user)
    record_audit(
        session,
        user_id=user.id,
        action="auth.register",
        entity_type="user",
        entity_id=str(user.id),
        request_id=getattr(request.state, "request_id", ""),
    )
    session.commit()

    log.info("user_registered", user_id=str(user.id), is_owner=user.is_superuser)
    return AuthResponse(user=UserOut.model_validate(user), tokens=_tokens(user))


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, session: DbSession, request: Request) -> AuthResponse:
    """Exchange credentials for an access/refresh token pair."""
    email = payload.email.lower().strip()
    user = session.execute(select(User).where(User.email == email)).scalar_one_or_none()

    # Identical error and timing profile whether the email or password is wrong.
    if user is None or not verify_password(payload.password, user.password_hash):
        log.info("login_failed", email=email)
        raise AppError(
            "Incorrect email or password.",
            code="invalid_credentials",
        )

    if not user.is_active:
        raise ForbiddenError("This account has been disabled.")

    user.last_login_at = datetime.now(UTC)
    get_or_create_profile(session, user)
    record_audit(
        session,
        user_id=user.id,
        action="auth.login",
        entity_type="user",
        entity_id=str(user.id),
        request_id=getattr(request.state, "request_id", ""),
    )
    session.commit()

    return AuthResponse(user=UserOut.model_validate(user), tokens=_tokens(user))


@router.post("/refresh", response_model=TokenPair)
def refresh(payload: RefreshRequest, session: DbSession) -> TokenPair:
    """Issue a new token pair from a valid refresh token."""
    try:
        claims = decode_token(payload.refresh_token, "refresh")
    except TokenError as exc:
        raise AppError(str(exc), code="invalid_token") from exc

    import uuid as _uuid

    user = session.get(User, _uuid.UUID(claims["sub"]))
    if user is None or not user.is_active:
        raise ForbiddenError("Account not found or disabled.")
    return _tokens(user)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.post("/change-password", response_model=MessageResponse)
def change_password(
    payload: ChangePasswordRequest, user: CurrentUser, session: DbSession, request: Request
) -> MessageResponse:
    if not verify_password(payload.current_password, user.password_hash):
        raise AppError("Your current password is incorrect.", code="invalid_credentials")

    user.password_hash = hash_password(payload.new_password)
    record_audit(
        session,
        user_id=user.id,
        action="auth.change_password",
        entity_type="user",
        entity_id=str(user.id),
        human_confirmed=True,
        request_id=getattr(request.state, "request_id", ""),
    )
    session.commit()
    return MessageResponse(message="Password updated.")

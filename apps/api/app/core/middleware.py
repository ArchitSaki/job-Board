"""HTTP middleware: request IDs, access logging, security headers, rate limiting."""

from __future__ import annotations

import time
import uuid

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.core.cache import cache
from app.core.config import settings
from app.core.logging import get_logger, request_id_var, user_id_var

log = get_logger(__name__)

#: Endpoints that get a stricter limit because they are brute-force targets.
_SENSITIVE_PATHS = ("/api/v1/auth/login", "/api/v1/auth/register")
_SENSITIVE_LIMIT_PER_MINUTE = 10

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
}


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assign a request ID, log the access line, and add security headers."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request_id_var.set(request_id)
        user_id_var.set(None)
        request.state.request_id = request_id

        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = int((time.perf_counter() - started) * 1000)
            log.exception(
                "request_failed",
                method=request.method,
                path=request.url.path,
                duration_ms=duration_ms,
            )
            raise

        duration_ms = int((time.perf_counter() - started) * 1000)
        response.headers["X-Request-ID"] = request_id
        for header, value in _SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        if settings.is_production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )

        # Health checks would otherwise dominate the log.
        if request.url.path not in ("/health", "/api/v1/system/health"):
            log.info(
                "request",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                duration_ms=duration_ms,
            )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Fixed-window rate limiting per client IP (and per path for auth routes).

    Backed by Redis when available so limits hold across workers; otherwise
    in-process, which is still correct for a single-process deployment.
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method == "OPTIONS" or settings.rate_limit_per_minute <= 0:
            return await call_next(request)

        path = request.url.path
        if path in ("/health", "/docs", "/openapi.json", "/redoc"):
            return await call_next(request)

        client_ip = self._client_ip(request)
        window = int(time.time() // 60)
        is_sensitive = path in _SENSITIVE_PATHS
        limit = _SENSITIVE_LIMIT_PER_MINUTE if is_sensitive else settings.rate_limit_per_minute
        key = f"rl:{client_ip}:{path if is_sensitive else 'global'}:{window}"

        count = cache.incr(key, ttl=90)
        if count > limit:
            log.warning("rate_limited", ip=client_ip, path=path, count=count, limit=limit)
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "error": {
                        "code": "rate_limited",
                        "message": "Too many requests. Please slow down and try again shortly.",
                    },
                    "request_id": request_id_var.get(),
                },
                headers={"Retry-After": "60"},
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(max(0, limit - count))
        return response

    @staticmethod
    def _client_ip(request: Request) -> str:
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
        return request.client.host if request.client else "unknown"


def register_middleware(app: FastAPI) -> None:
    # Added in reverse execution order: rate limiting runs after context setup.
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(RequestContextMiddleware)

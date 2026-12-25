"""``JobSource`` connector contract plus a shared, polite HTTP client.

Compliance rules baked in here (see ``docs/job-sources.md``):

* Only official/public JSON endpoints are called — no HTML scraping of
  login-walled or bot-protected pages.
* A descriptive, contactable ``User-Agent`` identifies this client.
* Client-side rate limiting keeps request rates well under published limits.
* ``429``/``503`` responses are respected via ``Retry-After``; they are never
  circumvented.
* A circuit breaker stops hammering a source that is failing.
"""

from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.schemas.job import NormalizedJob

log = get_logger(__name__)

DEFAULT_TIMEOUT = 25.0
MAX_RETRIES = 3
CIRCUIT_FAILURE_THRESHOLD = 4
CIRCUIT_RESET_SECONDS = 300


class SourceError(Exception):
    """A connector failed. Ingestion catches this per-source and continues."""


class RateLimiter:
    """Simple thread-safe token spacing; guarantees a minimum request interval."""

    def __init__(self, requests_per_second: float) -> None:
        self._min_interval = 1.0 / requests_per_second if requests_per_second > 0 else 0.0
        self._last = 0.0
        self._lock = threading.Lock()

    def acquire(self) -> None:
        if self._min_interval <= 0:
            return
        with self._lock:
            wait = self._min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()


class CircuitBreaker:
    """Opens after repeated failures; half-opens after a cooldown."""

    def __init__(
        self,
        threshold: int = CIRCUIT_FAILURE_THRESHOLD,
        reset_seconds: int = CIRCUIT_RESET_SECONDS,
    ) -> None:
        self._threshold = threshold
        self._reset_seconds = reset_seconds
        self._failures = 0
        self._opened_at = 0.0
        self._lock = threading.Lock()

    @property
    def is_open(self) -> bool:
        with self._lock:
            if self._failures < self._threshold:
                return False
            if time.monotonic() - self._opened_at >= self._reset_seconds:
                self._failures = 0  # half-open: allow one trial request
                return False
            return True

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self._threshold:
                self._opened_at = time.monotonic()


class JobSource(ABC):
    """Base class every connector implements."""

    slug: str = "base"
    name: str = "Base source"
    description: str = ""
    homepage: str = ""
    requires_api_key: bool = False
    #: Endpoint used by ``health_check``.
    health_url: str = ""

    def __init__(self) -> None:
        self._limiter = RateLimiter(settings.job_source_rate_limit_rps)
        self._breaker = CircuitBreaker()
        self._client: httpx.Client | None = None

    # ------------------------------------------------------------ contract
    @property
    def is_configured(self) -> bool:
        """False when the source needs credentials/config the user has not set."""
        return True

    @abstractmethod
    def search_jobs(
        self, query: str = "", location: str = "", limit: int = 100
    ) -> list[NormalizedJob]:
        """Return normalised postings for one query."""

    @abstractmethod
    def normalize_job(self, raw: dict[str, Any]) -> NormalizedJob | None:
        """Map one raw API record onto :class:`NormalizedJob`."""

    def fetch_job(self, external_id: str) -> NormalizedJob | None:
        """Fetch a single posting. Sources without a detail endpoint return None."""
        return None

    def health_check(self) -> tuple[bool, str]:
        """``(ok, message)``. Never raises."""
        if not self.is_configured:
            return False, "Source is not configured."
        if not self.health_url:
            return True, "No health endpoint; assumed available."
        try:
            response = self._request("GET", self.health_url)
            return True, f"HTTP {response.status_code}"
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)[:300]

    # ---------------------------------------------------------------- http
    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                timeout=DEFAULT_TIMEOUT,
                follow_redirects=True,
                headers={
                    "User-Agent": settings.job_source_user_agent,
                    "Accept": "application/json",
                },
            )
        return self._client

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Rate-limited request with backoff and circuit breaking."""
        if self._breaker.is_open:
            raise SourceError(f"{self.slug}: circuit breaker open after repeated failures.")

        last_error: Exception | None = None
        for attempt in range(MAX_RETRIES):
            self._limiter.acquire()
            try:
                response = self.client.request(method, url, **kwargs)

                if response.status_code == 429 or response.status_code >= 500:
                    # Respect the server's backoff instruction rather than retrying hard.
                    retry_after = response.headers.get("Retry-After")
                    delay = (
                        float(retry_after) if retry_after and retry_after.isdigit() else 2**attempt
                    )
                    delay = min(delay, 30.0)
                    log.info(
                        "source_backoff",
                        source=self.slug,
                        status=response.status_code,
                        delay_s=delay,
                        attempt=attempt + 1,
                    )
                    if attempt < MAX_RETRIES - 1:
                        time.sleep(delay)
                        continue
                    raise SourceError(f"{self.slug}: HTTP {response.status_code} after retries.")

                response.raise_for_status()
                self._breaker.record_success()
                return response

            except httpx.HTTPStatusError as exc:
                last_error = exc
                # 4xx client errors (other than 429) will not succeed on retry
                break
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                if attempt < MAX_RETRIES - 1:
                    time.sleep(2**attempt)
                    continue

        # Only record failure on 5xx server errors or connection failures;
        # 4xx client errors (like 404 Not Found on invalid board slug) must not trip the circuit breaker.
        is_client_error = (
            isinstance(last_error, httpx.HTTPStatusError)
            and 400 <= last_error.response.status_code < 500
            and last_error.response.status_code != 429
        )
        if not is_client_error:
            self._breaker.record_failure()
        raise SourceError(f"{self.slug}: request failed — {last_error}")

    def get_json(self, url: str, **kwargs: Any) -> Any:
        response = self._request("GET", url, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise SourceError(f"{self.slug}: response was not valid JSON.") from exc

    # --------------------------------------------------------- convenience
    def _normalize_many(self, records: list[dict[str, Any]], limit: int) -> list[NormalizedJob]:
        """Map raw records, skipping (and logging) any that fail to normalise."""
        jobs: list[NormalizedJob] = []
        for raw in records:
            if len(jobs) >= limit:
                break
            try:
                job = self.normalize_job(raw)
            except Exception as exc:  # noqa: BLE001 - one bad record must not fail the batch
                log.warning("job_normalize_failed", source=self.slug, error=str(exc))
                continue
            if job is not None:
                jobs.append(job)
        return jobs

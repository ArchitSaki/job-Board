"""Cache abstraction: Redis when configured, in-process LRU otherwise.

Used for JD analysis, LLM responses, embeddings and expensive aggregates so the
same work is never paid for twice.
"""

from __future__ import annotations

import contextlib
import json
import threading
import time
from collections import OrderedDict
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)

_MAX_LOCAL_ENTRIES = 2048


class _LocalCache:
    """Thread-safe LRU with TTL. The fallback when Redis is absent."""

    def __init__(self, max_entries: int = _MAX_LOCAL_ENTRIES) -> None:
        self._data: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._max = max_entries
        self._lock = threading.Lock()

    def get(self, key: str) -> str | None:
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if expires_at and expires_at < time.time():
                self._data.pop(key, None)
                return None
            self._data.move_to_end(key)
            return value

    def set(self, key: str, value: str, ttl: int) -> None:
        with self._lock:
            self._data[key] = (time.time() + ttl if ttl else 0.0, value)
            self._data.move_to_end(key)
            while len(self._data) > self._max:
                self._data.popitem(last=False)

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


class Cache:
    """Unified cache facade. Redis failures silently degrade to the local cache."""

    def __init__(self) -> None:
        self._local = _LocalCache()
        self._redis: Any = None
        self._redis_checked = False

    @property
    def redis(self) -> Any:
        if self._redis_checked:
            return self._redis
        self._redis_checked = True
        if not settings.redis_url:
            return None
        try:
            import redis  # noqa: PLC0415

            client = redis.Redis.from_url(
                settings.redis_url, decode_responses=True, socket_connect_timeout=2
            )
            client.ping()
            self._redis = client
        except Exception as exc:  # noqa: BLE001
            log.warning("redis_unavailable_using_local_cache", error=str(exc))
            self._redis = None
        return self._redis

    @property
    def backend(self) -> str:
        return "redis" if self.redis is not None else "memory"

    def get(self, key: str) -> str | None:
        client = self.redis
        if client is not None:
            try:
                return client.get(key)
            except Exception:  # noqa: BLE001
                pass
        return self._local.get(key)

    def set(self, key: str, value: str, ttl: int = 3600) -> None:
        client = self.redis
        if client is not None:
            try:
                client.setex(key, ttl, value)
                return
            except Exception:  # noqa: BLE001
                pass
        self._local.set(key, value, ttl)

    def get_json(self, key: str) -> Any | None:
        raw = self.get(key)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    def set_json(self, key: str, value: Any, ttl: int = 3600) -> None:
        try:
            self.set(key, json.dumps(value, default=str), ttl)
        except (TypeError, ValueError) as exc:  # pragma: no cover - defensive
            log.warning("cache_serialize_failed", key=key, error=str(exc))

    def delete(self, key: str) -> None:
        client = self.redis
        if client is not None:
            with contextlib.suppress(Exception):
                client.delete(key)
        self._local.delete(key)

    def incr(self, key: str, ttl: int) -> int:
        """Atomic counter used by the rate limiter."""
        client = self.redis
        if client is not None:
            try:
                pipe = client.pipeline()
                pipe.incr(key)
                pipe.expire(key, ttl)
                return int(pipe.execute()[0])
            except Exception:  # noqa: BLE001
                pass
        current = int(self._local.get(key) or 0) + 1
        self._local.set(key, str(current), ttl)
        return current

    def ping(self) -> bool:
        client = self.redis
        if client is None:
            return False
        try:
            client.ping()
            return True
        except Exception:  # noqa: BLE001
            return False


cache = Cache()

"""Background execution abstraction.

If ``REDIS_URL`` is configured the task is dispatched to Celery. Otherwise it
runs on a daemon thread in the API process. The HTTP contract is identical
either way (``202`` plus a task id to poll), so the frontend never has to know
which mode is active — which is what makes ``docker compose up`` and a bare
``uvicorn`` equally usable.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)

#: Registered task callables, keyed by name.
_REGISTRY: dict[str, Callable[..., Any]] = {}


def register_task(name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Register a function so it can be dispatched by name."""

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        _REGISTRY[name] = func
        return func

    return decorator


def get_task(name: str) -> Callable[..., Any] | None:
    return _REGISTRY.get(name)


def registered_tasks() -> list[str]:
    return sorted(_REGISTRY)


def _run_inline(name: str, task_id: str, kwargs: dict[str, Any]) -> None:
    func = _REGISTRY.get(name)
    if func is None:
        log.error("task_not_registered", task=name)
        return
    try:
        log.info("task_started_inline", task=name, task_id=task_id)
        func(**kwargs)
        log.info("task_finished_inline", task=name, task_id=task_id)
    except Exception:  # noqa: BLE001 - a background failure must not kill the API
        log.exception("task_failed_inline", task=name, task_id=task_id)


def enqueue(name: str, **kwargs: Any) -> tuple[str, bool]:
    """Dispatch a task. Returns ``(task_id, executed_inline)``."""
    task_id = uuid.uuid4().hex

    if settings.queue_enabled:
        try:
            from app.workers.celery_app import run_registered_task  # noqa: PLC0415

            async_result = run_registered_task.delay(name, kwargs)
            log.info("task_enqueued", task=name, task_id=async_result.id)
            return str(async_result.id), False
        except Exception as exc:  # noqa: BLE001 - fall back rather than 500
            log.warning("celery_dispatch_failed_running_inline", task=name, error=str(exc))

    thread = threading.Thread(
        target=_run_inline, args=(name, task_id, kwargs), name=f"task-{name}", daemon=True
    )
    thread.start()
    return task_id, True

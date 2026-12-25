"""Celery application and beat schedule.

Only used when ``REDIS_URL`` is configured; otherwise ``app.workers.queue``
runs tasks inline. Importing this module registers every task in
``app.workers.tasks``.
"""

from __future__ import annotations

from typing import Any

from celery import Celery
from celery.schedules import crontab

from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.workers import tasks as _tasks  # noqa: F401 - import registers the tasks
from app.workers.queue import get_task

configure_logging()
log = get_logger(__name__)

broker_url = settings.redis_url or "memory://"

celery_app = Celery("jobpilot", broker=broker_url, backend=settings.redis_url or None)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=60 * 30,
    task_soft_time_limit=60 * 25,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    # Failed tasks land here instead of vanishing.
    task_reject_on_worker_lost=True,
)


@celery_app.task(
    name="jobpilot.run_registered_task",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    max_retries=3,
)
def run_registered_task(self: Any, name: str, kwargs: dict[str, Any]) -> Any:  # noqa: ANN401
    """Generic dispatcher so tasks are defined once and reused inline or queued."""
    func = get_task(name)
    if func is None:
        log.error("celery_task_not_registered", task=name)
        raise ValueError(f"Task '{name}' is not registered.")
    log.info("celery_task_started", task=name, task_id=self.request.id)
    result = func(**(kwargs or {}))
    log.info("celery_task_finished", task=name, task_id=self.request.id)
    return result


celery_app.conf.beat_schedule = {
    "discover-jobs-twice-daily": {
        "task": "jobpilot.run_registered_task",
        "schedule": crontab(hour="6,18", minute=0),
        "args": ("run_saved_search_alerts", {}),
    },
    "dispatch-reminders-hourly": {
        "task": "jobpilot.run_registered_task",
        "schedule": crontab(minute=0),
        "args": ("dispatch_reminders", {}),
    },
    "source-health-every-6h": {
        "task": "jobpilot.run_registered_task",
        "schedule": crontab(hour="*/6", minute=15),
        "args": ("check_sources", {}),
    },
    "expire-stale-jobs-daily": {
        "task": "jobpilot.run_registered_task",
        "schedule": crontab(hour=3, minute=30),
        "args": ("expire_stale_jobs", {}),
    },
}

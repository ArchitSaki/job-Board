"""Connector registry.

Adding a source is: implement :class:`~app.sources.base.JobSource`, register it
here, and add its slug to ``JOB_SOURCES_ENABLED``.
"""

from __future__ import annotations

from app.core.config import settings
from app.sources.aggregators import (
    ArbeitnowSource,
    JobicySource,
    RemoteOKSource,
    RemotiveSource,
)
from app.sources.ats_boards import (
    AdzunaSource,
    AshbySource,
    GreenhouseSource,
    LeverSource,
    SmartRecruitersSource,
    WorkdaySource,
)
from app.sources.base import JobSource

_SOURCE_CLASSES: tuple[type[JobSource], ...] = (
    # ---- Open aggregators (no key) ----
    RemotiveSource,
    ArbeitnowSource,
    JobicySource,
    RemoteOKSource,
    # ---- ATS company boards ----
    GreenhouseSource,
    LeverSource,
    AshbySource,
    WorkdaySource,
    SmartRecruitersSource,
    # ---- Keyed aggregator (India-aware) ----
    AdzunaSource,
)

_instances: dict[str, JobSource] = {}


def all_source_classes() -> tuple[type[JobSource], ...]:
    return _SOURCE_CLASSES


def get_source(slug: str) -> JobSource | None:
    """Return a memoised connector instance for ``slug``."""
    if slug in _instances:
        return _instances[slug]
    for cls in _SOURCE_CLASSES:
        if cls.slug == slug:
            _instances[slug] = cls()
            return _instances[slug]
    return None


def available_sources() -> list[JobSource]:
    """Every registered connector, regardless of configuration."""
    return [source for slug in (c.slug for c in _SOURCE_CLASSES) if (source := get_source(slug))]


def enabled_sources(disabled: list[str] | None = None) -> list[JobSource]:
    """Connectors that are enabled in settings, configured, and not user-disabled."""
    turned_off = set(disabled or [])
    result: list[JobSource] = []
    for slug in settings.job_sources_enabled:
        if slug in turned_off:
            continue
        source = get_source(slug)
        if source is not None and source.is_configured:
            result.append(source)
    return result


def reset_registry() -> None:
    """Test hook: drop memoised instances after changing settings."""
    for source in _instances.values():
        source.close()
    _instances.clear()

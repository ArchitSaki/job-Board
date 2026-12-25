"""Portable column types.

The application targets PostgreSQL + pgvector in production but must also run on
SQLite (tests, and a no-Docker local run on Windows). These ``TypeDecorator``s
resolve to the native PostgreSQL type when available and to a portable JSON/TEXT
representation otherwise.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.types import CHAR, TypeDecorator, UserDefinedType


class GUID(TypeDecorator):
    """UUID column: native ``uuid`` on PostgreSQL, 32-char hex on SQLite."""

    impl = CHAR
    cache_ok = True

    def load_dialect_impl(self, dialect):  # noqa: ANN001, ANN201
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PGUUID(as_uuid=True))
        return dialect.type_descriptor(CHAR(32))

    def process_bind_param(self, value, dialect):  # noqa: ANN001, ANN201
        if value is None:
            return None
        if not isinstance(value, uuid.UUID):
            value = uuid.UUID(str(value))
        return value if dialect.name == "postgresql" else value.hex

    def process_result_value(self, value, dialect):  # noqa: ANN001, ANN201
        if value is None:
            return None
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


class JSONBType(TypeDecorator):
    """``JSONB`` on PostgreSQL, ``JSON`` elsewhere."""

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):  # noqa: ANN001, ANN201
        if dialect.name == "postgresql":
            return dialect.type_descriptor(JSONB())
        return dialect.type_descriptor(JSON())


class _Vector(UserDefinedType):
    """Minimal pgvector binding used when the ``pgvector`` package is absent."""

    cache_ok = True

    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **_kw: Any) -> str:
        return f"vector({self.dimensions})"


class Embedding(TypeDecorator):
    """Float vector: ``pgvector.Vector`` on PostgreSQL, JSON list on SQLite.

    Cosine similarity is computed in Python (:mod:`app.services.vector_math`) so
    behaviour is identical on both backends; pgvector additionally enables ANN
    indexes for large corpora.
    """

    impl = Text
    cache_ok = True

    def __init__(self, dimensions: int = 768) -> None:
        self.dimensions = dimensions
        super().__init__()

    def load_dialect_impl(self, dialect):  # noqa: ANN001, ANN201
        if dialect.name == "postgresql":
            try:
                from pgvector.sqlalchemy import Vector  # type: ignore[import-not-found]

                return dialect.type_descriptor(Vector(self.dimensions))
            except ImportError:  # pragma: no cover - depends on optional install
                return dialect.type_descriptor(_Vector(self.dimensions))
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value, dialect):  # noqa: ANN001, ANN201
        if value is None:
            return None
        values = [float(v) for v in value]
        if dialect.name == "postgresql":
            return values
        return json.dumps(values)

    def process_result_value(self, value, dialect):  # noqa: ANN001, ANN201
        if value is None:
            return None
        if isinstance(value, str):
            return json.loads(value)
        return list(value)


class UTCDateTime(TypeDecorator):
    """Timezone-aware datetime that always round-trips as UTC.

    PostgreSQL preserves the offset, but SQLite discards it and returns naive
    values. Normalising here means application code can compare datetimes
    without knowing which backend it is running on.
    """

    impl = DateTime
    cache_ok = True

    # ``timezone`` is accepted (and ignored) because Alembic autogenerates
    # ``UTCDateTime(timezone=True)`` from the underlying impl.
    def __init__(self, timezone: bool = True, **_kwargs: Any) -> None:
        super().__init__(timezone=True)

    def process_bind_param(self, value, dialect):  # noqa: ANN001, ANN201
        if value is None:
            return None
        if not isinstance(value, datetime):
            return value
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def process_result_value(self, value, dialect):  # noqa: ANN001, ANN201
        if value is None or not isinstance(value, datetime):
            return value
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

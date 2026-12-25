"""Pure-Python vector helpers.

Kept dependency-free so cosine similarity behaves identically whether the
embedding came out of pgvector or a SQLite JSON column.
"""

from __future__ import annotations

import math
from collections.abc import Sequence


def dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False))


def norm(a: Sequence[float]) -> float:
    return math.sqrt(sum(x * x for x in a))


def cosine_similarity(a: Sequence[float] | None, b: Sequence[float] | None) -> float:
    """Cosine similarity clamped to ``0..1``. Returns 0 for missing vectors."""
    if not a or not b or len(a) != len(b):
        return 0.0
    denominator = norm(a) * norm(b)
    if denominator == 0:
        return 0.0
    return max(0.0, min(1.0, dot(a, b) / denominator))


def l2_normalize(vector: list[float]) -> list[float]:
    magnitude = norm(vector)
    if magnitude == 0:
        return vector
    return [v / magnitude for v in vector]

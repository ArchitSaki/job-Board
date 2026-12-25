"""Embedding providers.

The default ``hashing`` embedder is deterministic, offline and free: it builds a
sublinear-TF, L2-normalised bag-of-words vector over a hashed vocabulary. Cosine
similarity between two such vectors is a genuine *lexical* similarity measure —
it is **not** a transformer semantic embedding, and the docs say so.

Setting ``EMBEDDING_PROVIDER=openai|gemini`` swaps in real semantic embeddings
without any change to callers.
"""

from __future__ import annotations

import hashlib
import math
from abc import ABC, abstractmethod
from collections import Counter
from typing import Any

from app.core.cache import cache
from app.core.config import settings
from app.core.logging import get_logger
from app.services.text import content_tokens
from app.services.vector_math import l2_normalize

log = get_logger(__name__)

EMBED_CACHE_TTL = 60 * 60 * 24 * 30


class BaseEmbedder(ABC):
    name: str = "base"
    dimensions: int = 768

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one vector per input text."""

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]


class HashingEmbedder(BaseEmbedder):
    """Offline lexical embedder. Deterministic across processes and runs."""

    name = "hashing"

    def __init__(self, dimensions: int | None = None) -> None:
        self.dimensions = dimensions or settings.embedding_dimensions

    def _bucket(self, token: str) -> tuple[int, float]:
        digest = hashlib.blake2b(token.encode(), digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        # Signed hashing reduces collision bias between unrelated tokens.
        return value % self.dimensions, 1.0 if (value >> 63) & 1 else -1.0

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vector = [0.0] * self.dimensions
            tokens = content_tokens(text)
            if not tokens:
                vectors.append(vector)
                continue
            counts = Counter(tokens)
            # Bigrams add a little word-order signal.
            counts.update(f"{a}_{b}" for a, b in zip(tokens, tokens[1:], strict=False))
            for token, count in counts.items():
                index, sign = self._bucket(token)
                vector[index] += sign * (1.0 + math.log(count))
            vectors.append(l2_normalize(vector))
        return vectors


class OpenAIEmbedder(BaseEmbedder):
    name = "openai"

    def __init__(self) -> None:
        self.dimensions = settings.embedding_dimensions
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            from openai import OpenAI  # noqa: PLC0415

            self._client = OpenAI(api_key=settings.openai_api_key)
        return self._client

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            response = self._get_client().embeddings.create(
                model=settings.embedding_model,
                input=[t[:8000] for t in texts],
                dimensions=self.dimensions,
            )
            return [list(item.embedding) for item in response.data]
        except Exception as exc:  # noqa: BLE001 - degrade instead of failing ingestion
            log.warning("embedding_failed_falling_back", provider=self.name, error=str(exc))
            return HashingEmbedder(self.dimensions).embed(texts)


class GeminiEmbedder(BaseEmbedder):
    name = "gemini"

    def __init__(self) -> None:
        self.dimensions = settings.embedding_dimensions
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai  # noqa: PLC0415

            self._client = genai.Client(api_key=settings.google_api_key)
        return self._client

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            client = self._get_client()
            vectors: list[list[float]] = []
            for text in texts:
                response = client.models.embed_content(
                    model=settings.embedding_model or "text-embedding-004",
                    contents=text[:8000],
                )
                values = list(response.embeddings[0].values)
                # Pad/trim so the DB column width always matches.
                if len(values) < self.dimensions:
                    values += [0.0] * (self.dimensions - len(values))
                vectors.append(values[: self.dimensions])
            return vectors
        except Exception as exc:  # noqa: BLE001
            log.warning("embedding_failed_falling_back", provider=self.name, error=str(exc))
            return HashingEmbedder(self.dimensions).embed(texts)


class CachedEmbedder:
    """Wraps an embedder with a content-addressed cache."""

    def __init__(self, inner: BaseEmbedder) -> None:
        self._inner = inner

    @property
    def name(self) -> str:
        return self._inner.name

    @property
    def dimensions(self) -> int:
        return self._inner.dimensions

    def _key(self, text: str) -> str:
        digest = hashlib.sha256(text.encode()).hexdigest()
        return f"emb:{self._inner.name}:{self._inner.dimensions}:{digest}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        results: list[list[float] | None] = [None] * len(texts)
        pending: list[tuple[int, str]] = []

        for i, text in enumerate(texts):
            hit = cache.get_json(self._key(text))
            if isinstance(hit, list):
                results[i] = [float(v) for v in hit]
            else:
                pending.append((i, text))

        if pending:
            fresh = self._inner.embed([t for _, t in pending])
            for (i, text), vector in zip(pending, fresh, strict=False):
                results[i] = vector
                cache.set_json(self._key(text), vector, ttl=EMBED_CACHE_TTL)

        return [r if r is not None else [0.0] * self.dimensions for r in results]

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]


def build_embedder() -> CachedEmbedder:
    provider = settings.effective_embedding_provider
    inner: BaseEmbedder
    if provider == "openai":
        inner = OpenAIEmbedder()
    elif provider == "gemini":
        inner = GeminiEmbedder()
    else:
        inner = HashingEmbedder()
    return CachedEmbedder(inner)


_embedder: CachedEmbedder | None = None


def get_embedder() -> CachedEmbedder:
    global _embedder  # noqa: PLW0603
    if _embedder is None:
        _embedder = build_embedder()
    return _embedder


def reset_embedder() -> None:
    global _embedder  # noqa: PLW0603
    _embedder = None

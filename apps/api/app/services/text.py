"""Text normalisation helpers used across normalisation, dedup, matching and ATS."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit

_WHITESPACE_RE = re.compile(r"\s+")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HTML_ENTITY_RE = re.compile(r"&(#\d+|#x[0-9a-fA-F]+|[a-zA-Z]+);")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9+#. ]+")
# A '.' not surrounded by alphanumerics — i.e. sentence punctuation, not `node.js`.
_STRAY_DOT_RE = re.compile(r"(?<![a-z0-9])\.|\.(?![a-z0-9])")
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9+#.\-]*")
_COMPANY_SUFFIXES = (
    "private limited",
    "pvt ltd",
    "pvt. ltd.",
    "pvt",
    "limited",
    "ltd",
    "llp",
    "inc",
    "incorporated",
    "corp",
    "corporation",
    "co",
    "gmbh",
    "technologies",
    "technology",
    "solutions",
    "labs",
    "systems",
    "india",
)

_ENTITIES = {
    "amp": "&",
    "lt": "<",
    "gt": ">",
    "quot": '"',
    "apos": "'",
    "nbsp": " ",
    "#39": "'",
    "#8217": "'",
    "#8211": "-",
    "#8212": "-",
}

#: Very common English words that carry no matching signal.
STOPWORDS: frozenset[str] = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "with",
        "will",
        "you",
        "your",
        "we",
        "our",
        "us",
        "they",
        "their",
        "this",
        "these",
        "those",
        "but",
        "not",
        "can",
        "may",
        "should",
        "would",
        "could",
        "must",
        "about",
        "into",
        "over",
        "under",
        "more",
        "most",
        "other",
        "such",
        "than",
        "then",
        "there",
        "here",
        "all",
        "any",
        "both",
        "each",
        "few",
        "own",
        "same",
        "so",
        "too",
        "very",
        "just",
        "also",
        "who",
        "whom",
        "which",
        "what",
        "when",
        "where",
        "why",
        "how",
    ]
)


def strip_html(value: str) -> str:
    """Convert an HTML fragment to readable plain text.

    Block-level tags become newlines and list items become dashes so that JD
    structure survives into the analysis stage.
    """
    if not value:
        return ""
    text = value.replace("\r\n", "\n")
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|h[1-6]|tr)>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "\n- ", text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = _HTML_ENTITY_RE.sub(lambda m: _ENTITIES.get(m.group(1).lower(), " "), text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


def normalize_whitespace(value: str) -> str:
    return _WHITESPACE_RE.sub(" ", value or "").strip()


def normalize_text(value: str) -> str:
    """Lowercase, strip accents and punctuation. Used for fuzzy comparisons.

    ``+``, ``#`` and ``.`` survive so ``c++``, ``c#`` and ``node.js`` stay
    intact, but a ``.`` that is not between two alphanumerics (a sentence-ending
    period) is dropped — otherwise ``"and AWS."`` would not match ``"aws"``.
    """
    if not value:
        return ""
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.lower()
    value = _NON_ALNUM_RE.sub(" ", value)
    value = _STRAY_DOT_RE.sub(" ", value)
    return normalize_whitespace(value)


def normalize_company(value: str) -> str:
    """Normalise a company name by dropping legal/marketing suffixes."""
    name = normalize_text(value)
    changed = True
    while changed and name:
        changed = False
        for suffix in _COMPANY_SUFFIXES:
            if name.endswith(" " + suffix):
                name = name[: -(len(suffix) + 1)].strip()
                changed = True
    return name or normalize_text(value)


def normalize_title(value: str) -> str:
    """Normalise a job title: drop req IDs, locations in brackets and seniority noise."""
    title = value or ""
    title = re.sub(r"\([^)]*\)", " ", title)
    title = re.sub(r"\[[^\]]*\]", " ", title)
    title = re.sub(r"(?i)\b(job\s*id|req(uisition)?\s*(id|no|number)?)\s*[:#-]?\s*\w+", " ", title)
    title = re.sub(r"[-–—|/]+", " ", title)
    return normalize_text(title)


def tokenize(value: str) -> list[str]:
    """Split into lowercase tokens, preserving ``c++``/``c#``/``node.js`` shapes."""
    return _TOKEN_RE.findall((value or "").lower())


def content_tokens(value: str) -> list[str]:
    return [t for t in tokenize(value) if t not in STOPWORDS and len(t) > 1]


def token_set(value: str) -> set[str]:
    return set(content_tokens(value))


def canonicalize_url(url: str) -> str:
    """Strip tracking params, fragments, trailing slashes and default ports."""
    if not url:
        return ""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip().lower()
    if not parts.netloc:
        return url.strip().lower()

    netloc = parts.netloc.lower()
    netloc = re.sub(r":(80|443)$", "", netloc)
    netloc = netloc.removeprefix("www.")

    path = re.sub(r"/+$", "", parts.path) or "/"

    keep: list[str] = []
    for pair in parts.query.split("&"):
        if not pair:
            continue
        key = pair.split("=", 1)[0].lower()
        if key.startswith(("utm_", "gh_", "ref", "src", "source", "trk", "fbclid", "gclid")):
            continue
        keep.append(pair)
    query = "&".join(sorted(keep))

    return urlunsplit(("https", netloc, path, query, ""))


def content_hash(value: str) -> str:
    """Stable hash of normalised content, for near-duplicate detection."""
    return hashlib.sha256(normalize_text(value).encode()).hexdigest()


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    intersection = len(a & b)
    if not intersection:
        return 0.0
    return intersection / len(a | b)


def truncate(value: str, limit: int, suffix: str = "…") -> str:
    if len(value) <= limit:
        return value
    return value[: max(0, limit - len(suffix))].rstrip() + suffix


def sentences(value: str) -> list[str]:
    """Split text into sentence-ish chunks (also splits on bullets and newlines)."""
    if not value:
        return []
    chunks = re.split(r"(?<=[.!?])\s+|\n+|•|^\s*[-*]\s+", value, flags=re.MULTILINE)
    return [normalize_whitespace(c) for c in chunks if normalize_whitespace(c)]

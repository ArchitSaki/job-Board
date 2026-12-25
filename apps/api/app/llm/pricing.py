"""Model pricing table for cost estimation.

Prices are USD per 1M tokens and are *estimates* used for the internal cost
dashboard and budget guard. They are not billing-accurate; refresh them when a
provider changes pricing.
"""

from __future__ import annotations

#: (input_per_mtok, output_per_mtok)
PRICING: dict[str, tuple[float, float]] = {
    # Anthropic
    "claude-opus-5": (5.00, 25.00),
    "claude-sonnet-5": (3.00, 15.00),
    "claude-haiku-4-5-20251001": (1.00, 5.00),
    # OpenAI
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "text-embedding-3-small": (0.02, 0.0),
    "text-embedding-3-large": (0.13, 0.0),
    # Google
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-1.5-pro": (1.25, 5.00),
    "gemini-1.5-flash": (0.075, 0.30),
    "text-embedding-004": (0.0, 0.0),
}

#: Used when the model is unknown, so cost is never silently reported as zero.
DEFAULT_PRICE: tuple[float, float] = (3.00, 15.00)


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimated USD cost for one call."""
    price_in, price_out = PRICING.get(model, DEFAULT_PRICE)
    return (input_tokens / 1_000_000) * price_in + (output_tokens / 1_000_000) * price_out


def approximate_tokens(text: str) -> int:
    """Rough token count (~4 chars/token) for providers that omit usage data."""
    return max(1, len(text) // 4)

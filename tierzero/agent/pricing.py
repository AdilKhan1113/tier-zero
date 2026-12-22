"""List prices in US dollars per million tokens: (input, cached input, output). Checked December 2026."""

from __future__ import annotations

PRICES = {
    "claude-opus-5-6": (4.00, 0.20, 20.00),
    "claude-sonnet-5-6": (2.00, 0.10, 10.00),
    "claude-haiku-5-5": (0.10, 0.01, 0.50),
}
CACHE_WRITE = 1.25


def cost_usd(model: str, fresh: int, cache_read: int, cache_write: int, output: int) -> float:
    """Zero for local models and for models that aren't in the table."""
    if model not in PRICES:
        return 0.0
    base, cached, out = PRICES[model]
    return (fresh * base + cache_write * base * CACHE_WRITE + cache_read * cached + output * out) / 1_000_000

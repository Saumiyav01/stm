"""Exact tests and intervals for the E1 analysis (proposal 2.4, 8). Standard library only."""
from __future__ import annotations

from collections.abc import Sequence
from math import ceil, comb, sqrt

ALPHA = 0.05
WILSON_Z = 1.959963984540054  # two-sided 95%


def zero_count_upper(n: int, alpha: float = ALPHA) -> float:
    """One-sided exact (Clopper-Pearson) upper bound on a rate after 0 events in n: 1 - a^(1/n)."""
    if n <= 0:
        return 1.0
    return 1.0 - float(alpha ** (1.0 / n))


def wilson(k: int, n: int, z: float = WILSON_Z) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


def binom_tail_ge(k: int, n: int, p: float) -> float:
    """P(X >= k), X ~ Binomial(n, p)."""
    return sum(comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(max(k, 0), n + 1))


def sign_test(plus: int, minus: int) -> float:
    """Exact two-sided sign test over the discordant pairs (ties dropped). 1.0 with none."""
    n = plus + minus
    if n == 0:
        return 1.0
    return min(1.0, 2 * binom_tail_ge(max(plus, minus), n, 0.5))


def holm(pvalues: dict[str, float], alpha: float = ALPHA) -> dict[str, tuple[float, bool]]:
    """Holm-Bonferroni: adjusted p-value and rejection per hypothesis."""
    order = sorted(pvalues, key=lambda h: pvalues[h])
    m = len(order)
    out: dict[str, tuple[float, bool]] = {}
    running = 0.0
    still = True
    for i, h in enumerate(order):
        adj = min(1.0, (m - i) * pvalues[h])
        running = max(running, adj)
        still = still and pvalues[h] <= alpha / (m - i)
        out[h] = (running, still)
    return out


def quantiles(xs: Sequence[float], qs: Sequence[float] = (0.0, 0.25, 0.5, 0.75, 1.0)) -> list[float]:
    """Nearest-rank quantiles: the ceil(q n)-th smallest value (a sample value, no interpolation)."""
    if not xs:
        return []
    s = sorted(xs)
    return [s[min(len(s), max(1, ceil(q * len(s)))) - 1] for q in qs]

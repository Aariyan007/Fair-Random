"""A dependency-free chi-square goodness-of-fit test, used by the statistical tests."""

from __future__ import annotations

import math
from collections.abc import Hashable, Mapping, Sequence
from typing import TypeVar

__all__ = ["ALPHA", "chi2_sf", "uniform_p_value"]

ALPHA = 1e-6  # a correct generator fails a check at this level about once in a million runs

H = TypeVar("H", bound=Hashable)


def chi2_sf(stat: float, df: int) -> float:
    """Upper tail of the chi-square distribution: the regularized gamma Q(df/2, stat/2)."""
    a, x = df / 2.0, stat / 2.0
    if x <= 0:
        return 1.0
    log_prefix = -x + a * math.log(x) - math.lgamma(a)
    if x < a + 1:  # series for the lower tail P(a, x)
        term = total = 1.0 / a
        n = a
        while abs(term) > abs(total) * 1e-15:
            n += 1
            term *= x / n
            total += term
        return max(0.0, 1.0 - total * math.exp(log_prefix))
    tiny = 1e-300  # continued fraction for Q(a, x), modified Lentz method
    b = x + 1 - a
    c = 1 / tiny
    d = 1 / b
    h = d
    for i in range(1, 10_000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-15:
            break
    return math.exp(log_prefix) * h


def uniform_p_value(counts: Mapping[H, int], categories: Sequence[H]) -> float:
    """P-value of the chi-square test that ``counts`` is uniform over ``categories``."""
    if set(counts) - set(categories):
        raise ValueError("counts has values outside the categories")
    expected = sum(counts.values()) / len(categories)
    stat = sum((counts.get(c, 0) - expected) ** 2 / expected for c in categories)
    return chi2_sf(stat, len(categories) - 1)

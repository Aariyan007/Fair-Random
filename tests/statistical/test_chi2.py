"""Checks the chi-square helper against published table values."""

from __future__ import annotations

from collections import Counter

import pytest

from tests.statistical.chi2 import ALPHA, chi2_sf, uniform_p_value


@pytest.mark.parametrize(
    ("stat", "df", "expected", "tolerance"),
    [
        (5.991464547, 2, 0.05, 1e-6),
        (3.841458821, 1, 0.05, 1e-6),
        (66.3386, 49, 0.05, 5e-4),
        (48.33, 49, 0.5, 0.01),
    ],
)
def test_chi2_sf_matches_tables(stat: float, df: int, expected: float, tolerance: float) -> None:
    assert abs(chi2_sf(stat, df) - expected) < tolerance


def test_chi2_sf_edges() -> None:
    assert chi2_sf(0, 49) == 1.0
    assert chi2_sf(5_000, 49) == 0.0


def test_uniform_p_value() -> None:
    assert uniform_p_value(Counter({1: 100, 2: 100}), [1, 2]) == 1.0
    assert uniform_p_value(Counter({1: 200}), [1, 2]) < ALPHA


def test_uniform_p_value_rejects_unknown_values() -> None:
    with pytest.raises(ValueError, match="outside the categories"):
        uniform_p_value(Counter({3: 1}), [1, 2])

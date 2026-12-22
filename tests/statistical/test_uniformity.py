"""Chi-square checks of the real generator, at alpha = 1e-6."""

from __future__ import annotations

from collections import Counter
from itertools import permutations

import pytest

from fair_random.core import draws
from fair_random.core.sources import OsSource, SeededSource
from tests.statistical.chi2 import ALPHA, uniform_p_value

pytestmark = pytest.mark.statistical

SOURCE = OsSource()
BATCHES = 100  # 100 batches of 1,000 draws = 100,000 draws


def test_random_int_is_uniform() -> None:
    counts = Counter(
        value for _ in range(BATCHES) for value in draws.random_int(SOURCE, 1, 50, 1_000)
    )
    assert uniform_p_value(counts, range(1, 51)) > ALPHA


def test_coin_flip_is_uniform() -> None:
    counts = Counter(value for _ in range(BATCHES) for value in draws.coin_flip(SOURCE, 1_000))
    assert uniform_p_value(counts, ["heads", "tails"]) > ALPHA


def test_roll_dice_is_uniform() -> None:
    counts = Counter(value for _ in range(BATCHES) for value in draws.roll_dice(SOURCE, 6, 1_000))
    assert uniform_p_value(counts, range(1, 7)) > ALPHA


def test_shuffle_gives_every_order_equally() -> None:
    items = (0, 1, 2, 3, 4)
    counts = Counter(tuple(draws.shuffle(SOURCE, items)) for _ in range(120_000))
    assert uniform_p_value(counts, list(permutations(items))) > ALPHA


def test_pick_gives_every_ordered_pair_equally() -> None:
    items = list(range(6))
    counts = Counter(tuple(draws.pick(SOURCE, items, 2)) for _ in range(60_000))
    assert uniform_p_value(counts, list(permutations(items, 2))) > ALPHA


def test_the_seeded_test_source_is_uniform_too() -> None:
    seeded = SeededSource("uniform", insecure=True)
    counts = Counter(seeded.randbelow(50) for _ in range(100_000))
    assert uniform_p_value(counts, range(50)) > ALPHA


def test_the_check_catches_modulo_bias() -> None:
    """Shows the checks have power: ``byte % 50`` favours 1 to 6, and the check sees it."""
    raw = SeededSource("modulo", insecure=True)
    counts = Counter(raw.token_bytes(1)[0] % 50 + 1 for _ in range(100_000))
    assert uniform_p_value(counts, range(1, 51)) < ALPHA

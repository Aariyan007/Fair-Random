"""Tests for the draw functions."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fair_random.core import draws
from fair_random.core.sources import SeededSource
from fair_random.errors import ConfigError

SEEDS = st.binary(max_size=16)


def source_for(seed: bytes) -> SeededSource:
    return SeededSource(seed, insecure=True)


@given(
    low=st.integers(-(10**12), 10**12),
    span=st.integers(1, 10**12),
    count=st.integers(1, 20),
    seed=SEEDS,
)
def test_random_int_stays_in_range(low: int, span: int, count: int, seed: bytes) -> None:
    high = low + span - 1
    values = draws.random_int(source_for(seed), low, high, count)
    assert len(values) == count
    assert all(low <= value <= high for value in values)


def test_random_int_reaches_both_ends(seeded: SeededSource) -> None:
    assert set(draws.random_int(seeded, 1, 3, 200)) == {1, 2, 3}


def test_random_int_single_value_range(seeded: SeededSource) -> None:
    assert draws.random_int(seeded, 7, 7, 3) == [7, 7, 7]


def test_random_int_accepts_the_largest_range(seeded: SeededSource) -> None:
    low = -(2**62)
    (value,) = draws.random_int(seeded, low, low + 2**63 - 1)
    assert low <= value < low + 2**63


@pytest.mark.parametrize(
    ("low", "high", "count", "message"),
    [
        (5, 4, 1, "must not be greater"),
        (0, 2**63, 1, "may hold at most"),
        (1, 2, 0, "count must be from 1"),
        (1, 2, 1_001, "count must be from 1"),
        (True, 2, 1, "low must be an integer"),
        (1, 2.0, 1, "high must be an integer"),
    ],
)
def test_random_int_rejects_bad_input(
    seeded: SeededSource, low: Any, high: Any, count: Any, message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        draws.random_int(seeded, low, high, count)


def test_coin_flip_gives_heads_and_tails(seeded: SeededSource) -> None:
    assert set(draws.coin_flip(seeded, 100)) == {"heads", "tails"}


def test_roll_dice_uses_every_face(seeded: SeededSource) -> None:
    assert set(draws.roll_dice(seeded, 6, 600)) == {1, 2, 3, 4, 5, 6}


@pytest.mark.parametrize("sides", [1, 1_001, True])
def test_roll_dice_rejects_bad_sides(seeded: SeededSource, sides: int) -> None:
    with pytest.raises(ConfigError, match="sides"):
        draws.roll_dice(seeded, sides)


@given(items=st.lists(st.integers(), max_size=50), seed=SEEDS)
def test_shuffle_is_a_permutation(items: list[int], seed: bytes) -> None:
    original = list(items)
    shuffled = draws.shuffle(source_for(seed), items)
    assert Counter(shuffled) == Counter(original)
    assert items == original  # the input is not changed


def test_shuffle_of_nothing_is_nothing(seeded: SeededSource) -> None:
    empty: list[str] = []
    assert draws.shuffle(seeded, empty) == []


def test_shuffle_rejects_a_bare_string(seeded: SeededSource) -> None:
    with pytest.raises(ConfigError, match="not a single string"):
        draws.shuffle(seeded, "abc")


def test_shuffle_limits_the_list_size(seeded: SeededSource) -> None:
    with pytest.raises(ConfigError, match="at most 10000 items"):
        draws.shuffle(seeded, list(range(draws.MAX_ITEMS + 1)))


@given(
    items=st.lists(st.integers(), min_size=1, max_size=30, unique=True),
    data=st.data(),
    seed=SEEDS,
)
def test_pick_returns_k_distinct_items(items: list[int], data: st.DataObject, seed: bytes) -> None:
    k = data.draw(st.integers(1, len(items)))
    picked = draws.pick(source_for(seed), items, k)
    assert len(picked) == k
    assert len(set(picked)) == k
    assert set(picked) <= set(items)


def test_picking_every_item_is_a_shuffle(seeded: SeededSource) -> None:
    items = ["a", "b", "c", "d"]
    assert sorted(draws.pick(seeded, items, 4)) == items


def test_repeated_entries_count_as_separate_items(seeded: SeededSource) -> None:
    assert draws.pick(seeded, ["x", "x"], 2) == ["x", "x"]


@pytest.mark.parametrize(
    ("items", "k", "message"),
    [
        ([], 1, "must not be empty"),
        (["a"], 0, "k must be from 1 to 1"),
        (["a"], 2, "k must be from 1 to 1"),
        (["a"], True, "k must be an integer"),
    ],
)
def test_pick_rejects_bad_input(
    seeded: SeededSource, items: list[str], k: int, message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        draws.pick(seeded, items, k)

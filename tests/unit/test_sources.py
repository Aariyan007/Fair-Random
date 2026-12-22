"""Tests for the randomness sources."""

from __future__ import annotations

from typing import Any

import pytest

from fair_random.core.sources import EntropySource, OsSource, SeededSource
from fair_random.errors import ConfigError


def test_os_source_draws_in_range() -> None:
    source = OsSource()
    assert all(0 <= source.randbelow(10) < 10 for _ in range(1_000))
    assert len(source.token_bytes(32)) == 32


def test_both_sources_meet_the_protocol() -> None:
    assert isinstance(OsSource(), EntropySource)
    assert isinstance(SeededSource("x", insecure=True), EntropySource)


def test_source_names_go_on_receipts() -> None:
    assert OsSource().name == "os"
    assert SeededSource("x", insecure=True).name == "seeded"


def test_seeded_source_needs_the_insecure_flag() -> None:
    with pytest.raises(ConfigError, match="insecure=True"):
        SeededSource("x")


def test_same_seed_gives_the_same_stream() -> None:
    a = SeededSource("seed", insecure=True)
    b = SeededSource(b"seed", insecure=True)
    assert [a.randbelow(1_000) for _ in range(50)] == [b.randbelow(1_000) for _ in range(50)]
    assert a.token_bytes(40) == b.token_bytes(40)


def test_different_seeds_give_different_streams() -> None:
    a = SeededSource("one", insecure=True)
    b = SeededSource("two", insecure=True)
    assert a.token_bytes(32) != b.token_bytes(32)


def test_seeded_stream_does_not_depend_on_read_sizes() -> None:
    whole = SeededSource("s", insecure=True).token_bytes(100)
    parts = SeededSource("s", insecure=True)
    assert parts.token_bytes(1) + parts.token_bytes(33) + parts.token_bytes(66) == whole


def test_seeded_stream_is_pinned() -> None:
    # HMAC-SHA256(seed, counter as 8 big-endian bytes), block after block.
    assert SeededSource("test-seed", insecure=True).token_bytes(8).hex() == "a5f0a9b6f06f2eba"


def test_randbelow_one_is_always_zero() -> None:
    assert SeededSource("x", insecure=True).randbelow(1) == 0


@pytest.mark.parametrize("source", [OsSource(), SeededSource("x", insecure=True)])
@pytest.mark.parametrize("bad", [0, -1, True, 2.5])
def test_randbelow_rejects_bad_bounds(source: EntropySource, bad: Any) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        source.randbelow(bad)


@pytest.mark.parametrize("source", [OsSource(), SeededSource("x", insecure=True)])
def test_token_bytes_rejects_negative_sizes(source: EntropySource) -> None:
    with pytest.raises(ValueError, match="non-negative integer"):
        source.token_bytes(-1)


def test_zero_bytes_is_empty() -> None:
    assert OsSource().token_bytes(0) == b""
    assert SeededSource("x", insecure=True).token_bytes(0) == b""


def test_repr_hides_the_seed() -> None:
    assert "s3cr3t" not in repr(SeededSource("s3cr3t", insecure=True))
    assert repr(OsSource()) == "OsSource()"

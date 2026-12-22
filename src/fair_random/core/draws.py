"""Unbiased draws. Each function takes the EntropySource to draw from."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypeVar

from fair_random.core.sources import EntropySource
from fair_random.errors import ConfigError

__all__ = [
    "MAX_COUNT",
    "MAX_ITEMS",
    "MAX_RANGE",
    "MAX_SIDES",
    "coin_flip",
    "pick",
    "random_int",
    "roll_dice",
    "shuffle",
]

T = TypeVar("T")

MAX_COUNT = 1_000
MAX_RANGE = 2**63
MAX_SIDES = 1_000
MAX_ITEMS = 10_000


def random_int(source: EntropySource, low: int, high: int, count: int = 1) -> list[int]:
    """``count`` uniform integers from ``low`` to ``high``, both included."""
    _require_int("low", low)
    _require_int("high", high)
    _require_count(count)
    if low > high:
        raise ConfigError(f"low ({low}) must not be greater than high ({high})")
    span = high - low + 1
    if span > MAX_RANGE:
        raise ConfigError(f"the range may hold at most 2**63 values, got {span}")
    return [low + source.randbelow(span) for _ in range(count)]


def coin_flip(source: EntropySource, count: int = 1) -> list[str]:
    """``count`` fair coin flips, each ``"heads"`` or ``"tails"``."""
    _require_count(count)
    return ["heads" if source.randbelow(2) == 0 else "tails" for _ in range(count)]


def roll_dice(source: EntropySource, sides: int = 6, count: int = 1) -> list[int]:
    """``count`` rolls of a fair die whose faces are numbered 1 to ``sides``."""
    _require_int("sides", sides)
    _require_count(count)
    if not 2 <= sides <= MAX_SIDES:
        raise ConfigError(f"sides must be from 2 to {MAX_SIDES}, got {sides}")
    return [1 + source.randbelow(sides) for _ in range(count)]


def shuffle(source: EntropySource, items: Sequence[T]) -> list[T]:
    """A uniformly random order of ``items`` (Fisher-Yates). The input is not changed."""
    _require_items(items, allow_empty=True)
    out = list(items)
    for i in range(len(out) - 1, 0, -1):
        j = source.randbelow(i + 1)
        out[i], out[j] = out[j], out[i]
    return out


def pick(source: EntropySource, items: Sequence[T], k: int = 1) -> list[T]:
    """``k`` items chosen uniformly at random, without repeats (partial Fisher-Yates)."""
    _require_items(items, allow_empty=False)
    _require_int("k", k)
    if not 1 <= k <= len(items):
        raise ConfigError(f"k must be from 1 to {len(items)}, got {k}")
    pool = list(items)
    for i in range(k):
        j = i + source.randbelow(len(pool) - i)
        pool[i], pool[j] = pool[j], pool[i]
    return pool[:k]


def _require_int(name: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{name} must be an integer, got {value!r}")


def _require_count(count: int) -> None:
    _require_int("count", count)
    if not 1 <= count <= MAX_COUNT:
        raise ConfigError(f"count must be from 1 to {MAX_COUNT}, got {count}")


def _require_items(items: Sequence[object], *, allow_empty: bool) -> None:
    if isinstance(items, str | bytes):
        raise ConfigError("items must be a list, not a single string")
    if not allow_empty and len(items) == 0:
        raise ConfigError("items must not be empty")
    if len(items) > MAX_ITEMS:
        raise ConfigError(f"at most {MAX_ITEMS} items are allowed, got {len(items)}")

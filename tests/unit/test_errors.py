"""Tests for the error classes."""

from __future__ import annotations

import pytest

from fair_random.errors import ConfigError, DrawLimitError, FairRandomError, GameNotFoundError


@pytest.mark.parametrize("error", [ConfigError, DrawLimitError, GameNotFoundError])
def test_every_error_is_a_fair_random_error(error: type[Exception]) -> None:
    assert issubclass(error, FairRandomError)


def test_config_error_is_also_a_value_error() -> None:
    assert issubclass(ConfigError, ValueError)


def test_game_not_found_is_also_a_lookup_error() -> None:
    assert issubclass(GameNotFoundError, LookupError)

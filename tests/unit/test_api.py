"""Tests for the FairRandom facade and the package's public names."""

from __future__ import annotations

import importlib.metadata
from typing import Any

import pytest

import fair_random
from fair_random import ConfigError, FairRandom, MemoryStore, OsSource, Receipt, SeededSource


def test_defaults() -> None:
    fr = FairRandom()
    assert isinstance(fr.source, OsSource)
    assert isinstance(fr.store, MemoryStore)
    assert fr.max_draws_per_turn == 8
    assert repr(fr) == "FairRandom(source=OsSource(), max_draws_per_turn=8)"


def test_a_turn_through_the_facade() -> None:
    seen: list[Receipt] = []
    fr = FairRandom(source=SeededSource("api", insecure=True), on_draw=seen.append)
    turn = fr.begin_turn()
    result = fr.call_tool("random_int", {"low": 1, "high": 6}, turn=turn)
    assert not result.is_error
    assert fr.receipts() == seen == turn.draws


def test_settings_reach_every_part() -> None:
    fr = FairRandom(max_draws_per_turn=1, tool_prefix="fr_", allow_model_reveal=False)
    names = {spec.name for spec in fr.tool_specs()}
    assert "fr_coin_flip" in names
    assert "fr_reveal_secret_number" not in names
    turn = fr.begin_turn()
    assert not fr.call_tool("fr_coin_flip", {}, turn=turn).is_error
    assert fr.call_tool("fr_coin_flip", {}, turn=turn).is_error


def test_each_instance_is_its_own_owner() -> None:
    shared = MemoryStore()
    alice = FairRandom(store=shared)
    bob = FairRandom(store=shared)
    started = alice.call_tool(
        "start_secret_number", {"low": 1, "high": 10}, turn=alice.begin_turn()
    )
    arguments = {"game_id": started.content["game_id"]}
    assert bob.call_tool("reveal_secret_number", arguments, turn=bob.begin_turn()).is_error
    assert alice.owner != bob.owner


@pytest.mark.parametrize(
    "settings", [{"max_draws_per_turn": 0}, {"game_ttl_seconds": 0}, {"tool_prefix": "a b"}]
)
def test_bad_settings_raise_config_error(settings: dict[str, Any]) -> None:
    with pytest.raises(ConfigError):
        FairRandom(**settings)


def test_version_comes_from_the_installed_package() -> None:
    assert fair_random.__version__ == importlib.metadata.version("fair-random")


def test_public_names() -> None:
    assert sorted(fair_random.__all__) == sorted(
        [
            "Commitment",
            "ConfigError",
            "DrawLimitError",
            "EntropySource",
            "FairRandom",
            "FairRandomError",
            "GameNotFoundError",
            "Intent",
            "MemoryStore",
            "OsSource",
            "Receipt",
            "RelayResult",
            "Reveal",
            "SecretStore",
            "SeededSource",
            "ToolResult",
            "ToolSpec",
            "Turn",
            "__version__",
            "check_relay",
            "detect_intent",
            "verify_commitment",
        ]
    )
    for name in fair_random.__all__:
        assert hasattr(fair_random, name)

"""Tests for MemoryStore."""

from __future__ import annotations

import threading

import pytest

from fair_random.core.commit import Commitment
from fair_random.core.store import GameState, MemoryStore, SecretGame
from fair_random.errors import ConfigError, FairRandomError
from tests.helpers import FakeClock


def make_game(game_id: str = "g-00000001", secret: int = 42) -> SecretGame:
    return SecretGame(
        game_id=game_id,
        owner="alice",
        low=1,
        high=100,
        secret=secret,
        nonce=bytes(32),
        commitment=Commitment("ab" * 32),
    )


def test_put_then_get() -> None:
    store = MemoryStore()
    game = make_game()
    store.put(game, ttl_seconds=60)
    assert store.get(game.game_id) is game
    assert len(store) == 1


def test_a_missing_game_is_none() -> None:
    assert MemoryStore().get("g-missing") is None


def test_games_expire() -> None:
    clock = FakeClock()
    store = MemoryStore(clock=clock)
    store.put(make_game(), ttl_seconds=60)
    clock.now += 59
    assert store.get("g-00000001") is not None
    clock.now += 1
    assert store.get("g-00000001") is None
    assert len(store) == 0


def test_storing_again_restarts_the_clock() -> None:
    clock = FakeClock()
    store = MemoryStore(clock=clock)
    game = make_game()
    store.put(game, ttl_seconds=60)
    clock.now += 50
    store.put(game, ttl_seconds=60)
    clock.now += 50
    assert store.get(game.game_id) is game


def test_delete() -> None:
    store = MemoryStore()
    store.put(make_game(), ttl_seconds=60)
    store.delete("g-00000001")
    store.delete("g-00000001")  # deleting twice is fine
    assert store.get("g-00000001") is None


def test_a_full_store_refuses_new_games_until_some_expire() -> None:
    clock = FakeClock()
    store = MemoryStore(max_games=2, clock=clock)
    store.put(make_game("g-1"), ttl_seconds=60)
    store.put(make_game("g-2"), ttl_seconds=60)
    with pytest.raises(FairRandomError, match="too many open games"):
        store.put(make_game("g-3"), ttl_seconds=60)
    store.put(make_game("g-2"), ttl_seconds=60)  # updating a stored game is fine
    clock.now += 60
    store.put(make_game("g-3"), ttl_seconds=60)
    assert len(store) == 1


@pytest.mark.parametrize("max_games", [0, -1, True])
def test_max_games_must_be_positive(max_games: int) -> None:
    with pytest.raises(ConfigError, match="max_games"):
        MemoryStore(max_games=max_games)


def test_repr_hides_the_secret_and_the_nonce() -> None:
    game = make_game(secret=987654321)
    text = repr(game)
    assert "987654321" not in text
    assert "secret=<hidden>" in text
    assert "nonce=<hidden>" in text
    assert str(game) == text


def test_new_games_are_active() -> None:
    assert make_game().state is GameState.ACTIVE


def test_many_threads_at_once() -> None:
    store = MemoryStore()

    def worker(first: int) -> None:
        for number in range(first, first + 500):
            store.put(make_game(f"g-{number}"), ttl_seconds=60)
            store.get(f"g-{number}")

    threads = [threading.Thread(target=worker, args=(n * 500,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(store) == 4_000

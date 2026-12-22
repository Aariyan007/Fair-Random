"""Tests for secret number games."""

from __future__ import annotations

import re

import pytest

from fair_random.core.commit import verify
from fair_random.core.games import SecretGames
from fair_random.core.sources import SeededSource
from fair_random.core.store import MemoryStore
from fair_random.errors import ConfigError, FairRandomError, GameNotFoundError
from tests.helpers import FakeClock, FixedSource

LOW = 10**12  # a secret this long cannot turn up in a hex digest by chance
SECRET = LOW + 41  # what FixedSource(41) draws from LOW to LOW + 99


@pytest.fixture
def games() -> SecretGames:
    return SecretGames(FixedSource(41), MemoryStore())


def start(games: SecretGames, owner: str = "alice") -> str:
    return games.start(owner, LOW, LOW + 99).game_id


def test_start_shows_only_the_id_the_range_and_the_commitment(games: SecretGames) -> None:
    started = games.start("alice", LOW, LOW + 99)
    assert re.fullmatch(r"g-[0-9a-f]{8}", started.game_id)
    assert (started.low, started.high) == (LOW, LOW + 99)
    assert len(started.commitment.digest_hex) == 64
    assert str(SECRET) not in repr(started)


def test_hints_and_guess_count(games: SecretGames) -> None:
    game_id = start(games)
    assert games.check_guess("alice", game_id, LOW).result == "higher"
    assert games.check_guess("alice", game_id, LOW + 99).result == "lower"
    result = games.check_guess("alice", game_id, SECRET)
    assert (result.result, result.guesses) == ("correct", 3)
    assert str(SECRET) not in repr(result)


def test_reveal_proves_the_secret(games: SecretGames) -> None:
    started = games.start("alice", LOW, LOW + 99)
    games.check_guess("alice", started.game_id, SECRET)
    reveal, commitment = games.reveal("alice", started.game_id)
    assert reveal.value == SECRET
    assert commitment == started.commitment
    assert verify(commitment, reveal)
    assert reveal.context == {"game_id": started.game_id, "low": LOW, "high": LOW + 99}


def test_a_player_can_give_up(games: SecretGames) -> None:
    game_id = start(games)
    reveal, _ = games.reveal("alice", game_id)
    assert reveal.value == SECRET


def test_reveal_ends_the_game(games: SecretGames) -> None:
    game_id = start(games)
    games.reveal("alice", game_id)
    with pytest.raises(GameNotFoundError):
        games.reveal("alice", game_id)
    with pytest.raises(GameNotFoundError):
        games.check_guess("alice", game_id, SECRET)


def test_no_guesses_after_the_right_one(games: SecretGames) -> None:
    game_id = start(games)
    games.check_guess("alice", game_id, SECRET)
    with pytest.raises(FairRandomError, match="already solved"):
        games.check_guess("alice", game_id, SECRET)


def test_games_belong_to_their_owner(games: SecretGames) -> None:
    game_id = start(games, owner="alice")
    with pytest.raises(GameNotFoundError, match="no open game"):
        games.check_guess("mallory", game_id, SECRET)
    with pytest.raises(GameNotFoundError, match="no open game"):
        games.reveal("mallory", game_id)


@pytest.mark.parametrize("guess", [LOW - 1, LOW + 100, True])
def test_bad_guesses_are_refused_and_not_counted(games: SecretGames, guess: int) -> None:
    game_id = start(games)
    with pytest.raises(ConfigError, match="guess must be"):
        games.check_guess("alice", game_id, guess)
    assert games.check_guess("alice", game_id, SECRET).guesses == 1


def test_games_expire() -> None:
    clock = FakeClock()
    games = SecretGames(FixedSource(41), MemoryStore(clock=clock), ttl_seconds=60)
    game_id = start(games)
    clock.now += 60
    with pytest.raises(GameNotFoundError, match="expired"):
        games.check_guess("alice", game_id, SECRET)


@pytest.mark.parametrize("ttl", [0, -5, True])
def test_ttl_must_be_positive(ttl: int) -> None:
    with pytest.raises(ConfigError, match="ttl_seconds"):
        SecretGames(FixedSource(0), MemoryStore(), ttl_seconds=ttl)


def test_low_above_high_is_refused(games: SecretGames) -> None:
    with pytest.raises(ConfigError, match="must not be greater"):
        games.start("alice", 10, 1)


def test_game_ids_are_unique(seeded: SeededSource) -> None:
    games = SecretGames(seeded, MemoryStore())
    ids = {games.start("alice", 1, 10).game_id for _ in range(500)}
    assert len(ids) == 500

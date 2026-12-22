"""Secret number games: the model hosts the game but never sees the number."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Literal

from fair_random.core.commit import Commitment, JSONValue, Reveal, commit
from fair_random.core.draws import random_int
from fair_random.core.sources import EntropySource
from fair_random.core.store import DEFAULT_TTL_SECONDS, GameState, SecretGame, SecretStore
from fair_random.errors import ConfigError, FairRandomError, GameNotFoundError

__all__ = ["GuessResult", "SecretGames", "StartedGame"]

GuessOutcome = Literal["higher", "lower", "correct"]


@dataclass(frozen=True)
class StartedGame:
    """What the model may see when a game starts: no secret, only its commitment."""

    game_id: str
    low: int
    high: int
    commitment: Commitment


@dataclass(frozen=True)
class GuessResult:
    """``result`` is "higher" when the secret is higher than the guess."""

    game_id: str
    result: GuessOutcome
    guesses: int


class SecretGames:
    """Starts games, checks guesses and reveals secrets, for many owners at once."""

    def __init__(
        self,
        source: EntropySource,
        store: SecretStore,
        *,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> None:
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or ttl_seconds <= 0:
            raise ConfigError("ttl_seconds must be a positive integer")
        self._source = source
        self._store = store
        self._ttl = ttl_seconds
        self._lock = threading.Lock()

    def start(self, owner: str, low: int, high: int) -> StartedGame:
        """Draw a secret from ``low`` to ``high``, store it, and return its commitment."""
        secret = random_int(self._source, low, high)[0]
        with self._lock:
            game_id = self._new_id()
            commitment, reveal = commit(self._source, secret, _context(game_id, low, high))
            game = SecretGame(
                game_id=game_id,
                owner=owner,
                low=low,
                high=high,
                secret=secret,
                nonce=bytes.fromhex(reveal.nonce_hex),
                commitment=commitment,
            )
            self._store.put(game, self._ttl)
        return StartedGame(game_id=game_id, low=low, high=high, commitment=commitment)

    def check_guess(self, owner: str, game_id: str, guess: int) -> GuessResult:
        """Compare ``guess`` with the secret without revealing it."""
        if isinstance(guess, bool) or not isinstance(guess, int):
            raise ConfigError(f"guess must be an integer, got {guess!r}")
        with self._lock:
            game = self._load(owner, game_id)
            if game.state is not GameState.ACTIVE:
                raise FairRandomError(f"game {game_id} is already solved; reveal it for the proof")
            if not game.low <= guess <= game.high:
                raise ConfigError(f"guess must be from {game.low} to {game.high}, got {guess}")
            game.guesses += 1
            result: GuessOutcome
            if guess < game.secret:
                result = "higher"
            elif guess > game.secret:
                result = "lower"
            else:
                result = "correct"
                game.state = GameState.SOLVED
            self._store.put(game, self._ttl)
            return GuessResult(game_id=game_id, result=result, guesses=game.guesses)

    def reveal(self, owner: str, game_id: str) -> tuple[Reveal, Commitment]:
        """End the game and return the secret with its proof. The game is deleted."""
        with self._lock:
            game = self._load(owner, game_id)
            self._store.delete(game_id)
        reveal = Reveal(
            value=game.secret,
            nonce_hex=game.nonce.hex(),
            context=_context(game.game_id, game.low, game.high),
        )
        return reveal, game.commitment

    def _load(self, owner: str, game_id: str) -> SecretGame:
        game = self._store.get(game_id)
        if game is None or game.owner != owner:
            raise GameNotFoundError(f"no open game {game_id!r}; it may have expired")
        return game

    def _new_id(self) -> str:
        while True:
            game_id = "g-" + self._source.token_bytes(4).hex()
            if self._store.get(game_id) is None:
                return game_id


def _context(game_id: str, low: int, high: int) -> dict[str, JSONValue]:
    return {"game_id": game_id, "low": low, "high": high}

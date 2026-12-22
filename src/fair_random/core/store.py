"""Where secret games live: outside the model's context, with a time limit."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from fair_random.core.commit import Commitment
from fair_random.errors import ConfigError, FairRandomError

__all__ = [
    "DEFAULT_MAX_GAMES",
    "DEFAULT_TTL_SECONDS",
    "GameState",
    "MemoryStore",
    "SecretGame",
    "SecretStore",
]

DEFAULT_TTL_SECONDS = 86_400
DEFAULT_MAX_GAMES = 10_000


class GameState(str, Enum):
    """A stored game is active until the right guess, then solved until revealed."""

    ACTIVE = "active"
    SOLVED = "solved"


@dataclass(eq=False, repr=False)
class SecretGame:
    """One guessing game. ``secret`` and ``nonce`` never leave the store before reveal."""

    game_id: str
    owner: str
    low: int
    high: int
    secret: int
    nonce: bytes
    commitment: Commitment
    guesses: int = 0
    state: GameState = GameState.ACTIVE

    def __repr__(self) -> str:
        return (
            f"SecretGame(game_id={self.game_id!r}, owner={self.owner!r}, low={self.low}, "
            f"high={self.high}, guesses={self.guesses}, state={self.state.value!r}, "
            "secret=<hidden>, nonce=<hidden>)"
        )


class SecretStore(Protocol):
    """Storage for secret games. Implementations must be safe to call from many threads."""

    def put(self, game: SecretGame, ttl_seconds: int) -> None: ...

    def get(self, game_id: str) -> SecretGame | None: ...

    def delete(self, game_id: str) -> None: ...


class MemoryStore:
    """An in-memory SecretStore with a time limit per game and a cap on open games."""

    def __init__(
        self,
        *,
        max_games: int = DEFAULT_MAX_GAMES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if isinstance(max_games, bool) or not isinstance(max_games, int) or max_games < 1:
            raise ConfigError("max_games must be a positive integer")
        self._games: dict[str, tuple[SecretGame, float]] = {}
        self._max_games = max_games
        self._clock = clock
        self._lock = threading.Lock()

    def put(self, game: SecretGame, ttl_seconds: int) -> None:
        """Store ``game`` until ``ttl_seconds`` from now. Storing it again restarts the clock."""
        with self._lock:
            now = self._clock()
            self._drop_expired(now)
            if game.game_id not in self._games and len(self._games) >= self._max_games:
                raise FairRandomError(
                    f"too many open games (limit {self._max_games}); try again later"
                )
            self._games[game.game_id] = (game, now + ttl_seconds)

    def get(self, game_id: str) -> SecretGame | None:
        """The game, or None when it does not exist or has expired."""
        with self._lock:
            entry = self._games.get(game_id)
            if entry is None:
                return None
            game, expires_at = entry
            if self._clock() >= expires_at:
                del self._games[game_id]
                return None
            return game

    def delete(self, game_id: str) -> None:
        with self._lock:
            self._games.pop(game_id, None)

    def __len__(self) -> int:
        with self._lock:
            self._drop_expired(self._clock())
            return len(self._games)

    def _drop_expired(self, now: float) -> None:
        for game_id in [gid for gid, (_, expires_at) in self._games.items() if now >= expires_at]:
            del self._games[game_id]

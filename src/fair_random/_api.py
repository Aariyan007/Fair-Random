"""FairRandom: the settings and the state that every integration shares."""

from __future__ import annotations

import secrets
from collections.abc import Callable, Mapping
from typing import Any

from fair_random.core.games import SecretGames
from fair_random.core.ledger import DEFAULT_MAX_DRAWS_PER_TURN, Ledger, Receipt, Turn
from fair_random.core.sources import EntropySource, OsSource
from fair_random.core.store import DEFAULT_TTL_SECONDS, MemoryStore, SecretStore
from fair_random.core.tools import Dispatcher, ToolResult, ToolSpec

__all__ = ["FairRandom"]


class FairRandom:
    """Holds the randomness source, the secret store, the ledger and the tool dispatcher."""

    def __init__(
        self,
        *,
        source: EntropySource | None = None,
        store: SecretStore | None = None,
        max_draws_per_turn: int = DEFAULT_MAX_DRAWS_PER_TURN,
        game_ttl_seconds: int = DEFAULT_TTL_SECONDS,
        tool_prefix: str = "",
        allow_model_reveal: bool = True,
        on_draw: Callable[[Receipt], None] | None = None,
    ) -> None:
        self.source: EntropySource = source if source is not None else OsSource()
        self.store: SecretStore = store if store is not None else MemoryStore()
        self.ledger = Ledger(max_draws_per_turn, on_draw=on_draw)
        self.games = SecretGames(self.source, self.store, ttl_seconds=game_ttl_seconds)
        self.dispatcher = Dispatcher(
            self.source,
            self.games,
            prefix=tool_prefix,
            allow_model_reveal=allow_model_reveal,
        )
        self.owner = "o-" + secrets.token_hex(8)

    @property
    def max_draws_per_turn(self) -> int:
        """How many draws one turn may make."""
        return self.ledger.max_draws_per_turn

    def tool_specs(self) -> list[ToolSpec]:
        """The tool definitions to offer the model."""
        return self.dispatcher.specs()

    def begin_turn(self) -> Turn:
        """Start a turn. Draws in one turn share the per-turn cap."""
        return self.ledger.begin_turn()

    def call_tool(
        self, name: str, arguments: Mapping[str, Any] | str | None, *, turn: Turn
    ) -> ToolResult:
        """Run one tool call for this instance's owner."""
        return self.dispatcher.call(name, arguments, turn=turn, owner=self.owner)

    def receipts(self) -> list[Receipt]:
        """Every kept receipt, oldest first."""
        return self.ledger.receipts()

    def __repr__(self) -> str:
        return f"FairRandom(source={self.source!r}, max_draws_per_turn={self.max_draws_per_turn})"

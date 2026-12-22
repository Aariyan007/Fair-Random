"""Receipts for every draw, and the per-turn cap that stops re-rolling."""

from __future__ import annotations

import secrets
import threading
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any

from fair_random.errors import ConfigError, DrawLimitError

__all__ = ["DEFAULT_MAX_DRAWS_PER_TURN", "MAX_KEPT_RECEIPTS", "Ledger", "Receipt", "Turn"]

DEFAULT_MAX_DRAWS_PER_TURN = 8
MAX_KEPT_RECEIPTS = 10_000


@dataclass(frozen=True)
class Receipt:
    """A record of one draw. It never holds a secret that has not been revealed."""

    receipt_id: str
    turn_id: str
    sequence: int
    tool: str
    args: Mapping[str, Any]
    values: tuple[Any, ...]
    source: str
    drawn_at: datetime
    relay_ok: bool | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Ledger:
    """Keeps the most recent receipts (up to 10,000) and hands out turns."""

    def __init__(
        self,
        max_draws_per_turn: int = DEFAULT_MAX_DRAWS_PER_TURN,
        *,
        on_draw: Callable[[Receipt], None] | None = None,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        if (
            isinstance(max_draws_per_turn, bool)
            or not isinstance(max_draws_per_turn, int)
            or max_draws_per_turn < 1
        ):
            raise ConfigError("max_draws_per_turn must be a positive integer")
        self.max_draws_per_turn = max_draws_per_turn
        self._on_draw = on_draw
        self._clock = clock
        self._receipts: deque[Receipt] = deque(maxlen=MAX_KEPT_RECEIPTS)
        self._lock = threading.Lock()

    def begin_turn(self) -> Turn:
        """Start a turn: one create() call, including every tool-call round inside it."""
        return Turn(self, "t-" + secrets.token_hex(4))

    def receipts(self) -> list[Receipt]:
        """A copy of the kept receipts, oldest first."""
        with self._lock:
            return list(self._receipts)

    def now(self) -> datetime:
        return self._clock()

    def _add(self, receipt: Receipt) -> None:
        with self._lock:
            self._receipts.append(receipt)
        if self._on_draw is not None:
            self._on_draw(receipt)

    def _swap(self, old: Receipt, new: Receipt) -> None:
        with self._lock:
            for index, kept in enumerate(self._receipts):
                if kept.receipt_id == old.receipt_id:
                    self._receipts[index] = new
                    return


class Turn:
    """The draws made during one turn."""

    def __init__(self, ledger: Ledger, turn_id: str) -> None:
        self._ledger = ledger
        self.turn_id = turn_id
        self._draws: list[Receipt] = []
        self._lock = threading.Lock()  # threads may share a turn (parallel tool calls)

    @property
    def draws(self) -> list[Receipt]:
        return list(self._draws)

    @property
    def remaining(self) -> int:
        return self._ledger.max_draws_per_turn - len(self._draws)

    def require_capacity(self) -> None:
        """Raise DrawLimitError when this turn has used every allowed draw."""
        if self.remaining <= 0:
            raise DrawLimitError(
                f"draw limit reached ({self._ledger.max_draws_per_turn} per turn); "
                "use the results you already have"
            )

    def record(
        self, tool: str, args: Mapping[str, Any], values: Sequence[Any], source: str
    ) -> Receipt:
        """Record one draw and return its receipt. The cap is checked again under the lock."""
        with self._lock:
            self.require_capacity()
            receipt = Receipt(
                receipt_id="r-" + secrets.token_hex(4),
                turn_id=self.turn_id,
                sequence=len(self._draws) + 1,
                tool=tool,
                args=dict(args),
                values=tuple(values),
                source=source,
                drawn_at=self._ledger.now(),
            )
            self._draws.append(receipt)
        self._ledger._add(receipt)
        return receipt

    def mark_relay(self, ok: bool) -> None:
        """Store the relay check's verdict on every receipt of this turn."""
        with self._lock:
            updated = [replace(receipt, relay_ok=ok) for receipt in self._draws]
            for old, new in zip(self._draws, updated, strict=True):
                self._ledger._swap(old, new)
            self._draws = updated

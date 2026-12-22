"""Tests for the ledger, its receipts and the per-turn draw cap."""

from __future__ import annotations

import contextlib
import re
import threading
from datetime import datetime, timezone

import pytest

from fair_random.core.ledger import MAX_KEPT_RECEIPTS, Ledger, Receipt, Turn
from fair_random.errors import ConfigError, DrawLimitError

NOON = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def test_receipts_record_each_draw_in_order() -> None:
    ledger = Ledger(clock=lambda: NOON)
    turn = ledger.begin_turn()
    first = turn.record("random_int", {"low": 1, "high": 50}, [23], "os")
    second = turn.record("coin_flip", {"count": 1}, ["heads"], "os")
    assert (first.sequence, second.sequence) == (1, 2)
    assert first.turn_id == second.turn_id == turn.turn_id
    assert first.values == (23,)
    assert first.source == "os"
    assert first.drawn_at == NOON
    assert first.relay_ok is None
    assert ledger.receipts() == [first, second]
    assert turn.draws == [first, second]


def test_ids_are_short_and_prefixed() -> None:
    turn = Ledger().begin_turn()
    receipt = turn.record("coin_flip", {}, ["tails"], "os")
    assert re.fullmatch(r"t-[0-9a-f]{8}", turn.turn_id)
    assert re.fullmatch(r"r-[0-9a-f]{8}", receipt.receipt_id)


def test_the_cap_stops_a_turn_from_drawing_again() -> None:
    ledger = Ledger(max_draws_per_turn=2)
    turn = ledger.begin_turn()
    turn.record("coin_flip", {}, ["heads"], "os")
    turn.require_capacity()
    turn.record("coin_flip", {}, ["tails"], "os")
    assert turn.remaining == 0
    with pytest.raises(DrawLimitError, match="use the results you already have"):
        turn.require_capacity()
    with pytest.raises(DrawLimitError):
        turn.record("coin_flip", {}, ["heads"], "os")
    assert len(ledger.receipts()) == 2


def test_each_turn_has_its_own_cap() -> None:
    ledger = Ledger(max_draws_per_turn=1)
    ledger.begin_turn().record("coin_flip", {}, ["heads"], "os")
    assert ledger.begin_turn().remaining == 1


def test_the_default_cap_is_eight() -> None:
    assert Ledger().max_draws_per_turn == 8


@pytest.mark.parametrize("cap", [0, -3, True])
def test_the_cap_must_be_positive(cap: int) -> None:
    with pytest.raises(ConfigError, match="max_draws_per_turn"):
        Ledger(max_draws_per_turn=cap)


def test_on_draw_sees_every_receipt() -> None:
    seen: list[Receipt] = []
    turn = Ledger(on_draw=seen.append).begin_turn()
    receipt = turn.record("roll_dice", {"sides": 6, "count": 1}, [4], "os")
    assert seen == [receipt]


def test_mark_relay_updates_only_this_turn() -> None:
    ledger = Ledger()
    other = ledger.begin_turn().record("coin_flip", {}, ["heads"], "os")
    turn = ledger.begin_turn()
    turn.record("random_int", {}, [5], "os")
    turn.mark_relay(False)
    assert [receipt.relay_ok for receipt in turn.draws] == [False]
    assert [receipt.relay_ok for receipt in ledger.receipts()] == [None, False]
    assert ledger.receipts()[0] == other


def test_receipts_returns_a_copy() -> None:
    ledger = Ledger()
    ledger.begin_turn().record("coin_flip", {}, ["heads"], "os")
    ledger.receipts().clear()
    assert len(ledger.receipts()) == 1


def test_args_are_copied() -> None:
    args = {"count": 1}
    receipt = Ledger().begin_turn().record("coin_flip", args, ["heads"], "os")
    args["count"] = 99
    assert receipt.args == {"count": 1}


def test_only_the_newest_receipts_are_kept() -> None:
    ledger = Ledger(max_draws_per_turn=1)
    for _ in range(MAX_KEPT_RECEIPTS + 5):
        ledger.begin_turn().record("coin_flip", {}, ["heads"], "os")
    assert len(ledger.receipts()) == MAX_KEPT_RECEIPTS


def test_many_threads_at_once() -> None:
    ledger = Ledger(max_draws_per_turn=100)

    def worker() -> None:
        turn = ledger.begin_turn()
        for _ in range(100):
            turn.record("coin_flip", {}, ["heads"], "os")

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(ledger.receipts()) == 800


def test_threads_sharing_one_turn_cannot_pass_the_cap() -> None:
    for _ in range(50):
        turn = Ledger(max_draws_per_turn=2).begin_turn()
        barrier = threading.Barrier(8)

        def worker(turn: Turn = turn, barrier: threading.Barrier = barrier) -> None:
            barrier.wait()
            with contextlib.suppress(DrawLimitError):
                turn.record("coin_flip", {}, ["heads"], "os")

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert len(turn.draws) == 2

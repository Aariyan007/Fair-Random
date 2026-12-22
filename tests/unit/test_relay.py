"""Tests for the relay check."""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any

import pytest

from fair_random.core.ledger import Ledger, Receipt
from fair_random.core.relay import RelayResult, check, correction_note


def receipt(tool: str, values: Sequence[Any], **args: Any) -> Receipt:
    return Ledger().begin_turn().record(tool, args, values, "os")


@pytest.mark.parametrize(
    ("reply", "ok"),
    [
        ("Your number is 23.", True),
        ("**23**", True),
        ("23", True),
        ("Your number is 123.", False),
        ("Your number is 2.3", False),
        ("Your number is 23.5", False),
        ("I picked 37", False),
    ],
)
def test_numbers_must_appear_as_whole_tokens(reply: str, ok: bool) -> None:
    assert check(reply, [receipt("random_int", [23])]).ok is ok


def test_thousands_separators_and_negative_numbers() -> None:
    draws = [receipt("random_int", [1000, -5])]
    assert check("Got 1,000 and -5.", draws).ok
    assert check("Got 1000 and -5", draws).ok
    assert not check("Got 1,000 and 5", draws).ok


def test_lists_without_spaces_and_ranges() -> None:
    assert check("Your numbers: 1,2,3", [receipt("random_int", [1, 2, 3])]).ok
    assert check("From 1-50 I drew 23", [receipt("random_int", [23])]).ok


def test_a_minus_sign_makes_a_different_number() -> None:
    assert not check("It is -5", [receipt("random_int", [5])]).ok


def test_a_number_inside_a_bigger_number_does_not_count() -> None:
    assert not check("about 1,000 people", [receipt("random_int", [1])]).ok
    assert not check("about 1,000.5 units", [receipt("random_int", [1])]).ok
    assert not check("It is 2.3", [receipt("random_int", [3])]).ok


def test_huge_numbers_in_a_reply_are_skipped() -> None:
    assert check("9" * 5_000 + " and 23", [receipt("random_int", [23])]).ok


def test_dice_use_the_number_rules() -> None:
    draws = [receipt("roll_dice", [4, 6])]
    assert check("You rolled 4 and 6", draws).ok
    assert not check("You rolled 4", draws).ok
    assert check("You rolled 4", [receipt("roll_dice", ["4"])]).ok  # a value stored as text


def test_coin_results_ignore_case() -> None:
    draws = [receipt("coin_flip", ["heads", "heads", "tails"])]
    assert check("Heads, heads, then TAILS!", draws).ok
    assert check("Heads twice", draws) == RelayResult(ok=False, missing=("coin_flip result tails",))


def test_picked_items() -> None:
    assert check("The winner is zo\u00cb!", [receipt("pick", ["Zo\u00eb"])]).ok
    assert not check("The winner is Bob", [receipt("pick", ["Ana"])]).ok
    assert not check("Banana", [receipt("pick", ["Ana"])]).ok  # only whole words count


def test_unicode_forms_are_normalised() -> None:
    decomposed = "Zoe\u0308"  # "e" followed by a combining diaeresis
    assert check(f"The winner is {decomposed}", [receipt("pick", ["Zo\u00eb"])]).ok


def test_shuffled_items_must_keep_their_order() -> None:
    draws = [receipt("shuffle", ["Tom", "Ana", "Ben"])]
    assert check("Order: 1. Tom 2. Ana 3. Ben", draws).ok
    assert not check("Order: Ana, Tom, Ben", draws).ok


def test_shuffles_with_repeated_items() -> None:
    draws = [receipt("shuffle", ["a", "b", "a"])]
    assert check("a, b, a", draws).ok
    assert not check("a, b", draws).ok


def test_a_secret_game_needs_its_id() -> None:
    draws = [receipt("start_secret_number", [], game_id="g-7f3a9c1e", low=1, high=100)]
    assert check("Game g-7f3a9c1e has started.", draws).ok
    assert check("Game started.", draws).missing == ("game id g-7f3a9c1e",)


def test_items_that_are_not_text_are_matched_as_json() -> None:
    assert check('picked {"name": "x"}', [receipt("pick", [{"name": "x"}])]).ok


def test_no_draws_is_fine() -> None:
    assert check("anything", []) == RelayResult(ok=True)


def test_other_tools_are_not_checked() -> None:
    assert check("", [receipt("check_guess", [])]).ok


def test_the_correction_note_lists_what_is_missing() -> None:
    note = correction_note(check("I picked 37", [receipt("random_int", [23])]))
    assert "- random_int value 23" in note
    assert "Do not draw again." in note


def test_large_draws_stay_fast() -> None:
    values = list(range(1_000))
    draws = [receipt("random_int", values) for _ in range(8)]
    reply = " ".join(str(value) for value in values)
    start = time.perf_counter()
    assert check(reply, draws).ok
    assert time.perf_counter() - start < 2.0

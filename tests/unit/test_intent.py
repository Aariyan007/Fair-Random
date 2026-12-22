"""Tests for the intent detector."""

from __future__ import annotations

import time

import pytest

from fair_random.core.intent import (
    FORCE_THRESHOLD,
    MAX_CHARS,
    NUDGE_THRESHOLD,
    Intent,
    IntentKind,
    detect,
)


@pytest.mark.parametrize(
    ("message", "kind", "confidence", "params"),
    [
        ("Pick a random number between 1 and 50", "number", 0.95, {"low": 1, "high": 50}),
        ("Flip a coin", "coin", 0.95, {}),
        ("Roll 2d6", "dice", 0.9, {"count": 2, "sides": 6}),
        ("Shuffle these names: Ana, Ben, Tom", "shuffle", 0.9, {}),
        ("Who should go first, Ana or Ben?", "pick", 0.6, {}),
        ("Think of a number and I'll guess it", "secret_game", 0.9, {}),
        ("Pick a good name for my cat", "none", 0.2, {}),
    ],
)
def test_the_examples_in_the_design(
    message: str, kind: IntentKind, confidence: float, params: dict[str, int]
) -> None:
    assert detect(message) == Intent(kind, confidence, params)


def band(confidence: float) -> str:
    if confidence >= FORCE_THRESHOLD:
        return "force"
    if confidence >= NUDGE_THRESHOLD:
        return "nudge"
    return "none"


@pytest.mark.parametrize(
    ("message", "kind", "expected_band"),
    [
        ("heads or tails?", "coin", "force"),
        ("roll a die", "dice", "force"),
        ("Randomly choose one of these: pizza, tacos", "pick", "force"),
        ("Pick a winner from the list", "pick", "force"),
        ("Choose the best restaurant at random", "pick", "force"),
        ("Flip a coin to pick the best option", "coin", "force"),
        ("Who goes first, Ana or Ben? Decide fairly.", "pick", "force"),
        ("Choose one for me, fairly", "pick", "force"),
        ("Let's play a guessing game", "secret_game", "nudge"),
        ("Can you pick up milk on the way home?", "none", "none"),
        ("What is the capital of France?", "none", "none"),
        ("Name the number of planets in the solar system", "none", "none"),
        ("Give me a nice number for the report", "none", "none"),
        ("Which framework is better?", "none", "none"),
        ("", "none", "none"),
    ],
)
def test_kinds_and_bands(message: str, kind: IntentKind, expected_band: str) -> None:
    intent = detect(message)
    assert (intent.kind, band(intent.confidence)) == (kind, expected_band)


@pytest.mark.parametrize(
    ("message", "params"),
    [
        ("Give me a number from one to one hundred", {"low": 1, "high": 100}),
        ("pick a number between twenty-five and 1,000", {"low": 25, "high": 1000}),
        ("random number from -5 to 5", {"low": -5, "high": 5}),
        ("random number 1\u201310", {"low": 1, "high": 10}),
        ("Pick a number between 50 and 1", {}),
        ("roll a d20", {"count": 1, "sides": 20}),
        ("roll 0d6", {}),
    ],
)
def test_params(message: str, params: dict[str, int]) -> None:
    assert detect(message).params == params


def test_only_the_end_of_a_long_message_counts() -> None:
    assert detect("Flip a coin. " + "x" * MAX_CHARS).kind == "none"


@pytest.mark.parametrize(
    "message",
    [
        "pick " * 50_000 + "1" * 5_000 + " d" * 5_000 + "-1" * 2_000,
        "random number " + "1" * 3_980,  # one long run of digits inside the window
        "roll " + "1" * 3_990 + "d",
    ],
)
def test_hostile_messages_stay_fast(message: str) -> None:
    start = time.perf_counter()
    detect(message)
    assert time.perf_counter() - start < 0.1

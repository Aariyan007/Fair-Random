"""A rule-based guess at whether a message asks for randomness. It makes no model calls."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

__all__ = ["FORCE_THRESHOLD", "MAX_CHARS", "NUDGE_THRESHOLD", "Intent", "IntentKind", "detect"]

IntentKind = Literal["number", "coin", "dice", "shuffle", "pick", "secret_game", "none"]

FORCE_THRESHOLD = 0.8
NUDGE_THRESHOLD = 0.4
MAX_CHARS = 4_000


@dataclass(frozen=True)
class Intent:
    """The most likely kind of request, a confidence from 0 to 1, and any parameters found."""

    kind: IntentKind
    confidence: float
    params: dict[str, int] = field(default_factory=dict)


_NUMBER = r"\b(?:numbers?|integers?|digits?)\b(?! of)"
_PICK_VERB = r"\b(?:pick|choose|select|draw)\b"
_RULES: tuple[tuple[IntentKind, re.Pattern[str], float], ...] = (
    ("secret_game", re.compile(r"\bthink of a (?:random |secret )?number\b"), 0.9),
    (
        "secret_game",
        re.compile(r"\b(?:number guessing game|guess (?:the|my|your|a) number)\b"),
        0.9,
    ),
    ("secret_game", re.compile(r"\bguessing game\b"), 0.6),
    ("coin", re.compile(r"\b(?:flip|toss)\b.{0,30}\bcoins?\b"), 0.95),
    ("coin", re.compile(r"\b(?:coin (?:flip|toss)|heads or tails)\b"), 0.95),
    ("dice", re.compile(r"\broll\b.{0,30}(?:\bdice\b|\bdie\b|\b\d*d\d+\b)"), 0.9),
    ("dice", re.compile(r"\b\d*d\d+\b"), 0.5),
    ("shuffle", re.compile(r"\b(?:shuffle|randomi[sz]e (?:the )?order|random order)\b"), 0.9),
    ("number", re.compile(r"\brandom (?:whole )?" + _NUMBER), 0.95),
    (
        "number",
        re.compile(r"\b(?:pick|choose|give me|generate|select|name|draw)\b.{0,30}" + _NUMBER),
        0.85,
    ),
    ("pick", re.compile(_PICK_VERB + r".{0,40}\b(?:winners?|at random|randomly)\b"), 0.9),
    ("pick", re.compile(r"\b(?:randomly|at random)\b.{0,20}" + _PICK_VERB), 0.9),
    (
        "pick",
        re.compile(
            r"\b(?:who|which one|which of)\b.{0,40}"
            r"\b(?:should|goes|go|gets|wins)\b.{0,40}\bor\b"
        ),
        0.6,
    ),
    ("pick", re.compile(r"\b(?:pick|choose|select)\b"), 0.3),
)
# "Pick a good name" asks for judgement, not a draw. Coins, dice and shuffles are always random.
_JUDGEMENT = re.compile(
    r"\b(?:best|good|great|nice|favou?rite|recommend|suggest|ideal|perfect|smart|clever)\b"
)
_JUDGEMENT_KINDS = ("number", "pick")
_RANDOM_WORD = re.compile(r"\b(?:random(?:ly)?|at random|fair(?:ly)?|unbiased|arbitrary)\b")

_ONES = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_TEENS = (
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_UNITS = {word: value for value, word in enumerate(_ONES, start=1)}
_WORDS = {
    "zero": 0,
    **_UNITS,
    **{word: value for value, word in enumerate(_TEENS, start=10)},
    **{word: 10 * value for value, word in enumerate(_TENS, start=2)},
    "hundred": 100,
    "thousand": 1000,
}
_COMPOUND = re.compile(r"\b(" + "|".join(_TENS) + r")[- ](" + "|".join(_UNITS) + r")\b")
_SIMPLE = re.compile(r"\b(" + "|".join(_WORDS) + r")\b")
_MULTIPLY = re.compile(r"\b(\d+) (100|1000)\b")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
# A range starts at the beginning of a number, so a long run of digits is scanned once.
_RANGE = re.compile(r"(?<![\d-])(-?\d+)\s*(?:-|\u2013|\u2014|to|and|through)\s*(-?\d+)")
_DICE = re.compile(r"\b(\d*)d(\d+)\b")


def detect(message: str) -> Intent:
    """Score ``message`` (only its last 4,000 characters) and return the most likely Intent."""
    text = " ".join(message[-MAX_CHARS:].lower().split())
    kind: IntentKind = "none"
    score = 0.0
    for rule_kind, pattern, rule_score in _RULES:
        if rule_score > score and pattern.search(text):
            kind, score = rule_kind, rule_score
    has_random_word = _RANDOM_WORD.search(text) is not None
    if kind == "pick" and has_random_word and score < 0.85:
        score = 0.85
    if kind in _JUDGEMENT_KINDS and not has_random_word and _JUDGEMENT.search(text):
        return Intent("none", 0.2)
    if kind == "pick" and score < NUDGE_THRESHOLD:
        return Intent("none", score)  # a bare "pick" is too weak to count
    return Intent(kind, score, _params(kind, text))


def _params(kind: IntentKind, text: str) -> dict[str, int]:
    if kind == "number":
        match = _RANGE.search(_to_digits(text))
        if match:
            low, high = int(match[1]), int(match[2])
            if low <= high:
                return {"low": low, "high": high}
    if kind == "dice":
        match = _DICE.search(text)
        if match:
            count = int(match[1]) if match[1] else 1
            sides = int(match[2])
            if count >= 1 and sides >= 2:
                return {"count": count, "sides": sides}
    return {}


def _to_digits(text: str) -> str:
    text = _THOUSANDS.sub("", text)
    text = _COMPOUND.sub(lambda m: str(_WORDS[m[1]] + _UNITS[m[2]]), text)
    text = _SIMPLE.sub(lambda m: str(_WORDS[m[1]]), text)
    return _MULTIPLY.sub(lambda m: str(int(m[1]) * int(m[2])), text)

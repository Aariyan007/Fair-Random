"""Checks that the model's reply contains every value drawn for it."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from fair_random.core.ledger import Receipt

__all__ = ["RelayResult", "check", "correction_note"]

# A whole number in text: "1,000" or "1000", maybe negative, not part of "2.5" or "123".
_NUMBER = re.compile(
    r"(?<![\d.])-?(?:\d{1,3}(?:,\d{3})+(?![\d,]|\.\d)|\d+(?!\d|\.\d|,\d{3}(?!\d)))"
)


@dataclass(frozen=True)
class RelayResult:
    """``ok`` is True when every drawn value appears. ``missing`` says which did not."""

    ok: bool
    missing: tuple[str, ...] = ()


def check(reply: str, draws: Sequence[Receipt]) -> RelayResult:
    """Look for each value of ``draws`` in ``reply``."""
    text = unicodedata.normalize("NFC", reply)
    missing: list[str] = []
    for receipt in draws:
        missing.extend(_missing(text, receipt))
    return RelayResult(ok=not missing, missing=tuple(missing))


def correction_note(result: RelayResult) -> str:
    """A note for one retry that lists the exact results the reply must state."""
    lines = "\n".join(f"- {item}" for item in result.missing)
    return (
        "Your reply did not state these drawn results exactly. Rewrite it so it states each "
        "one exactly as drawn. Do not draw again.\n" + lines
    )


def _missing(reply: str, receipt: Receipt) -> list[str]:
    tool, values = receipt.tool, receipt.values
    if tool in ("random_int", "roll_dice"):
        numbers = _numbers_in(reply)
        return [
            f"{tool} value {_text(v)}"
            for v in _unique(values)
            if not _has_number(reply, numbers, v)
        ]
    if tool in ("coin_flip", "pick"):
        label = "coin_flip result" if tool == "coin_flip" else "picked item"
        texts = [_text(v) for v in _unique(values)]
        return [f"{label} {text}" for text in texts if not _has_item(reply, text)]
    if tool == "shuffle":
        order = [_text(v) for v in values]
        return [] if _in_order(reply, order) else ["shuffled order: " + ", ".join(order)]
    if tool == "start_secret_number":
        game_id = str(receipt.args.get("game_id", ""))
        return [] if game_id and game_id in reply else [f"game id {game_id}"]
    return []


def _text(value: object) -> str:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _unique(values: Iterable[object]) -> list[object]:
    seen: dict[str, object] = {}
    for value in values:
        seen.setdefault(_text(value), value)
    return list(seen.values())


def _numbers_in(reply: str) -> set[int]:
    numbers: set[int] = set()
    for token in _NUMBER.findall(reply):
        try:
            numbers.add(int(token.replace(",", "")))
        except ValueError:  # more digits than Python reads from text; no draw is that long
            continue
    return numbers


def _has_number(reply: str, numbers: set[int], value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, int):
        return _has_item(reply, _text(value))
    return value in numbers


def _item_pattern(item: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(item)}(?!\w)", re.IGNORECASE)


def _has_item(reply: str, item: str) -> bool:
    return _item_pattern(item).search(reply) is not None


def _in_order(reply: str, items: Sequence[str]) -> bool:
    position = 0
    for item in items:
        match = _item_pattern(item).search(reply, position)
        if match is None:
            return False
        position = match.end()
    return True

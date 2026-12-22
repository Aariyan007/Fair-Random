"""Tool definitions the model sees, and the dispatcher that runs them."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from fair_random.core import draws
from fair_random.core.commit import Reveal, verify
from fair_random.core.games import SecretGames
from fair_random.core.ledger import Turn
from fair_random.core.sources import EntropySource
from fair_random.errors import ConfigError, FairRandomError

__all__ = ["TOOL_NAMES", "Dispatcher", "ToolResult", "ToolSpec"]

_FINAL = (
    "The result is final: report it exactly as returned, and do not call again "
    "to get a different result."
)
_PREFIX = re.compile(r"[A-Za-z0-9_-]{1,16}")
_MAX_MAGNITUDE = 10**30


@dataclass(frozen=True)
class ToolSpec:
    """A provider-neutral tool definition: a name, a description and a JSON Schema."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    """What a tool returns to the model. ``is_error`` marks a refused call."""

    content: dict[str, Any]
    is_error: bool = False

    def to_json(self) -> str:
        return json.dumps(self.content, ensure_ascii=False, separators=(",", ":"))


def _object(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


_COUNT = {
    "type": "integer",
    "minimum": 1,
    "maximum": draws.MAX_COUNT,
    "description": "How many to draw. Default 1.",
}
_ITEMS = {
    "type": "array",
    "items": {"type": "string"},
    "maxItems": draws.MAX_ITEMS,
    "description": "The items, one per entry.",
}
_GAME_ID = {"type": "string", "description": "The game id from start_secret_number."}

_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        "random_int",
        "Draw random whole numbers from low to high (both included) with a cryptographically "
        "secure generator. Use it whenever the user wants a random, arbitrary or unbiased "
        "number. Never make a number up. " + _FINAL,
        _object(
            {
                "low": {"type": "integer", "description": "Smallest allowed value."},
                "high": {"type": "integer", "description": "Largest allowed value."},
                "count": _COUNT,
            },
            ["low", "high"],
        ),
    ),
    ToolSpec(
        "coin_flip",
        "Flip a fair coin (heads or tails) with a cryptographically secure generator. " + _FINAL,
        _object({"count": _COUNT}, []),
    ),
    ToolSpec(
        "roll_dice",
        "Roll fair dice with a cryptographically secure generator. " + _FINAL,
        _object(
            {
                "sides": {
                    "type": "integer",
                    "minimum": 2,
                    "maximum": draws.MAX_SIDES,
                    "description": "Faces per die. Default 6.",
                },
                "count": _COUNT,
            },
            [],
        ),
    ),
    ToolSpec(
        "shuffle",
        "Put a list in a uniformly random order with a cryptographically secure generator. "
        "Present the items in exactly the returned order. " + _FINAL,
        _object({"items": _ITEMS}, ["items"]),
    ),
    ToolSpec(
        "pick",
        "Choose k items from a list at random, without repeats, with a cryptographically "
        "secure generator. Use it to pick a winner or to choose at random. " + _FINAL,
        _object(
            {
                "items": _ITEMS,
                "k": {"type": "integer", "minimum": 1, "description": "How many. Default 1."},
            },
            ["items"],
        ),
    ),
    ToolSpec(
        "start_secret_number",
        "Start a guessing game. A secret whole number from low to high is drawn and stored "
        "outside this conversation, so you cannot see it. Tell the user the game_id and the "
        "commitment. Use check_guess for every guess.",
        _object(
            {
                "low": {"type": "integer", "description": "Smallest possible secret."},
                "high": {"type": "integer", "description": "Largest possible secret."},
            },
            ["low", "high"],
        ),
    ),
    ToolSpec(
        "check_guess",
        "Check a guess in a guessing game. Returns 'higher' when the secret is higher than "
        "the guess, 'lower' when it is lower, or 'correct'.",
        _object({"game_id": _GAME_ID, "guess": {"type": "integer"}}, ["game_id", "guess"]),
    ),
    ToolSpec(
        "reveal_secret_number",
        "Reveal the secret and its proof (the nonce), which ends the game. Call it only when "
        "the game is solved or the user gives up.",
        _object({"game_id": _GAME_ID}, ["game_id"]),
    ),
    ToolSpec(
        "verify_commitment",
        "Check that a revealed value and nonce match a commitment. Returns valid true or false.",
        _object(
            {
                "commitment": {"type": "string", "description": "The commitment, 64 hex digits."},
                "value": {"type": "integer", "description": "The revealed value."},
                "nonce": {"type": "string", "description": "The revealed nonce, hex."},
                "context": {"type": "object", "description": "The revealed context."},
            },
            ["commitment", "value", "nonce", "context"],
        ),
    ),
)
TOOL_NAMES = tuple(spec.name for spec in _SPECS)

Handler = Callable[[dict[str, Any], Turn, str], dict[str, Any]]


class Dispatcher:
    """Runs fair-random tool calls. Bad arguments become error results, never exceptions."""

    def __init__(
        self,
        source: EntropySource,
        games: SecretGames,
        *,
        prefix: str = "",
        allow_model_reveal: bool = True,
    ) -> None:
        if prefix and not _PREFIX.fullmatch(prefix):
            raise ConfigError(
                "tool_prefix may use letters, digits, '_' and '-', up to 16 characters"
            )
        self.prefix = prefix
        self._source = source
        self._games = games
        self._handlers: dict[str, Handler] = {
            "random_int": self._random_int,
            "coin_flip": self._coin_flip,
            "roll_dice": self._roll_dice,
            "shuffle": self._shuffle,
            "pick": self._pick,
            "start_secret_number": self._start_secret_number,
            "check_guess": self._check_guess,
            "reveal_secret_number": self._reveal_secret_number,
            "verify_commitment": self._verify_commitment,
        }
        if not allow_model_reveal:
            del self._handlers["reveal_secret_number"]

    def specs(self) -> list[ToolSpec]:
        """Fresh copies of the tool definitions to offer the model, with the prefix applied."""
        return [
            replace(spec, name=self.prefix + spec.name, parameters=copy.deepcopy(spec.parameters))
            for spec in _SPECS
            if spec.name in self._handlers
        ]

    def handles(self, name: str) -> bool:
        """True when ``name`` (with the prefix) is one of the offered tools."""
        return self._bare(name) in self._handlers

    def call(
        self,
        name: str,
        arguments: Mapping[str, Any] | str | None,
        *,
        turn: Turn,
        owner: str,
    ) -> ToolResult:
        """Run one tool call. ``arguments`` may be a mapping or a JSON string."""
        handler = self._handlers.get(self._bare(name) or "")
        if handler is None:
            return ToolResult({"error": f"unknown tool {name!r}"}, is_error=True)
        try:
            return ToolResult(handler(_parse_arguments(arguments), turn, owner))
        except FairRandomError as err:
            return ToolResult({"error": str(err)}, is_error=True)

    def _bare(self, name: str) -> str | None:
        return name[len(self.prefix) :] if name.startswith(self.prefix) else None

    def _random_int(self, args: dict[str, Any], turn: Turn, owner: str) -> dict[str, Any]:
        low, high = _as_int(args, "low"), _as_int(args, "high")
        count = _as_int(args, "count", default=1)
        turn.require_capacity()
        values = draws.random_int(self._source, low, high, count)
        receipt = turn.record(
            "random_int", {"low": low, "high": high, "count": count}, values, self._source.name
        )
        return {"values": values, "receipt_id": receipt.receipt_id}

    def _coin_flip(self, args: dict[str, Any], turn: Turn, owner: str) -> dict[str, Any]:
        count = _as_int(args, "count", default=1)
        turn.require_capacity()
        values = draws.coin_flip(self._source, count)
        receipt = turn.record("coin_flip", {"count": count}, values, self._source.name)
        return {"values": values, "receipt_id": receipt.receipt_id}

    def _roll_dice(self, args: dict[str, Any], turn: Turn, owner: str) -> dict[str, Any]:
        sides = _as_int(args, "sides", default=6)
        count = _as_int(args, "count", default=1)
        turn.require_capacity()
        values = draws.roll_dice(self._source, sides, count)
        receipt = turn.record(
            "roll_dice", {"sides": sides, "count": count}, values, self._source.name
        )
        result: dict[str, Any] = {"values": values, "receipt_id": receipt.receipt_id}
        if count > 1:
            result["total"] = sum(values)
        return result

    def _shuffle(self, args: dict[str, Any], turn: Turn, owner: str) -> dict[str, Any]:
        items = _as_items(args)
        turn.require_capacity()
        shuffled = draws.shuffle(self._source, items)
        receipt = turn.record("shuffle", {"items": items}, shuffled, self._source.name)
        return {"items": shuffled, "receipt_id": receipt.receipt_id}

    def _pick(self, args: dict[str, Any], turn: Turn, owner: str) -> dict[str, Any]:
        items = _as_items(args)
        k = _as_int(args, "k", default=1)
        turn.require_capacity()
        picked = draws.pick(self._source, items, k)
        receipt = turn.record("pick", {"items": items, "k": k}, picked, self._source.name)
        return {"picked": picked, "receipt_id": receipt.receipt_id}

    def _start_secret_number(self, args: dict[str, Any], turn: Turn, owner: str) -> dict[str, Any]:
        low, high = _as_int(args, "low"), _as_int(args, "high")
        turn.require_capacity()
        game = self._games.start(owner, low, high)
        receipt = turn.record(
            "start_secret_number",
            {"low": low, "high": high, "game_id": game.game_id},
            (),
            self._source.name,
        )
        return {
            "game_id": game.game_id,
            "low": low,
            "high": high,
            "commitment": game.commitment.digest_hex,
            "scheme": game.commitment.scheme,
            "receipt_id": receipt.receipt_id,
            "note": "The secret is stored outside this conversation and you cannot see it. "
            "Tell the user the game_id and the commitment.",
        }

    def _check_guess(self, args: dict[str, Any], turn: Turn, owner: str) -> dict[str, Any]:
        result = self._games.check_guess(owner, _as_str(args, "game_id"), _as_int(args, "guess"))
        return {"game_id": result.game_id, "result": result.result, "guesses": result.guesses}

    def _reveal_secret_number(self, args: dict[str, Any], turn: Turn, owner: str) -> dict[str, Any]:
        game_id = _as_str(args, "game_id")
        reveal, commitment = self._games.reveal(owner, game_id)
        return {
            "game_id": game_id,
            "value": reveal.value,
            "nonce": reveal.nonce_hex,
            "context": dict(reveal.context),
            "commitment": commitment.digest_hex,
            "scheme": commitment.scheme,
            "how_to_verify": "SHA-256 of the scheme text, the nonce bytes and the canonical "
            "JSON of {context, value} equals the commitment.",
        }

    def _verify_commitment(self, args: dict[str, Any], turn: Turn, owner: str) -> dict[str, Any]:
        context = args.get("context", {})
        if not isinstance(context, dict):
            raise ConfigError("context must be a JSON object")
        reveal = Reveal(value=args.get("value"), nonce_hex=_as_str(args, "nonce"), context=context)
        return {"valid": verify(_as_str(args, "commitment"), reveal)}


def _parse_arguments(arguments: Mapping[str, Any] | str | None) -> dict[str, Any]:
    if arguments is None:
        return {}
    parsed: object
    if isinstance(arguments, str):
        if not arguments.strip():
            return {}
        parsed = _load_json(arguments, "arguments")
    elif isinstance(arguments, Mapping):
        parsed = dict(arguments)
    else:
        raise ConfigError("arguments must be a JSON object")
    if not isinstance(parsed, dict):
        raise ConfigError("arguments must be a JSON object")
    return parsed


def _load_json(text: str, what: str) -> object:
    try:
        parsed: object = json.loads(text)
    except (ValueError, RecursionError) as err:  # JSONDecodeError is a ValueError
        raise ConfigError(f"{what} are not valid JSON") from err
    return parsed


def _as_int(args: Mapping[str, Any], key: str, default: int | None = None) -> int:
    value = args.get(key)
    if value is None:
        if default is None:
            raise ConfigError(f"missing required argument {key!r}")
        return default
    if isinstance(value, bool):
        raise ConfigError(f"{key} must be an integer, got {value!r}")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int):
        # Bigger numbers cannot even be printed in an error message (Python's 4,300-digit limit).
        if abs(value) >= _MAX_MAGNITUDE:
            raise ConfigError(f"{key} is too large: use at most 30 digits")
        return value
    if isinstance(value, str) and re.fullmatch(r"\s*[-+]?\d{1,30}\s*", value):
        return int(value)
    raise ConfigError(f"{key} must be an integer, got {value!r}")


def _as_str(args: Mapping[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"missing required text argument {key!r}")
    return value.strip()


def _as_items(args: Mapping[str, Any]) -> list[str]:
    value = args.get("items")
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            value = _load_json(text, "items")
        else:
            value = [part.strip() for part in text.split(",") if part.strip()]
    if not isinstance(value, list):
        raise ConfigError("items must be a list of text")
    if any(item is None or isinstance(item, dict | list) for item in value):
        raise ConfigError("items must be text or numbers, not lists, objects or null")
    return [item if isinstance(item, str) else json.dumps(item) for item in value]

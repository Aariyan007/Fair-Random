"""Tests for the tool definitions and the dispatcher."""

from __future__ import annotations

import json
from typing import Any

import pytest

from fair_random.core.games import SecretGames
from fair_random.core.ledger import Ledger, Turn
from fair_random.core.sources import EntropySource, SeededSource
from fair_random.core.store import MemoryStore
from fair_random.core.tools import TOOL_NAMES, Dispatcher, ToolResult
from fair_random.errors import ConfigError
from tests.helpers import FixedSource

OWNER = "o-test"


def make_dispatcher(source: EntropySource, **options: Any) -> Dispatcher:
    return Dispatcher(source, SecretGames(source, MemoryStore()), **options)


@pytest.fixture
def dispatcher(seeded: SeededSource) -> Dispatcher:
    return make_dispatcher(seeded)


@pytest.fixture
def turn() -> Turn:
    return Ledger().begin_turn()


def call(dispatcher: Dispatcher, turn: Turn, name: str, arguments: Any) -> ToolResult:
    return dispatcher.call(name, arguments, turn=turn, owner=OWNER)


def test_tool_names() -> None:
    assert TOOL_NAMES == (
        "random_int",
        "coin_flip",
        "roll_dice",
        "shuffle",
        "pick",
        "start_secret_number",
        "check_guess",
        "reveal_secret_number",
        "verify_commitment",
    )


def test_specs_are_json_schema_objects(dispatcher: Dispatcher) -> None:
    for spec in dispatcher.specs():
        schema = spec.parameters
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) <= set(schema["properties"])
        assert spec.description
        json.dumps(schema)


def test_specs_are_fresh_copies(dispatcher: Dispatcher) -> None:
    dispatcher.specs()[0].parameters["properties"].clear()
    assert dispatcher.specs()[0].parameters["properties"]


def test_draw_tools_tell_the_model_the_result_is_final(dispatcher: Dispatcher) -> None:
    descriptions = {spec.name: spec.description for spec in dispatcher.specs()}
    for name in ("random_int", "coin_flip", "roll_dice", "shuffle", "pick"):
        assert "do not call again" in descriptions[name]


def test_random_int(dispatcher: Dispatcher, turn: Turn) -> None:
    result = call(dispatcher, turn, "random_int", {"low": 1, "high": 50, "count": 3})
    assert not result.is_error
    assert len(result.content["values"]) == 3
    assert all(1 <= value <= 50 for value in result.content["values"])
    assert result.content["receipt_id"] == turn.draws[0].receipt_id
    assert turn.draws[0].args == {"low": 1, "high": 50, "count": 3}
    assert turn.draws[0].source == "seeded"


def test_arguments_may_be_a_json_string(dispatcher: Dispatcher, turn: Turn) -> None:
    result = call(dispatcher, turn, "random_int", '{"low": "1", "high": 50.0}')
    assert not result.is_error
    assert 1 <= result.content["values"][0] <= 50


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"low": 9, "high": 1}, "must not be greater"),
        ({"high": 3}, "missing required argument 'low'"),
        ({"low": True, "high": 3}, "low must be an integer"),
        ({"low": 1.5, "high": 3}, "low must be an integer"),
        ({"low": "one", "high": 3}, "low must be an integer"),
        ({"low": 1, "high": 3, "count": 0}, "count must be from 1"),
        ("{not json", "not valid JSON"),
        ("[1, 2]", "must be a JSON object"),
        ('{"low": 1, "high": ' + "9" * 5_000 + "}", "not valid JSON"),
    ],
)
def test_bad_arguments_become_error_results(
    dispatcher: Dispatcher, turn: Turn, arguments: Any, message: str
) -> None:
    result = call(dispatcher, turn, "random_int", arguments)
    assert result.is_error
    assert message in result.content["error"]
    assert turn.draws == []  # a refused call uses none of the turn's draws


def test_deeply_nested_json_becomes_an_error_result(dispatcher: Dispatcher, turn: Turn) -> None:
    # Python 3.10 to 3.13 hit RecursionError while parsing this. 3.14 parses it, and then
    # finds a list where an object belongs. Either way the call must end as an error result.
    assert call(dispatcher, turn, "random_int", "[" * 100_000 + "]" * 100_000).is_error


def test_unknown_tools_become_error_results(dispatcher: Dispatcher, turn: Turn) -> None:
    result = call(dispatcher, turn, "delete_everything", {})
    assert result.is_error
    assert "unknown tool" in result.content["error"]


@pytest.mark.parametrize("arguments", [None, "", "  ", {}])
def test_coin_flip_with_no_arguments(dispatcher: Dispatcher, turn: Turn, arguments: Any) -> None:
    result = call(dispatcher, turn, "coin_flip", arguments)
    assert result.content["values"] in (["heads"], ["tails"])


def test_several_dice_come_with_a_total(dispatcher: Dispatcher, turn: Turn) -> None:
    assert "total" not in call(dispatcher, turn, "roll_dice", {}).content
    result = call(dispatcher, turn, "roll_dice", {"sides": 20, "count": 3})
    assert result.content["total"] == sum(result.content["values"])


@pytest.mark.parametrize("items", [["Ana", "Ben", "Tom"], "Ana, Ben, Tom", '["Ana","Ben","Tom"]'])
def test_shuffle_accepts_a_list_or_text(dispatcher: Dispatcher, turn: Turn, items: Any) -> None:
    result = call(dispatcher, turn, "shuffle", {"items": items})
    assert sorted(result.content["items"]) == ["Ana", "Ben", "Tom"]


def test_pick(dispatcher: Dispatcher, turn: Turn) -> None:
    picked = call(dispatcher, turn, "pick", {"items": ["a", "b", "c"], "k": 2}).content["picked"]
    assert len(picked) == 2
    assert len(set(picked)) == 2


def test_numbers_in_items_become_text(dispatcher: Dispatcher, turn: Turn) -> None:
    result = call(dispatcher, turn, "shuffle", {"items": [1, 2.5, True]})
    assert sorted(result.content["items"]) == ["1", "2.5", "true"]


@pytest.mark.parametrize("items", [5, None, [["nested"]], [{"a": 1}], [None], "[1,", []])
def test_bad_items_become_error_results(dispatcher: Dispatcher, turn: Turn, items: Any) -> None:
    assert call(dispatcher, turn, "pick", {"items": items}).is_error


def test_the_draw_cap_becomes_an_error_result(seeded: SeededSource) -> None:
    dispatcher = make_dispatcher(seeded)
    turn = Ledger(max_draws_per_turn=2).begin_turn()
    call(dispatcher, turn, "coin_flip", {})
    call(dispatcher, turn, "coin_flip", {})
    result = call(dispatcher, turn, "coin_flip", {})
    assert result.is_error
    assert "draw limit reached" in result.content["error"]
    assert len(turn.draws) == 2


def test_the_secret_stays_hidden_until_reveal(turn: Turn) -> None:
    dispatcher = make_dispatcher(FixedSource(41))
    low = 10**12  # a secret this long cannot turn up in a hex digest by chance
    secret = low + 41
    started = call(dispatcher, turn, "start_secret_number", {"low": low, "high": low + 99})
    game_id = started.content["game_id"]
    hint = call(dispatcher, turn, "check_guess", {"game_id": game_id, "guess": low})
    assert hint.content == {"game_id": game_id, "result": "higher", "guesses": 1}
    seen_before_reveal = started.to_json() + hint.to_json() + repr(turn.draws)
    assert str(secret) not in seen_before_reveal
    assert turn.draws[0].values == ()

    correct = call(dispatcher, turn, "check_guess", {"game_id": game_id, "guess": secret})
    assert correct.content["result"] == "correct"
    revealed = call(dispatcher, turn, "reveal_secret_number", {"game_id": game_id})
    assert revealed.content["value"] == secret
    assert revealed.content["nonce"] not in seen_before_reveal
    proof = {key: revealed.content[key] for key in ("commitment", "value", "nonce", "context")}
    assert call(dispatcher, turn, "verify_commitment", proof).content == {"valid": True}
    proof["value"] = secret + 1
    assert call(dispatcher, turn, "verify_commitment", proof).content == {"valid": False}


def test_only_the_owner_can_use_a_game(dispatcher: Dispatcher, turn: Turn) -> None:
    started = dispatcher.call(
        "start_secret_number", {"low": 1, "high": 10}, turn=turn, owner="alice"
    )
    arguments = {"game_id": started.content["game_id"], "guess": 5}
    stranger = dispatcher.call("check_guess", arguments, turn=turn, owner="mallory")
    assert stranger.is_error
    assert "no open game" in stranger.content["error"]


@pytest.mark.parametrize(
    "arguments",
    [{"game_id": "g-00000000", "guess": 5}, {"guess": 5}, {"game_id": " ", "guess": 5}],
)
def test_bad_game_ids_become_error_results(
    dispatcher: Dispatcher, turn: Turn, arguments: dict[str, Any]
) -> None:
    assert call(dispatcher, turn, "check_guess", arguments).is_error


def test_verify_commitment_needs_an_object_context(dispatcher: Dispatcher, turn: Turn) -> None:
    arguments = {"commitment": "ab" * 32, "value": 1, "nonce": "00", "context": []}
    assert call(dispatcher, turn, "verify_commitment", arguments).is_error


def test_prefix_and_no_model_reveal(seeded: SeededSource, turn: Turn) -> None:
    dispatcher = make_dispatcher(seeded, prefix="fr_", allow_model_reveal=False)
    names = [spec.name for spec in dispatcher.specs()]
    assert "fr_random_int" in names
    assert "fr_reveal_secret_number" not in names
    assert len(names) == len(TOOL_NAMES) - 1
    assert dispatcher.handles("fr_coin_flip")
    assert not dispatcher.handles("coin_flip")
    assert not call(dispatcher, turn, "fr_coin_flip", {}).is_error
    assert call(dispatcher, turn, "fr_reveal_secret_number", {"game_id": "g-1"}).is_error


@pytest.mark.parametrize("prefix", ["bad prefix", "x" * 17, "fr."])
def test_bad_prefixes_are_refused(seeded: SeededSource, prefix: str) -> None:
    with pytest.raises(ConfigError, match="tool_prefix"):
        make_dispatcher(seeded, prefix=prefix)


def test_to_json_is_compact_and_keeps_unicode() -> None:
    assert ToolResult({"items": ["Zo\u00eb"]}).to_json() == '{"items":["Zo\u00eb"]}'


@pytest.mark.parametrize(
    "big", [10**5000, -(10**5000), 1e300], ids=["huge", "huge-negative", "huge-float"]
)
def test_huge_integers_in_a_mapping_become_error_results(
    dispatcher: Dispatcher, turn: Turn, big: Any
) -> None:
    for name, args in [
        ("random_int", {"low": big, "high": 0}),
        ("random_int", {"low": big, "high": big}),
        ("start_secret_number", {"low": big, "high": 0}),
    ]:
        result = call(dispatcher, turn, name, args)
        assert result.is_error
        assert "too large" in result.content["error"]
        result.to_json()


@pytest.mark.parametrize("arguments", [[1, 2], 5, b"{}", 2.5])
def test_arguments_that_are_not_an_object_become_error_results(
    dispatcher: Dispatcher, turn: Turn, arguments: Any
) -> None:
    result = call(dispatcher, turn, "random_int", arguments)
    assert result.is_error
    assert "must be a JSON object" in result.content["error"]

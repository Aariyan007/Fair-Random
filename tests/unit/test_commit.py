"""Tests for commit-reveal."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fair_random.core.commit import (
    NONCE_BYTES,
    SCHEME,
    Commitment,
    JSONValue,
    Reveal,
    canonical_payload,
    commit,
    digest,
    verify,
)
from fair_random.core.sources import SeededSource
from fair_random.errors import ConfigError

VECTORS = Path(__file__).parent.parent / "vectors" / "commit.json"


def _extend(children: st.SearchStrategy[JSONValue]) -> st.SearchStrategy[JSONValue]:
    keys = st.text(max_size=8)
    return st.lists(children, max_size=4) | st.dictionaries(keys, children, max_size=4)


JSON_VALUES: st.SearchStrategy[JSONValue] = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=20), _extend, max_leaves=12
)


def test_round_trip(seeded: SeededSource) -> None:
    commitment, reveal = commit(seeded, 42, {"game_id": "g-1"})
    assert verify(commitment, reveal)
    assert reveal.verify(commitment)
    assert commitment.scheme == SCHEME
    assert len(bytes.fromhex(reveal.nonce_hex)) == NONCE_BYTES


@given(
    value=JSON_VALUES,
    context=st.dictionaries(st.text(max_size=8), JSON_VALUES, max_size=3),
    seed=st.binary(max_size=8),
)
def test_any_json_value_round_trips(
    value: JSONValue, context: dict[str, JSONValue], seed: bytes
) -> None:
    commitment, reveal = commit(SeededSource(seed, insecure=True), value, context)
    assert verify(commitment, reveal)


def test_the_digest_may_be_given_as_text_in_any_case(seeded: SeededSource) -> None:
    commitment, reveal = commit(seeded, 7, {})
    assert verify(commitment.digest_hex, reveal)
    assert verify(" " + commitment.digest_hex.upper() + "\n", reveal)


@pytest.mark.parametrize(
    "change",
    [{"value": 43}, {"context": {"game_id": "g-2"}}, {"nonce_hex": "00" * NONCE_BYTES}],
)
def test_any_change_breaks_the_proof(seeded: SeededSource, change: dict[str, Any]) -> None:
    commitment, reveal = commit(seeded, 42, {"game_id": "g-1"})
    assert not verify(commitment, replace(reveal, **change))


def test_malformed_reveals_return_false(seeded: SeededSource) -> None:
    commitment, reveal = commit(seeded, 42, {})
    nonce = reveal.nonce_hex
    assert not verify(commitment, replace(reveal, nonce_hex="zz"))
    assert not verify(commitment, replace(reveal, nonce_hex=nonce[:-2]))  # 31 bytes
    a_float: Any = 1.5  # floats are not allowed in commitments
    assert not verify(commitment, Reveal(value=a_float, nonce_hex=nonce))
    assert not verify(commitment, Reveal(value=42, nonce_hex=nonce, context={"x": a_float}))


def test_malformed_commitments_return_false(seeded: SeededSource) -> None:
    commitment, reveal = commit(seeded, 42, {})
    assert not verify("not hex", reveal)
    assert not verify(commitment.digest_hex[:-2], reveal)
    assert not verify("\u00e9" * 64, reveal)
    assert not verify(Commitment(commitment.digest_hex, scheme="other/v9"), reveal)


def test_deeply_nested_values_return_false(seeded: SeededSource) -> None:
    commitment, reveal = commit(seeded, 1, {})
    deep: JSONValue = []
    for _ in range(100_000):
        deep = [deep]
    assert not verify(commitment, Reveal(value=deep, nonce_hex=reveal.nonce_hex))


def test_canonical_payload_is_sorted_and_compact() -> None:
    payload = canonical_payload(1, {"b": 1, "a": "\u00e9"})
    assert payload == '{"context":{"a":"\u00e9","b":1},"value":1}'.encode()


@pytest.mark.parametrize("value", [1.5, [1, 2.0], {"x": float("nan")}])
def test_floats_are_refused(value: Any) -> None:
    with pytest.raises(ConfigError, match="floats"):
        canonical_payload(value, {})


def test_lone_surrogates_are_refused() -> None:
    with pytest.raises(ConfigError, match="valid Unicode"):
        canonical_payload("\ud800", {})


def load_vectors() -> list[dict[str, Any]]:
    data = json.loads(VECTORS.read_text(encoding="utf-8"))
    assert data["scheme"] == SCHEME
    vectors: list[dict[str, Any]] = data["vectors"]
    return vectors


@pytest.mark.parametrize("vector", load_vectors(), ids=lambda vector: vector["name"])
def test_vectors(vector: dict[str, Any]) -> None:
    value, context = vector["value"], vector["context"]
    assert canonical_payload(value, context) == vector["payload"].encode("utf-8")
    assert digest(bytes.fromhex(vector["nonce"]), value, context) == vector["commitment"]
    assert verify(vector["commitment"], Reveal(value, vector["nonce"], context))

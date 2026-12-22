"""Commit-reveal: publish a hash of a secret first, reveal the secret later."""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TypeAlias

from fair_random.core.sources import EntropySource
from fair_random.errors import ConfigError

__all__ = [
    "NONCE_BYTES",
    "SCHEME",
    "Commitment",
    "JSONValue",
    "Reveal",
    "canonical_payload",
    "commit",
    "digest",
    "verify",
]

SCHEME = "fair-random/commit/v1"
NONCE_BYTES = 32
_HEX = frozenset("0123456789abcdef")

JSONValue: TypeAlias = "str | int | bool | list[JSONValue] | dict[str, JSONValue] | None"


@dataclass(frozen=True)
class Commitment:
    """The public half: a SHA-256 digest of the nonce, the value and the context."""

    digest_hex: str
    scheme: str = SCHEME


@dataclass(frozen=True)
class Reveal:
    """The private half. Publish it at the end so anyone can check the commitment."""

    value: JSONValue
    nonce_hex: str
    context: Mapping[str, JSONValue] = field(default_factory=dict)

    def verify(self, commitment: Commitment | str) -> bool:
        """True when this reveal opens ``commitment``."""
        return verify(commitment, self)


def canonical_payload(value: JSONValue, context: Mapping[str, JSONValue]) -> bytes:
    """The exact bytes that get hashed: sorted keys, no spaces, UTF-8, no floats."""
    _reject_floats(value)
    _reject_floats(dict(context))
    text = json.dumps(
        {"context": dict(context), "value": value},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError as err:
        raise ConfigError("text in a commitment must be valid Unicode") from err


def digest(nonce: bytes, value: JSONValue, context: Mapping[str, JSONValue]) -> str:
    """SHA-256 of the scheme tag, the nonce and the canonical payload, as lowercase hex."""
    h = hashlib.sha256()
    h.update(SCHEME.encode("ascii"))
    h.update(nonce)
    h.update(canonical_payload(value, context))
    return h.hexdigest()


def commit(
    source: EntropySource, value: JSONValue, context: Mapping[str, JSONValue]
) -> tuple[Commitment, Reveal]:
    """Commit to ``value``. Publish the Commitment now and keep the Reveal secret."""
    nonce = source.token_bytes(NONCE_BYTES)
    commitment = Commitment(digest(nonce, value, context))
    return commitment, Reveal(value=value, nonce_hex=nonce.hex(), context=dict(context))


def verify(commitment: Commitment | str, reveal: Reveal) -> bool:
    """True when ``reveal`` opens ``commitment``. Malformed input returns False."""
    if isinstance(commitment, Commitment):
        if commitment.scheme != SCHEME:
            return False
        expected = commitment.digest_hex
    else:
        expected = commitment
    expected = expected.strip().lower()
    if len(expected) != 64 or not set(expected) <= _HEX:
        return False
    try:
        nonce = bytes.fromhex(reveal.nonce_hex)
    except (TypeError, ValueError):
        return False
    if len(nonce) != NONCE_BYTES:
        return False
    try:
        actual = digest(nonce, reveal.value, reveal.context)
    except (TypeError, ValueError, RecursionError):  # ConfigError is a ValueError
        return False
    return hmac.compare_digest(actual, expected)


def _reject_floats(value: object) -> None:
    if isinstance(value, float):
        raise ConfigError("floats are not allowed in commitments: languages print them differently")
    if isinstance(value, dict):
        for item in value.values():
            _reject_floats(item)
    elif isinstance(value, list | tuple):
        for item in value:
            _reject_floats(item)

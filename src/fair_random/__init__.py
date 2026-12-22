"""fair-random: a cryptographically secure generator picks, and the model relays."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

from fair_random._api import FairRandom
from fair_random.core.commit import Commitment, Reveal
from fair_random.core.commit import verify as verify_commitment
from fair_random.core.intent import Intent
from fair_random.core.intent import detect as detect_intent
from fair_random.core.ledger import Receipt, Turn
from fair_random.core.relay import RelayResult
from fair_random.core.relay import check as check_relay
from fair_random.core.sources import EntropySource, OsSource, SeededSource
from fair_random.core.store import MemoryStore, SecretStore
from fair_random.core.tools import ToolResult, ToolSpec
from fair_random.errors import ConfigError, DrawLimitError, FairRandomError, GameNotFoundError

try:
    __version__ = version("fair-random")
except PackageNotFoundError:  # pragma: no cover - a source tree that is not installed
    __version__ = "0.0.0+unknown"

__all__ = [
    "Commitment",
    "ConfigError",
    "DrawLimitError",
    "EntropySource",
    "FairRandom",
    "FairRandomError",
    "GameNotFoundError",
    "Intent",
    "MemoryStore",
    "OsSource",
    "Receipt",
    "RelayResult",
    "Reveal",
    "SecretStore",
    "SeededSource",
    "ToolResult",
    "ToolSpec",
    "Turn",
    "__version__",
    "check_relay",
    "detect_intent",
    "verify_commitment",
]

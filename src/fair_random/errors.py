"""Errors raised by fair-random."""

from __future__ import annotations

__all__ = ["ConfigError", "DrawLimitError", "FairRandomError", "GameNotFoundError"]


class FairRandomError(Exception):
    """Base class for every fair-random error."""


class ConfigError(FairRandomError, ValueError):
    """A setting or an argument is invalid."""


class DrawLimitError(FairRandomError):
    """The per-turn draw cap was reached."""


class GameNotFoundError(FairRandomError, LookupError):
    """No open secret game has this id for this owner. It may have expired."""

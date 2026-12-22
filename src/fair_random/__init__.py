"""fair-random: a cryptographically secure generator picks, and the model relays."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("fair-random")
except PackageNotFoundError:  # pragma: no cover - a source tree that is not installed
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]

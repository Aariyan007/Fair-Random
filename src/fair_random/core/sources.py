"""Where randomness comes from."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Protocol, runtime_checkable

from fair_random.errors import ConfigError

__all__ = ["EntropySource", "OsSource", "SeededSource"]


@runtime_checkable
class EntropySource(Protocol):
    """Uniform random integers and bytes. ``name`` is recorded on every receipt."""

    name: str

    def randbelow(self, n: int) -> int:
        """Return a uniform integer in [0, n). ``n`` must be positive."""
        ...

    def token_bytes(self, n: int) -> bytes:
        """Return ``n`` random bytes."""
        ...


class OsSource:
    """The operating system's CSPRNG, through the ``secrets`` module. The default."""

    name = "os"

    def randbelow(self, n: int) -> int:
        _check_positive(n)
        return secrets.randbelow(n)

    def token_bytes(self, n: int) -> bytes:
        _check_not_negative(n)
        return secrets.token_bytes(n)

    def __repr__(self) -> str:
        return "OsSource()"


class SeededSource:
    """A predictable HMAC-SHA256 stream for tests. Never use it for real draws."""

    name = "seeded"

    def __init__(self, seed: bytes | str, *, insecure: bool = False) -> None:
        if not insecure:
            raise ConfigError("SeededSource is predictable. Pass insecure=True, and only in tests.")
        self._key = seed.encode("utf-8") if isinstance(seed, str) else bytes(seed)
        self._counter = 0
        self._buffer = b""

    def token_bytes(self, n: int) -> bytes:
        _check_not_negative(n)
        while len(self._buffer) < n:
            block = hmac.new(self._key, self._counter.to_bytes(8, "big"), hashlib.sha256)
            self._buffer += block.digest()
            self._counter += 1
        out, self._buffer = self._buffer[:n], self._buffer[n:]
        return out

    def randbelow(self, n: int) -> int:
        _check_positive(n)
        bits = (n - 1).bit_length()
        mask = (1 << bits) - 1
        size = (bits + 7) // 8
        while True:  # rejection sampling, so there is no modulo bias
            candidate = int.from_bytes(self.token_bytes(size), "big") & mask
            if candidate < n:
                return candidate

    def __repr__(self) -> str:
        return "SeededSource(seed=<hidden>)"


def _check_positive(n: int) -> None:
    if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
        raise ValueError(f"n must be a positive integer, got {n!r}")


def _check_not_negative(n: int) -> None:
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError(f"n must be a non-negative integer, got {n!r}")

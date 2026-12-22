"""Test doubles shared by several test modules."""

from __future__ import annotations


class FakeClock:
    """A clock that moves only when a test moves it."""

    def __init__(self, start: float = 1_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


class FixedSource:
    """Always draws ``value``, for tests that need to know the secret in advance."""

    name = "fixed"

    def __init__(self, value: int) -> None:
        self.value = value
        self._counter = 0

    def randbelow(self, n: int) -> int:
        if not 0 <= self.value < n:
            raise ValueError(f"FixedSource value {self.value} is not below {n}")
        return self.value

    def token_bytes(self, n: int) -> bytes:
        self._counter += 1  # distinct bytes each call, so game ids never collide
        return self._counter.to_bytes(n, "big")

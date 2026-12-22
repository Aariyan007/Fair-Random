"""Shared fixtures."""

from __future__ import annotations

import pytest

from fair_random.core.sources import SeededSource


@pytest.fixture
def seeded() -> SeededSource:
    """A predictable source, so every test result repeats exactly."""
    return SeededSource("test-seed", insecure=True)

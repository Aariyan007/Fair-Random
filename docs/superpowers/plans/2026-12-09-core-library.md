# fair-random Core Library Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and test the `fair_random` core library: secure draws, commit-reveal secret games, receipts with a per-turn draw cap, the intent detector, the relay check and the nine-tool dispatcher, behind one `FairRandom` class.

**Architecture:** Small standard-library modules under `src/fair_random/core/`, one job each, with no runtime dependencies. Every random value comes from an `EntropySource`: the OS CSPRNG by default, or a seeded HMAC stream in tests. The `Dispatcher` turns a model's tool call into a draw, records a receipt in the `Ledger`, and keeps secret numbers in a `SecretStore`, so only commitments ever reach the model. `FairRandom` wires the parts together for the SDK adapters and the MCP server that later plans add.

**Tech Stack:** Python 3.10 to 3.15 with the standard library only at runtime. Development uses uv, hatchling, pytest, Hypothesis, pytest-cov, mypy (strict) and ruff, with GitHub Actions for CI.

**Spec:** `docs/architecture.md` (sections 1, 4, 5.1 to 5.5, 5.7 to 5.9, 6.6, 7, 10, 11 and 12) and `docs/flows.md` (sections 3, 4, 7, 8 and 10). Read both before you start.

This is plan 1 of 3 for milestone 1. Plan 2 adds the OpenAI and Anthropic adapters (`wrap()`), and plan 3 adds the bench. The MCP server and the PyPI release are later milestones.

## Scope and decisions

This plan builds everything under `src/fair_random/` except `wrap()`, the adapters, public draws and the MCP server. Where it departs from the spec, the reason is below, and Task 9 updates the docs to match.

1. **Python 3.10 is the floor, and CI tests 3.10 to 3.15.** This settles open question 3 in `docs/architecture.md` section 14: 3.10 is the MCP SDK's minimum. Python 3.15.0 was released in October 2026, so the spec's "3.10 to 3.14" becomes "3.10 to 3.15".
2. **Two modules that section 4's layout lacks.** `core/games.py` holds `SecretGames`, the service that starts games, checks guesses and reveals secrets, so `core/store.py` stays plain storage. `_api.py` holds the `FairRandom` class, so `__init__.py` only re-exports names.
3. **`Commitment` holds only `digest_hex` and `scheme`.** The game id and the range go in the commitment's context, which the `Reveal` carries. The section 5.9 diagram showed `game_id` and `context` on `Commitment` as well.
4. **A game has two states: active, then solved after the right guess.** Revealing deletes the game, so there is no "revealed" state to store.
5. **Every update restarts a game's 24-hour clock, and a full store refuses new games.** A game expires 24 hours after its last guess, not its first. When 10,000 games are open, `start` fails with "try again later". Evicting an open game instead would destroy a game someone is playing.
6. **The intent detector reads only number ranges and dice from the message.** Items to shuffle or pick come from the model's tool call, because pulling names out of free text is unreliable. The "three items" and "two items" parameters in `docs/flows.md` section 7 go away.
7. **The tools turn shuffle and pick items into text.** Numbers become their JSON text (`1` becomes `"1"`). Nested lists, objects and `null` are refused. The relay check then compares plain text.
8. **`Receipt.values` is a tuple,** so a receipt cannot change after it is recorded.
9. **Left to later plans:** `wrap()`, the adapters, the system note that nudges tool use, the `on_relay_mismatch` and `inject` settings, `RelayMismatchError`, `BeaconError`, the HTTP leak test from spec section 11 (it needs the adapters), public draws (`public.py`, `derive.py`, `beacon.py`), the MCP server, the bench, the Docker image and PyPI publishing.

## Global Constraints

- Python: `requires-python = ">=3.10"`. CI tests Python 3.10, 3.11, 3.12, 3.13, 3.14 and 3.15.
- Runtime dependencies: none (`dependencies = []`). The library uses only the standard library.
- Randomness: every random value comes from an `EntropySource`. Library code never imports `random`, and never uses `% n` on random bytes ("for most `n` it favours small values").
- Draw limits (spec 5.2): "range up to 2^63 values, count up to 1,000"; dice have "2 to 1,000 sides"; shuffle takes "up to 10,000 items"; pick takes "`k` up to the number of items".
- Commitments (spec 5.3): `commitment = SHA-256( "fair-random/commit/v1" || nonce || payload )`, with a 32-byte nonce and canonical JSON ("sorted keys, no extra spaces and UTF-8").
- Secret store (spec 5.4): a time limit of 24 hours and a size limit of 10,000 games. Game ids look like `g-7f3a9c1e`. Each game belongs to an owner.
- Draw cap (spec 5.5): at most `max_draws_per_turn` draws per turn (default 8), then "draw limit reached, use the results you already have".
- Intent thresholds (spec 5.7): "0.8 or more" forces the tool, "0.4 to 0.8" nudges, "Below 0.4" adds no nudge. English only.
- Secrets (spec 1 and 10): a secret value never appears in a tool result, a receipt, a `repr` or an error message before it is revealed.
- Errors (spec 6.6): `FairRandomError` is the base class. This plan adds `ConfigError`, `DrawLimitError` and `GameNotFoundError`.
- Statistical tests (spec 11): 100,000 draws, alpha = 1e-6, marked `statistical`.
- Gates (spec 11): "`ruff`, `mypy --strict`, and at least 90% coverage". This plan measures branch coverage.
- Package: ships `py.typed`; MIT license; version `0.1.0.dev0`; Semantic Versioning; `CHANGELOG.md` in the Keep a Changelog format.
- Source files are ASCII. Test data that needs other characters uses Python escapes such as `"Zo\u00eb"`. Keep the escapes: ruff's RUF001 rule flags look-alike characters typed directly.
- Line length: 100 characters.

## Review Focus

The spec says what the library must do. These five kinds of input are the ones most likely to hurt a real user, and each one now has tests in the task that owns the code.

1. **Malformed tool calls from a model** (arguments as a JSON string, blank or `null` arguments, strings or `true` where an integer belongs, missing keys, 5,000-digit numbers, deeply nested JSON, unknown tool names): `Dispatcher.call` returns `ToolResult(is_error=True)` with a readable message and never raises. Task 8: `test_bad_arguments_become_error_results`, `test_deeply_nested_json_becomes_an_error_result`, `test_unknown_tools_become_error_results`, `test_bad_items_become_error_results`, `test_bad_game_ids_become_error_results`.
2. **A secret leaking, or one user reaching another user's game**: the secret number is absent from the start result, receipts, `repr` output and error messages, and a game id does nothing for a different owner. Task 4: `test_start_shows_only_the_id_the_range_and_the_commitment`, `test_games_belong_to_their_owner`, `test_repr_hides_the_secret_and_the_nonce`. Task 8: `test_the_secret_stays_hidden_until_reveal`, `test_only_the_owner_can_use_a_game`.
3. **The ways models write numbers and names back** ("1,000", "-5", "1-50", "**23**", "2.3", "1,2,3", a change of case, composed or decomposed accents): the relay check accepts exact restatements and rejects near misses. Task 7: `test_numbers_must_appear_as_whole_tokens`, `test_thousands_separators_and_negative_numbers`, `test_lists_without_spaces_and_ranges`, `test_a_number_inside_a_bigger_number_does_not_count`, `test_coin_results_ignore_case`, `test_unicode_forms_are_normalised`.
4. **Huge or hostile text** (very long chat messages, replies with 5,000-digit numbers, eight draws of 1,000 values each): the intent detector and the relay check finish well within a second and never crash. Task 6: `test_hostile_messages_stay_fast`, `test_only_the_end_of_a_long_message_counts`. Task 7: `test_huge_numbers_in_a_reply_are_skipped`, `test_large_draws_stay_fast`.
5. **One instance shared by many threads**, as in a web server: the store's cap and the ledger's receipts stay consistent. Task 4: `test_many_threads_at_once` in `tests/unit/test_store.py`. Task 5: `test_many_threads_at_once` in `tests/unit/test_ledger.py`.

## File Structure

| Path | Responsibility | Task |
|---|---|---|
| `pyproject.toml` | Package metadata, dependency groups, and pytest, coverage, mypy and ruff settings | 1 |
| `uv.lock` | Locked dev tool versions, written by `uv sync` | 1 |
| `.github/workflows/ci.yml` | Lint, type check, build, and tests on Python 3.10 to 3.15 | 1 |
| `.gitignore` | Adds `.hypothesis/` | 1 |
| `src/fair_random/__init__.py` | Public names and `__version__` (version only until Task 9) | 1, 9 |
| `src/fair_random/py.typed` | Marks the package as typed | 1 |
| `src/fair_random/errors.py` | `FairRandomError` and its subclasses | 1 |
| `src/fair_random/core/__init__.py` | Package docstring only | 1 |
| `src/fair_random/core/sources.py` | `EntropySource`, `OsSource`, `SeededSource` | 1 |
| `src/fair_random/core/draws.py` | `random_int`, `coin_flip`, `roll_dice`, `shuffle`, `pick` and their limits | 2 |
| `src/fair_random/core/commit.py` | Canonical JSON, `commit`, `verify`, `Commitment`, `Reveal` | 3 |
| `src/fair_random/core/store.py` | `SecretGame`, `GameState`, the `SecretStore` protocol, `MemoryStore` | 4 |
| `src/fair_random/core/games.py` | `SecretGames`: start, check a guess, reveal | 4 |
| `src/fair_random/core/ledger.py` | `Ledger`, `Turn`, `Receipt` and the per-turn draw cap | 5 |
| `src/fair_random/core/intent.py` | `detect()` and `Intent` | 6 |
| `src/fair_random/core/relay.py` | `check()`, `RelayResult`, `correction_note()` | 7 |
| `src/fair_random/core/tools.py` | The nine `ToolSpec`s, `ToolResult`, `Dispatcher` | 8 |
| `src/fair_random/_api.py` | `FairRandom`, which wires the parts together | 9 |
| `tests/conftest.py` | The `seeded` fixture | 1 |
| `tests/helpers.py` | `FakeClock` and `FixedSource` test doubles | 4 |
| `tests/unit/test_<module>.py` | Unit and property tests, one file per module | 1 to 9 |
| `tests/statistical/chi2.py` | A chi-square test with no dependencies | 2 |
| `tests/statistical/test_chi2.py`, `test_uniformity.py` | Checks of the chi-square helper, then of the real generator | 2 |
| `tests/vectors/commit.json` | Commitment test vectors for ports to other languages | 3 |
| `CHANGELOG.md` | Release notes in the Keep a Changelog format | 9 |
| `docs/architecture.md`, `docs/flows.md`, `README.md` | Brought in line with the code | 9 |

Modules depend on each other in task order: `draws` uses `sources`; `commit` uses `sources`; `store` uses `commit`; `games` uses `commit`, `draws` and `store`; `relay` uses `ledger`; `tools` uses all of these; `_api` wires everything. `intent` stands alone.

## How to work through this plan

- Run every command from the repository root. `uv run <tool>` runs the tool inside the project's `.venv`.
- Copy each code block exactly. The code and tests were run before this plan was written: 238 tests pass on Python 3.10 to 3.14, and ruff passes at every task.
- If `uv run ruff format` rewrites a file, keep its version.
- Some files contain Python escapes such as `\u00eb`. Each must reach the file as those six characters, not as the character it stands for: tools that take JSON input decode such escapes unless the backslash is doubled. After writing Python files, run `LC_ALL=C grep -rn '[^ -~]' src tests --include='*.py'` and expect no output.
- A task's "Expected" counts are for the whole suite at that point, so they include earlier tasks' tests.
- Each commit message ends with the trailer shown in the task. Commit only the files the task names.

---

### Task 1: Project scaffold, errors, randomness sources and CI

**Files:**
- Create: `pyproject.toml`, `uv.lock` (generated), `.github/workflows/ci.yml`
- Create: `src/fair_random/__init__.py`, `src/fair_random/py.typed`, `src/fair_random/errors.py`
- Create: `src/fair_random/core/__init__.py`, `src/fair_random/core/sources.py`
- Modify: `.gitignore` (add `.hypothesis/` after `htmlcov/`)
- Test: `tests/__init__.py`, `tests/unit/__init__.py`, `tests/conftest.py`, `tests/unit/test_errors.py`, `tests/unit/test_sources.py`

**Interfaces:**
- Consumes: nothing; this is the first task.
- Produces:
  - `fair_random.errors`: `FairRandomError(Exception)`; `ConfigError(FairRandomError, ValueError)`; `DrawLimitError(FairRandomError)`; `GameNotFoundError(FairRandomError, LookupError)`.
  - `fair_random.core.sources.EntropySource`: a `runtime_checkable` `Protocol` with `name: str`, `randbelow(n: int) -> int` (uniform in `[0, n)`, `ValueError` unless `n` is a positive integer) and `token_bytes(n: int) -> bytes` (`ValueError` if `n` is negative).
  - `OsSource()`: `name == "os"`, backed by `secrets`.
  - `SeededSource(seed: bytes | str, *, insecure: bool = False)`: `name == "seeded"`. Raises `ConfigError` unless `insecure=True`. Deterministic HMAC-SHA256 counter stream; `repr` is `SeededSource(seed=<hidden>)`.
  - `tests/conftest.py`: fixture `seeded` returns `SeededSource("test-seed", insecure=True)`.
  - `fair_random.__version__`: the installed version (`0.1.0.dev0`).

- [ ] **Step 1: Start the work branch with this plan on it**

All work happens on the `feat/core` branch. Create it from `main`, or switch to it if it exists:

Run: `git switch -c feat/core 2>/dev/null || git switch feat/core`
Expected: `Switched to a new branch 'feat/core'` or `Switched to branch 'feat/core'`.

If `git status --short` lists this plan file as untracked or changed, commit it first:

```bash
git add docs/superpowers/plans/2026-12-09-core-library.md
git commit -m "docs: add the core library implementation plan" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

Run: `git status --short`
Expected: no output.

- [ ] **Step 2: Write `pyproject.toml`**

```toml
[build-system]
requires = ["hatchling>=1.27"]
build-backend = "hatchling.build"

[project]
name = "fair-random"
version = "0.1.0.dev0"
description = "Fair randomness for LLM apps: a secure generator picks, the model only relays."
readme = "README.md"
requires-python = ">=3.10"
license = "MIT"
license-files = ["LICENSE"]
authors = [{ name = "Aariyan007" }]
keywords = ["llm", "random", "randomness", "csprng", "commit-reveal", "mcp"]
classifiers = [
    "Development Status :: 3 - Alpha",
    "Intended Audience :: Developers",
    "Operating System :: OS Independent",
    "Programming Language :: Python :: 3",
    "Programming Language :: Python :: 3 :: Only",
    "Programming Language :: Python :: 3.10",
    "Programming Language :: Python :: 3.11",
    "Programming Language :: Python :: 3.12",
    "Programming Language :: Python :: 3.13",
    "Programming Language :: Python :: 3.14",
    "Programming Language :: Python :: 3.15",
    "Topic :: Security :: Cryptography",
    "Topic :: Software Development :: Libraries :: Python Modules",
    "Typing :: Typed",
]
dependencies = []

[project.urls]
Homepage = "https://github.com/Aariyan007/Fair-Random"
Issues = "https://github.com/Aariyan007/Fair-Random/issues"
Changelog = "https://github.com/Aariyan007/Fair-Random/blob/main/CHANGELOG.md"

[dependency-groups]
test = ["hypothesis>=6.100", "pytest>=8", "pytest-cov>=5"]
lint = ["mypy>=1.11", "ruff>=0.6"]
dev = [{ include-group = "test" }, { include-group = "lint" }]

[tool.hatch.build.targets.wheel]
packages = ["src/fair_random"]

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = ["-ra", "--strict-markers", "--strict-config"]
xfail_strict = true
markers = ["statistical: chi-square checks of the real generator (slower)"]

[tool.coverage.run]
branch = true
source = ["fair_random"]

[tool.coverage.report]
fail_under = 90
show_missing = true
exclude_also = ["^\\s*\\.\\.\\.$", "if TYPE_CHECKING:"]

[tool.mypy]
strict = true
python_version = "3.10"
files = ["src", "tests"]

[tool.ruff]
line-length = 100
target-version = "py310"

[tool.ruff.lint]
select = ["E", "F", "W", "I", "B", "UP", "SIM", "RUF", "S", "PT", "C4"]

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101"]

[tool.ruff.lint.isort]
known-first-party = ["fair_random", "tests"]
```

- [ ] **Step 3: Ignore Hypothesis's example database**

In `.gitignore`, add one line after `htmlcov/`:

```gitignore
htmlcov/
.hypothesis/
```

- [ ] **Step 4: Create the package with only a version**

`src/fair_random/__init__.py` (Task 9 replaces it with the full public API):

```python
"""fair-random: a cryptographically secure generator picks, and the model relays."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("fair-random")
except PackageNotFoundError:  # pragma: no cover - a source tree that is not installed
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
```

Then create the empty marker file:

Run: `touch src/fair_random/py.typed`

- [ ] **Step 5: Install the environment**

This downloads about 30 MB of dev tools from PyPI.

Run: `uv sync`
Expected: uv creates `.venv` and `uv.lock`, and the output lists `+ fair-random==0.1.0.dev0 (from file:///...)` among the installed packages.

Run: `uv run python -c "import fair_random; print(fair_random.__version__)"`
Expected: `0.1.0.dev0`

- [ ] **Step 6: Write the failing error tests**

Create empty `tests/__init__.py` and `tests/unit/__init__.py`:

Run: `mkdir -p tests/unit && touch tests/__init__.py tests/unit/__init__.py`

`tests/unit/test_errors.py`:

```python
"""Tests for the error classes."""

from __future__ import annotations

import pytest

from fair_random.errors import ConfigError, DrawLimitError, FairRandomError, GameNotFoundError


@pytest.mark.parametrize("error", [ConfigError, DrawLimitError, GameNotFoundError])
def test_every_error_is_a_fair_random_error(error: type[Exception]) -> None:
    assert issubclass(error, FairRandomError)


def test_config_error_is_also_a_value_error() -> None:
    assert issubclass(ConfigError, ValueError)


def test_game_not_found_is_also_a_lookup_error() -> None:
    assert issubclass(GameNotFoundError, LookupError)
```

- [ ] **Step 7: Run the error tests to see them fail**

Run: `uv run pytest tests/unit/test_errors.py -v`
Expected: a collection error, `ModuleNotFoundError: No module named 'fair_random.errors'`.

- [ ] **Step 8: Write the error classes**

`src/fair_random/errors.py`:

```python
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
```

- [ ] **Step 9: Run the error tests to see them pass**

Run: `uv run pytest tests/unit/test_errors.py -v`
Expected: `5 passed`

- [ ] **Step 10: Write the failing source tests and the shared fixture**

`tests/conftest.py`:

```python
"""Shared fixtures."""

from __future__ import annotations

import pytest

from fair_random.core.sources import SeededSource


@pytest.fixture
def seeded() -> SeededSource:
    """A predictable source, so every test result repeats exactly."""
    return SeededSource("test-seed", insecure=True)
```

`tests/unit/test_sources.py`. The pinned value in `test_seeded_stream_is_pinned` was checked against `openssl dgst -sha256 -hmac test-seed` over the counter bytes:

```python
"""Tests for the randomness sources."""

from __future__ import annotations

from typing import Any

import pytest

from fair_random.core.sources import EntropySource, OsSource, SeededSource
from fair_random.errors import ConfigError


def test_os_source_draws_in_range() -> None:
    source = OsSource()
    assert all(0 <= source.randbelow(10) < 10 for _ in range(1_000))
    assert len(source.token_bytes(32)) == 32


def test_both_sources_meet_the_protocol() -> None:
    assert isinstance(OsSource(), EntropySource)
    assert isinstance(SeededSource("x", insecure=True), EntropySource)


def test_source_names_go_on_receipts() -> None:
    assert OsSource().name == "os"
    assert SeededSource("x", insecure=True).name == "seeded"


def test_seeded_source_needs_the_insecure_flag() -> None:
    with pytest.raises(ConfigError, match="insecure=True"):
        SeededSource("x")


def test_same_seed_gives_the_same_stream() -> None:
    a = SeededSource("seed", insecure=True)
    b = SeededSource(b"seed", insecure=True)
    assert [a.randbelow(1_000) for _ in range(50)] == [b.randbelow(1_000) for _ in range(50)]
    assert a.token_bytes(40) == b.token_bytes(40)


def test_different_seeds_give_different_streams() -> None:
    a = SeededSource("one", insecure=True)
    b = SeededSource("two", insecure=True)
    assert a.token_bytes(32) != b.token_bytes(32)


def test_seeded_stream_does_not_depend_on_read_sizes() -> None:
    whole = SeededSource("s", insecure=True).token_bytes(100)
    parts = SeededSource("s", insecure=True)
    assert parts.token_bytes(1) + parts.token_bytes(33) + parts.token_bytes(66) == whole


def test_seeded_stream_is_pinned() -> None:
    # HMAC-SHA256(seed, counter as 8 big-endian bytes), block after block.
    assert SeededSource("test-seed", insecure=True).token_bytes(8).hex() == "a5f0a9b6f06f2eba"


def test_randbelow_one_is_always_zero() -> None:
    assert SeededSource("x", insecure=True).randbelow(1) == 0


@pytest.mark.parametrize("source", [OsSource(), SeededSource("x", insecure=True)])
@pytest.mark.parametrize("bad", [0, -1, True, 2.5])
def test_randbelow_rejects_bad_bounds(source: EntropySource, bad: Any) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        source.randbelow(bad)


@pytest.mark.parametrize("source", [OsSource(), SeededSource("x", insecure=True)])
def test_token_bytes_rejects_negative_sizes(source: EntropySource) -> None:
    with pytest.raises(ValueError, match="non-negative integer"):
        source.token_bytes(-1)


def test_zero_bytes_is_empty() -> None:
    assert OsSource().token_bytes(0) == b""
    assert SeededSource("x", insecure=True).token_bytes(0) == b""


def test_repr_hides_the_seed() -> None:
    assert "s3cr3t" not in repr(SeededSource("s3cr3t", insecure=True))
    assert repr(OsSource()) == "OsSource()"
```

- [ ] **Step 11: Run the source tests to see them fail**

Run: `uv run pytest tests/unit/test_sources.py -v`
Expected: `ImportError while loading conftest`, caused by `ModuleNotFoundError: No module named 'fair_random.core'`.

- [ ] **Step 12: Write the sources**

`src/fair_random/core/__init__.py`:

```python
"""The core: randomness, draws, commitments, games, receipts and checks."""
```

`src/fair_random/core/sources.py`:

```python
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
```

- [ ] **Step 13: Run the source tests to see them pass**

Run: `uv run pytest tests/unit/test_sources.py -v`
Expected: `21 passed`

- [ ] **Step 14: Add the CI workflow**

`.github/workflows/ci.yml`. The test jobs install only the `test` group, so new Python versions never wait on wheels for mypy's compiled dependencies:

```yaml
name: CI

on:
  push:
    branches: [main]
  pull_request:

permissions:
  contents: read

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

jobs:
  lint:
    name: Lint and type check
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v6
        with:
          persist-credentials: false
      - uses: astral-sh/setup-uv@v7
        with:
          python-version: "3.14"
      - run: uv sync --locked
      - run: uv run ruff check
      - run: uv run ruff format --check
      - run: uv run mypy
      - run: uv build

  test:
    name: Test on Python ${{ matrix.python-version }}
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        python-version: ["3.10", "3.11", "3.12", "3.13", "3.14", "3.15"]
    steps:
      - uses: actions/checkout@v6
        with:
          persist-credentials: false
      - uses: astral-sh/setup-uv@v7
        with:
          python-version: ${{ matrix.python-version }}
      - run: uv sync --locked --no-dev --group test
      - run: uv run --no-sync pytest --cov
```

- [ ] **Step 15: Run every gate and build the package**

Run: `uv run ruff format && uv run ruff check && uv run mypy && uv run pytest --cov && uv build`
Expected:
- ruff format: `9 files left unchanged`
- ruff check: `All checks passed!`
- mypy: `Success: no issues found in 9 source files`
- pytest: `26 passed`, then `Required test coverage of 90% reached.`
- uv build: `Successfully built dist/fair_random-0.1.0.dev0.tar.gz` and `Successfully built dist/fair_random-0.1.0.dev0-py3-none-any.whl`. The build checks the package metadata, including the classifiers and the license fields.

- [ ] **Step 16: Commit**

```bash
git add .gitignore pyproject.toml uv.lock .github/workflows/ci.yml src tests
git commit -m "build: scaffold the package with errors, sources and CI" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 2: Secure draws and statistical tests

**Files:**
- Create: `src/fair_random/core/draws.py`
- Test: `tests/unit/test_draws.py`, `tests/statistical/__init__.py`, `tests/statistical/chi2.py`, `tests/statistical/test_chi2.py`, `tests/statistical/test_uniformity.py`

**Interfaces:**
- Consumes: `EntropySource`, `OsSource`, `SeededSource` (Task 1); `ConfigError`; the `seeded` fixture.
- Produces:
  - `fair_random.core.draws`: `MAX_COUNT = 1_000`, `MAX_RANGE = 2**63`, `MAX_SIDES = 1_000`, `MAX_ITEMS = 10_000`.
  - `random_int(source: EntropySource, low: int, high: int, count: int = 1) -> list[int]`: both ends included.
  - `coin_flip(source: EntropySource, count: int = 1) -> list[str]`: each value is `"heads"` or `"tails"`.
  - `roll_dice(source: EntropySource, sides: int = 6, count: int = 1) -> list[int]`: values from 1 to `sides`.
  - `shuffle(source: EntropySource, items: Sequence[T]) -> list[T]`: a new list; the input is not changed; an empty list is allowed.
  - `pick(source: EntropySource, items: Sequence[T], k: int = 1) -> list[T]`: `k` items at distinct positions.
  - Every function raises `ConfigError` on bad input: `True` is not an integer, and a bare string is not a list of items.
  - `tests.statistical.chi2`: `ALPHA = 1e-6`, `chi2_sf(stat: float, df: int) -> float`, `uniform_p_value(counts: Mapping[H, int], categories: Sequence[H]) -> float`.

- [ ] **Step 1: Write the failing draw tests**

`tests/unit/test_draws.py`. The `@given` tests are Hypothesis property tests: Hypothesis calls them with many generated inputs.

```python
"""Tests for the draw functions."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fair_random.core import draws
from fair_random.core.sources import SeededSource
from fair_random.errors import ConfigError

SEEDS = st.binary(max_size=16)


def source_for(seed: bytes) -> SeededSource:
    return SeededSource(seed, insecure=True)


@given(
    low=st.integers(-(10**12), 10**12),
    span=st.integers(1, 10**12),
    count=st.integers(1, 20),
    seed=SEEDS,
)
def test_random_int_stays_in_range(low: int, span: int, count: int, seed: bytes) -> None:
    high = low + span - 1
    values = draws.random_int(source_for(seed), low, high, count)
    assert len(values) == count
    assert all(low <= value <= high for value in values)


def test_random_int_reaches_both_ends(seeded: SeededSource) -> None:
    assert set(draws.random_int(seeded, 1, 3, 200)) == {1, 2, 3}


def test_random_int_single_value_range(seeded: SeededSource) -> None:
    assert draws.random_int(seeded, 7, 7, 3) == [7, 7, 7]


def test_random_int_accepts_the_largest_range(seeded: SeededSource) -> None:
    low = -(2**62)
    (value,) = draws.random_int(seeded, low, low + 2**63 - 1)
    assert low <= value < low + 2**63


@pytest.mark.parametrize(
    ("low", "high", "count", "message"),
    [
        (5, 4, 1, "must not be greater"),
        (0, 2**63, 1, "may hold at most"),
        (1, 2, 0, "count must be from 1"),
        (1, 2, 1_001, "count must be from 1"),
        (True, 2, 1, "low must be an integer"),
        (1, 2.0, 1, "high must be an integer"),
    ],
)
def test_random_int_rejects_bad_input(
    seeded: SeededSource, low: Any, high: Any, count: Any, message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        draws.random_int(seeded, low, high, count)


def test_coin_flip_gives_heads_and_tails(seeded: SeededSource) -> None:
    assert set(draws.coin_flip(seeded, 100)) == {"heads", "tails"}


def test_roll_dice_uses_every_face(seeded: SeededSource) -> None:
    assert set(draws.roll_dice(seeded, 6, 600)) == {1, 2, 3, 4, 5, 6}


@pytest.mark.parametrize("sides", [1, 1_001, True])
def test_roll_dice_rejects_bad_sides(seeded: SeededSource, sides: int) -> None:
    with pytest.raises(ConfigError, match="sides"):
        draws.roll_dice(seeded, sides)


@given(items=st.lists(st.integers(), max_size=50), seed=SEEDS)
def test_shuffle_is_a_permutation(items: list[int], seed: bytes) -> None:
    original = list(items)
    shuffled = draws.shuffle(source_for(seed), items)
    assert Counter(shuffled) == Counter(original)
    assert items == original  # the input is not changed


def test_shuffle_of_nothing_is_nothing(seeded: SeededSource) -> None:
    empty: list[str] = []
    assert draws.shuffle(seeded, empty) == []


def test_shuffle_rejects_a_bare_string(seeded: SeededSource) -> None:
    with pytest.raises(ConfigError, match="not a single string"):
        draws.shuffle(seeded, "abc")


def test_shuffle_limits_the_list_size(seeded: SeededSource) -> None:
    with pytest.raises(ConfigError, match="at most 10000 items"):
        draws.shuffle(seeded, list(range(draws.MAX_ITEMS + 1)))


@given(
    items=st.lists(st.integers(), min_size=1, max_size=30, unique=True),
    data=st.data(),
    seed=SEEDS,
)
def test_pick_returns_k_distinct_items(items: list[int], data: st.DataObject, seed: bytes) -> None:
    k = data.draw(st.integers(1, len(items)))
    picked = draws.pick(source_for(seed), items, k)
    assert len(picked) == k
    assert len(set(picked)) == k
    assert set(picked) <= set(items)


def test_picking_every_item_is_a_shuffle(seeded: SeededSource) -> None:
    items = ["a", "b", "c", "d"]
    assert sorted(draws.pick(seeded, items, 4)) == items


def test_repeated_entries_count_as_separate_items(seeded: SeededSource) -> None:
    assert draws.pick(seeded, ["x", "x"], 2) == ["x", "x"]


@pytest.mark.parametrize(
    ("items", "k", "message"),
    [
        ([], 1, "must not be empty"),
        (["a"], 0, "k must be from 1 to 1"),
        (["a"], 2, "k must be from 1 to 1"),
        (["a"], True, "k must be an integer"),
    ],
)
def test_pick_rejects_bad_input(
    seeded: SeededSource, items: list[str], k: int, message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        draws.pick(seeded, items, k)
```

- [ ] **Step 2: Run the draw tests to see them fail**

Run: `uv run pytest tests/unit/test_draws.py -v`
Expected: a collection error, `ImportError: cannot import name 'draws' from 'fair_random.core'`.

- [ ] **Step 3: Write the draws**

`src/fair_random/core/draws.py`. Every value comes from `source.randbelow`, which uses rejection sampling, so no draw has modulo bias:

```python
"""Unbiased draws. Each function takes the EntropySource to draw from."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypeVar

from fair_random.core.sources import EntropySource
from fair_random.errors import ConfigError

__all__ = [
    "MAX_COUNT",
    "MAX_ITEMS",
    "MAX_RANGE",
    "MAX_SIDES",
    "coin_flip",
    "pick",
    "random_int",
    "roll_dice",
    "shuffle",
]

T = TypeVar("T")

MAX_COUNT = 1_000
MAX_RANGE = 2**63
MAX_SIDES = 1_000
MAX_ITEMS = 10_000


def random_int(source: EntropySource, low: int, high: int, count: int = 1) -> list[int]:
    """``count`` uniform integers from ``low`` to ``high``, both included."""
    _require_int("low", low)
    _require_int("high", high)
    _require_count(count)
    if low > high:
        raise ConfigError(f"low ({low}) must not be greater than high ({high})")
    span = high - low + 1
    if span > MAX_RANGE:
        raise ConfigError(f"the range may hold at most 2**63 values, got {span}")
    return [low + source.randbelow(span) for _ in range(count)]


def coin_flip(source: EntropySource, count: int = 1) -> list[str]:
    """``count`` fair coin flips, each ``"heads"`` or ``"tails"``."""
    _require_count(count)
    return ["heads" if source.randbelow(2) == 0 else "tails" for _ in range(count)]


def roll_dice(source: EntropySource, sides: int = 6, count: int = 1) -> list[int]:
    """``count`` rolls of a fair die whose faces are numbered 1 to ``sides``."""
    _require_int("sides", sides)
    _require_count(count)
    if not 2 <= sides <= MAX_SIDES:
        raise ConfigError(f"sides must be from 2 to {MAX_SIDES}, got {sides}")
    return [1 + source.randbelow(sides) for _ in range(count)]


def shuffle(source: EntropySource, items: Sequence[T]) -> list[T]:
    """A uniformly random order of ``items`` (Fisher-Yates). The input is not changed."""
    _require_items(items, allow_empty=True)
    out = list(items)
    for i in range(len(out) - 1, 0, -1):
        j = source.randbelow(i + 1)
        out[i], out[j] = out[j], out[i]
    return out


def pick(source: EntropySource, items: Sequence[T], k: int = 1) -> list[T]:
    """``k`` items chosen uniformly at random, without repeats (partial Fisher-Yates)."""
    _require_items(items, allow_empty=False)
    _require_int("k", k)
    if not 1 <= k <= len(items):
        raise ConfigError(f"k must be from 1 to {len(items)}, got {k}")
    pool = list(items)
    for i in range(k):
        j = i + source.randbelow(len(pool) - i)
        pool[i], pool[j] = pool[j], pool[i]
    return pool[:k]


def _require_int(name: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{name} must be an integer, got {value!r}")


def _require_count(count: int) -> None:
    _require_int("count", count)
    if not 1 <= count <= MAX_COUNT:
        raise ConfigError(f"count must be from 1 to {MAX_COUNT}, got {count}")


def _require_items(items: Sequence[object], *, allow_empty: bool) -> None:
    if isinstance(items, str | bytes):
        raise ConfigError("items must be a list, not a single string")
    if not allow_empty and len(items) == 0:
        raise ConfigError("items must not be empty")
    if len(items) > MAX_ITEMS:
        raise ConfigError(f"at most {MAX_ITEMS} items are allowed, got {len(items)}")
```

- [ ] **Step 4: Run the draw tests to see them pass**

Run: `uv run pytest tests/unit/test_draws.py -v`
Expected: `26 passed`

- [ ] **Step 5: Write the failing chi-square helper tests**

Create the empty package marker:

Run: `mkdir -p tests/statistical && touch tests/statistical/__init__.py`

`tests/statistical/test_chi2.py`. The expected values come from published chi-square tables:

```python
"""Checks the chi-square helper against published table values."""

from __future__ import annotations

from collections import Counter

import pytest

from tests.statistical.chi2 import ALPHA, chi2_sf, uniform_p_value


@pytest.mark.parametrize(
    ("stat", "df", "expected", "tolerance"),
    [
        (5.991464547, 2, 0.05, 1e-6),
        (3.841458821, 1, 0.05, 1e-6),
        (66.3386, 49, 0.05, 5e-4),
        (48.33, 49, 0.5, 0.01),
    ],
)
def test_chi2_sf_matches_tables(stat: float, df: int, expected: float, tolerance: float) -> None:
    assert abs(chi2_sf(stat, df) - expected) < tolerance


def test_chi2_sf_edges() -> None:
    assert chi2_sf(0, 49) == 1.0
    assert chi2_sf(5_000, 49) == 0.0


def test_uniform_p_value() -> None:
    assert uniform_p_value(Counter({1: 100, 2: 100}), [1, 2]) == 1.0
    assert uniform_p_value(Counter({1: 200}), [1, 2]) < ALPHA


def test_uniform_p_value_rejects_unknown_values() -> None:
    with pytest.raises(ValueError, match="outside the categories"):
        uniform_p_value(Counter({3: 1}), [1, 2])
```

- [ ] **Step 6: Run the helper tests to see them fail**

Run: `uv run pytest tests/statistical/test_chi2.py -v`
Expected: a collection error, `ModuleNotFoundError: No module named 'tests.statistical.chi2'`.

- [ ] **Step 7: Write the chi-square helper**

`tests/statistical/chi2.py`. It avoids a SciPy dependency by computing the upper tail of the chi-square distribution directly:

```python
"""A dependency-free chi-square goodness-of-fit test, used by the statistical tests."""

from __future__ import annotations

import math
from collections.abc import Hashable, Mapping, Sequence
from typing import TypeVar

__all__ = ["ALPHA", "chi2_sf", "uniform_p_value"]

ALPHA = 1e-6  # a correct generator fails a check at this level about once in a million runs

H = TypeVar("H", bound=Hashable)


def chi2_sf(stat: float, df: int) -> float:
    """Upper tail of the chi-square distribution: the regularized gamma Q(df/2, stat/2)."""
    a, x = df / 2.0, stat / 2.0
    if x <= 0:
        return 1.0
    log_prefix = -x + a * math.log(x) - math.lgamma(a)
    if x < a + 1:  # series for the lower tail P(a, x)
        term = total = 1.0 / a
        n = a
        while abs(term) > abs(total) * 1e-15:
            n += 1
            term *= x / n
            total += term
        return max(0.0, 1.0 - total * math.exp(log_prefix))
    tiny = 1e-300  # continued fraction for Q(a, x), modified Lentz method
    b = x + 1 - a
    c = 1 / tiny
    d = 1 / b
    h = d
    for i in range(1, 10_000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-15:
            break
    return math.exp(log_prefix) * h


def uniform_p_value(counts: Mapping[H, int], categories: Sequence[H]) -> float:
    """P-value of the chi-square test that ``counts`` is uniform over ``categories``."""
    if set(counts) - set(categories):
        raise ValueError("counts has values outside the categories")
    expected = sum(counts.values()) / len(categories)
    stat = sum((counts.get(c, 0) - expected) ** 2 / expected for c in categories)
    return chi2_sf(stat, len(categories) - 1)
```

- [ ] **Step 8: Write the uniformity tests**

`tests/statistical/test_uniformity.py`. Each test draws about 100,000 values from the real OS source. The last test proves the checks have power: they must catch the bias that `byte % 50` creates.

```python
"""Chi-square checks of the real generator, at alpha = 1e-6."""

from __future__ import annotations

from collections import Counter
from itertools import permutations

import pytest

from fair_random.core import draws
from fair_random.core.sources import OsSource, SeededSource
from tests.statistical.chi2 import ALPHA, uniform_p_value

pytestmark = pytest.mark.statistical

SOURCE = OsSource()
BATCHES = 100  # 100 batches of 1,000 draws = 100,000 draws


def test_random_int_is_uniform() -> None:
    counts = Counter(
        value for _ in range(BATCHES) for value in draws.random_int(SOURCE, 1, 50, 1_000)
    )
    assert uniform_p_value(counts, range(1, 51)) > ALPHA


def test_coin_flip_is_uniform() -> None:
    counts = Counter(value for _ in range(BATCHES) for value in draws.coin_flip(SOURCE, 1_000))
    assert uniform_p_value(counts, ["heads", "tails"]) > ALPHA


def test_roll_dice_is_uniform() -> None:
    counts = Counter(value for _ in range(BATCHES) for value in draws.roll_dice(SOURCE, 6, 1_000))
    assert uniform_p_value(counts, range(1, 7)) > ALPHA


def test_shuffle_gives_every_order_equally() -> None:
    items = (0, 1, 2, 3, 4)
    counts = Counter(tuple(draws.shuffle(SOURCE, items)) for _ in range(120_000))
    assert uniform_p_value(counts, list(permutations(items))) > ALPHA


def test_pick_gives_every_ordered_pair_equally() -> None:
    items = list(range(6))
    counts = Counter(tuple(draws.pick(SOURCE, items, 2)) for _ in range(60_000))
    assert uniform_p_value(counts, list(permutations(items, 2))) > ALPHA


def test_the_seeded_test_source_is_uniform_too() -> None:
    seeded = SeededSource("uniform", insecure=True)
    counts = Counter(seeded.randbelow(50) for _ in range(100_000))
    assert uniform_p_value(counts, range(50)) > ALPHA


def test_the_check_catches_modulo_bias() -> None:
    """Shows the checks have power: ``byte % 50`` favours 1 to 6, and the check sees it."""
    raw = SeededSource("modulo", insecure=True)
    counts = Counter(raw.token_bytes(1)[0] % 50 + 1 for _ in range(100_000))
    assert uniform_p_value(counts, range(1, 51)) < ALPHA
```

- [ ] **Step 9: Run the statistical tests to see them pass**

Run: `uv run pytest tests/statistical -v`
Expected: `14 passed`, in a few seconds.

- [ ] **Step 10: Run every gate**

Run: `uv run ruff format && uv run ruff check && uv run mypy && uv run pytest --cov`
Expected:
- ruff format: `15 files left unchanged`
- ruff check: `All checks passed!`
- mypy: `Success: no issues found in 15 source files`
- pytest: `66 passed`, then `Required test coverage of 90% reached.`

- [ ] **Step 11: Commit**

```bash
git add src/fair_random/core/draws.py tests/unit/test_draws.py tests/statistical
git commit -m "feat(core): add secure draws with statistical tests" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 3: Commit-reveal

**Files:**
- Create: `src/fair_random/core/commit.py`
- Test: `tests/unit/test_commit.py`, `tests/vectors/commit.json`

**Interfaces:**
- Consumes: `EntropySource.token_bytes` and `SeededSource` (Task 1); `ConfigError`.
- Produces, in `fair_random.core.commit`:
  - `SCHEME = "fair-random/commit/v1"` and `NONCE_BYTES = 32`.
  - `JSONValue`: a recursive alias for `str | int | bool | list[JSONValue] | dict[str, JSONValue] | None`. Floats are left out on purpose: languages print them differently.
  - `Commitment(digest_hex: str, scheme: str = SCHEME)`: a frozen dataclass.
  - `Reveal(value: JSONValue, nonce_hex: str, context: Mapping[str, JSONValue] = {})`: a frozen dataclass with `verify(commitment: Commitment | str) -> bool`.
  - `canonical_payload(value, context) -> bytes`: the canonical JSON of `{"context": ..., "value": ...}`. It raises `ConfigError` for floats and for lone surrogates.
  - `digest(nonce: bytes, value, context) -> str`: 64 lowercase hex characters.
  - `commit(source, value, context) -> tuple[Commitment, Reveal]`: publish the `Commitment` and keep the `Reveal` secret.
  - `verify(commitment: Commitment | str, reveal: Reveal) -> bool`: never raises. Malformed input of any kind gives `False`. A digest given as text may use any case and surrounding spaces.

- [ ] **Step 1: Write the test vectors**

`tests/vectors/commit.json`. Each `commitment` was cross-checked with `openssl dgst -sha256` over the scheme bytes, the nonce bytes and the payload, so ports to other languages can test against this file:

```json
{
  "scheme": "fair-random/commit/v1",
  "description": "commitment = lowercase hex of SHA-256(scheme as ASCII bytes || nonce bytes || payload). payload = UTF-8 bytes of the canonical JSON of {\"context\": context, \"value\": value}: keys sorted, no spaces, non-ASCII characters written as-is, no floats.",
  "vectors": [
    {
      "name": "secret-number",
      "nonce": "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f",
      "value": 23,
      "context": {
        "game_id": "g-7f3a9c1e",
        "low": 1,
        "high": 100
      },
      "payload": "{\"context\":{\"game_id\":\"g-7f3a9c1e\",\"high\":100,\"low\":1},\"value\":23}",
      "commitment": "b42eebafc329844d9400e9900602927277bbd178da51e7247cbf5ce4757c3bb9"
    },
    {
      "name": "unicode-text",
      "nonce": "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
      "value": "Zoë",
      "context": {
        "draw": "raffle-1",
        "entrants": [
          "Ana",
          "Ben",
          "Zoë"
        ]
      },
      "payload": "{\"context\":{\"draw\":\"raffle-1\",\"entrants\":[\"Ana\",\"Ben\",\"Zoë\"]},\"value\":\"Zoë\"}",
      "commitment": "abdc90245b54498e19cc45bfacbde86a6ec425a22e0cf59af771f0d77646e583"
    },
    {
      "name": "list-value-empty-context",
      "nonce": "0000000000000000000000000000000000000000000000000000000000000000",
      "value": [
        3,
        1,
        2
      ],
      "context": {},
      "payload": "{\"context\":{},\"value\":[3,1,2]}",
      "commitment": "11219392506ecbde59c03468d7f56acf6292766e5fb93f9c978398f3be95ebfc"
    },
    {
      "name": "negative-and-big-integers",
      "nonce": "a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5",
      "value": -9223372036854775808,
      "context": {
        "note": "64-bit edge",
        "max": 9223372036854775807
      },
      "payload": "{\"context\":{\"max\":9223372036854775807,\"note\":\"64-bit edge\"},\"value\":-9223372036854775808}",
      "commitment": "8a5d4e735ae6507a83d1ec1aae80eddd6913bb763802ec97b41a404c60006764"
    }
  ]
}
```

- [ ] **Step 2: Write the failing commit tests**

`tests/unit/test_commit.py`:

```python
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
```

- [ ] **Step 3: Run the commit tests to see them fail**

Run: `uv run pytest tests/unit/test_commit.py -v`
Expected: a collection error, `ModuleNotFoundError: No module named 'fair_random.core.commit'`.

- [ ] **Step 4: Write commit-reveal**

`src/fair_random/core/commit.py`. `verify` compares digests with `hmac.compare_digest`, so the comparison takes the same time whether or not the digests match:

```python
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
```

- [ ] **Step 5: Run the commit tests to see them pass**

Run: `uv run pytest tests/unit/test_commit.py -v`
Expected: `18 passed`

- [ ] **Step 6: Run every gate**

Run: `uv run ruff format && uv run ruff check && uv run mypy && uv run pytest --cov`
Expected:
- ruff format: `17 files left unchanged`
- ruff check: `All checks passed!`
- mypy: `Success: no issues found in 17 source files`
- pytest: `84 passed`, then `Required test coverage of 90% reached.`

- [ ] **Step 7: Commit**

```bash
git add src/fair_random/core/commit.py tests/unit/test_commit.py tests/vectors/commit.json
git commit -m "feat(core): add commit-reveal with test vectors" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 4: Secret store and secret number games

**Files:**
- Create: `src/fair_random/core/store.py`, `src/fair_random/core/games.py`
- Test: `tests/helpers.py`, `tests/unit/test_store.py`, `tests/unit/test_games.py`

**Interfaces:**
- Consumes: `Commitment`, `Reveal`, `JSONValue`, `commit`, `verify` (Task 3); `random_int` (Task 2); `EntropySource`, `SeededSource` (Task 1); `ConfigError`, `FairRandomError`, `GameNotFoundError`.
- Produces, in `fair_random.core.store`:
  - `DEFAULT_TTL_SECONDS = 86_400` and `DEFAULT_MAX_GAMES = 10_000`.
  - `GameState(str, Enum)`: `ACTIVE = "active"`, `SOLVED = "solved"`.
  - `SecretGame`: a mutable dataclass with `game_id: str`, `owner: str`, `low: int`, `high: int`, `secret: int`, `nonce: bytes`, `commitment: Commitment`, `guesses: int = 0` and `state: GameState = GameState.ACTIVE`. Its `repr` shows `secret=<hidden>, nonce=<hidden>`.
  - `SecretStore`: a `Protocol` with `put(game: SecretGame, ttl_seconds: int) -> None`, `get(game_id: str) -> SecretGame | None` and `delete(game_id: str) -> None`.
  - `MemoryStore(*, max_games: int = DEFAULT_MAX_GAMES, clock: Callable[[], float] = time.monotonic)`, with `len()`. `put` restarts a stored game's clock. `put` of a new game into a full store raises `FairRandomError("too many open games (limit N); try again later")`. `get` returns `None` for a missing or expired game. A `max_games` below 1 raises `ConfigError`.
- Produces, in `fair_random.core.games`:
  - `StartedGame(game_id: str, low: int, high: int, commitment: Commitment)`.
  - `GuessResult(game_id: str, result: Literal["higher", "lower", "correct"], guesses: int)`. `"higher"` means the secret is higher than the guess.
  - `SecretGames(source: EntropySource, store: SecretStore, *, ttl_seconds: int = DEFAULT_TTL_SECONDS)`, with:
    - `start(owner: str, low: int, high: int) -> StartedGame`: game ids are `g-` plus 8 hex digits, and the commitment's context is `{"game_id": ..., "low": ..., "high": ...}`.
    - `check_guess(owner: str, game_id: str, guess: int) -> GuessResult`.
    - `reveal(owner: str, game_id: str) -> tuple[Reveal, Commitment]`: this deletes the game.
  - A missing or expired game, or one with a different owner, raises `GameNotFoundError`. A guess after the right one raises `FairRandomError`. A guess that is not an integer, or is outside the range, raises `ConfigError` and does not count.
- Produces, in `tests/helpers.py`: `FakeClock(start: float = 1_000.0)`, which only moves when a test sets `.now`; and `FixedSource(value: int)`, which always draws `value` and returns a new counter from `token_bytes`.

- [ ] **Step 1: Write the test helpers**

`tests/helpers.py`:

```python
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
```

- [ ] **Step 2: Write the failing store tests**

`tests/unit/test_store.py`:

```python
"""Tests for MemoryStore."""

from __future__ import annotations

import threading

import pytest

from fair_random.core.commit import Commitment
from fair_random.core.store import GameState, MemoryStore, SecretGame
from fair_random.errors import ConfigError, FairRandomError
from tests.helpers import FakeClock


def make_game(game_id: str = "g-00000001", secret: int = 42) -> SecretGame:
    return SecretGame(
        game_id=game_id,
        owner="alice",
        low=1,
        high=100,
        secret=secret,
        nonce=bytes(32),
        commitment=Commitment("ab" * 32),
    )


def test_put_then_get() -> None:
    store = MemoryStore()
    game = make_game()
    store.put(game, ttl_seconds=60)
    assert store.get(game.game_id) is game
    assert len(store) == 1


def test_a_missing_game_is_none() -> None:
    assert MemoryStore().get("g-missing") is None


def test_games_expire() -> None:
    clock = FakeClock()
    store = MemoryStore(clock=clock)
    store.put(make_game(), ttl_seconds=60)
    clock.now += 59
    assert store.get("g-00000001") is not None
    clock.now += 1
    assert store.get("g-00000001") is None
    assert len(store) == 0


def test_storing_again_restarts_the_clock() -> None:
    clock = FakeClock()
    store = MemoryStore(clock=clock)
    game = make_game()
    store.put(game, ttl_seconds=60)
    clock.now += 50
    store.put(game, ttl_seconds=60)
    clock.now += 50
    assert store.get(game.game_id) is game


def test_delete() -> None:
    store = MemoryStore()
    store.put(make_game(), ttl_seconds=60)
    store.delete("g-00000001")
    store.delete("g-00000001")  # deleting twice is fine
    assert store.get("g-00000001") is None


def test_a_full_store_refuses_new_games_until_some_expire() -> None:
    clock = FakeClock()
    store = MemoryStore(max_games=2, clock=clock)
    store.put(make_game("g-1"), ttl_seconds=60)
    store.put(make_game("g-2"), ttl_seconds=60)
    with pytest.raises(FairRandomError, match="too many open games"):
        store.put(make_game("g-3"), ttl_seconds=60)
    store.put(make_game("g-2"), ttl_seconds=60)  # updating a stored game is fine
    clock.now += 60
    store.put(make_game("g-3"), ttl_seconds=60)
    assert len(store) == 1


@pytest.mark.parametrize("max_games", [0, -1, True])
def test_max_games_must_be_positive(max_games: int) -> None:
    with pytest.raises(ConfigError, match="max_games"):
        MemoryStore(max_games=max_games)


def test_repr_hides_the_secret_and_the_nonce() -> None:
    game = make_game(secret=987654321)
    text = repr(game)
    assert "987654321" not in text
    assert "secret=<hidden>" in text
    assert "nonce=<hidden>" in text
    assert str(game) == text


def test_new_games_are_active() -> None:
    assert make_game().state is GameState.ACTIVE


def test_many_threads_at_once() -> None:
    store = MemoryStore()

    def worker(first: int) -> None:
        for number in range(first, first + 500):
            store.put(make_game(f"g-{number}"), ttl_seconds=60)
            store.get(f"g-{number}")

    threads = [threading.Thread(target=worker, args=(n * 500,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(store) == 4_000
```

- [ ] **Step 3: Run the store tests to see them fail**

Run: `uv run pytest tests/unit/test_store.py -v`
Expected: a collection error, `ModuleNotFoundError: No module named 'fair_random.core.store'`.

- [ ] **Step 4: Write the store**

`src/fair_random/core/store.py`. One lock guards the dictionary, so a web server's threads can share the store:

```python
"""Where secret games live: outside the model's context, with a time limit."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from fair_random.core.commit import Commitment
from fair_random.errors import ConfigError, FairRandomError

__all__ = [
    "DEFAULT_MAX_GAMES",
    "DEFAULT_TTL_SECONDS",
    "GameState",
    "MemoryStore",
    "SecretGame",
    "SecretStore",
]

DEFAULT_TTL_SECONDS = 86_400
DEFAULT_MAX_GAMES = 10_000


class GameState(str, Enum):
    """A stored game is active until the right guess, then solved until revealed."""

    ACTIVE = "active"
    SOLVED = "solved"


@dataclass(eq=False, repr=False)
class SecretGame:
    """One guessing game. ``secret`` and ``nonce`` never leave the store before reveal."""

    game_id: str
    owner: str
    low: int
    high: int
    secret: int
    nonce: bytes
    commitment: Commitment
    guesses: int = 0
    state: GameState = GameState.ACTIVE

    def __repr__(self) -> str:
        return (
            f"SecretGame(game_id={self.game_id!r}, owner={self.owner!r}, low={self.low}, "
            f"high={self.high}, guesses={self.guesses}, state={self.state.value!r}, "
            "secret=<hidden>, nonce=<hidden>)"
        )


class SecretStore(Protocol):
    """Storage for secret games. Implementations must be safe to call from many threads."""

    def put(self, game: SecretGame, ttl_seconds: int) -> None: ...

    def get(self, game_id: str) -> SecretGame | None: ...

    def delete(self, game_id: str) -> None: ...


class MemoryStore:
    """An in-memory SecretStore with a time limit per game and a cap on open games."""

    def __init__(
        self,
        *,
        max_games: int = DEFAULT_MAX_GAMES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if isinstance(max_games, bool) or not isinstance(max_games, int) or max_games < 1:
            raise ConfigError("max_games must be a positive integer")
        self._games: dict[str, tuple[SecretGame, float]] = {}
        self._max_games = max_games
        self._clock = clock
        self._lock = threading.Lock()

    def put(self, game: SecretGame, ttl_seconds: int) -> None:
        """Store ``game`` until ``ttl_seconds`` from now. Storing it again restarts the clock."""
        with self._lock:
            now = self._clock()
            self._drop_expired(now)
            if game.game_id not in self._games and len(self._games) >= self._max_games:
                raise FairRandomError(
                    f"too many open games (limit {self._max_games}); try again later"
                )
            self._games[game.game_id] = (game, now + ttl_seconds)

    def get(self, game_id: str) -> SecretGame | None:
        """The game, or None when it does not exist or has expired."""
        with self._lock:
            entry = self._games.get(game_id)
            if entry is None:
                return None
            game, expires_at = entry
            if self._clock() >= expires_at:
                del self._games[game_id]
                return None
            return game

    def delete(self, game_id: str) -> None:
        with self._lock:
            self._games.pop(game_id, None)

    def __len__(self) -> int:
        with self._lock:
            self._drop_expired(self._clock())
            return len(self._games)

    def _drop_expired(self, now: float) -> None:
        for game_id in [gid for gid, (_, expires_at) in self._games.items() if now >= expires_at]:
            del self._games[game_id]
```

- [ ] **Step 5: Run the store tests to see them pass**

Run: `uv run pytest tests/unit/test_store.py -v`
Expected: `12 passed`

- [ ] **Step 6: Write the failing game tests**

`tests/unit/test_games.py`. `FixedSource(41)` makes the secret `LOW + 41`, so the tests know it in advance:

```python
"""Tests for secret number games."""

from __future__ import annotations

import re

import pytest

from fair_random.core.commit import verify
from fair_random.core.games import SecretGames
from fair_random.core.sources import SeededSource
from fair_random.core.store import MemoryStore
from fair_random.errors import ConfigError, FairRandomError, GameNotFoundError
from tests.helpers import FakeClock, FixedSource

LOW = 10**12  # a secret this long cannot turn up in a hex digest by chance
SECRET = LOW + 41  # what FixedSource(41) draws from LOW to LOW + 99


@pytest.fixture
def games() -> SecretGames:
    return SecretGames(FixedSource(41), MemoryStore())


def start(games: SecretGames, owner: str = "alice") -> str:
    return games.start(owner, LOW, LOW + 99).game_id


def test_start_shows_only_the_id_the_range_and_the_commitment(games: SecretGames) -> None:
    started = games.start("alice", LOW, LOW + 99)
    assert re.fullmatch(r"g-[0-9a-f]{8}", started.game_id)
    assert (started.low, started.high) == (LOW, LOW + 99)
    assert len(started.commitment.digest_hex) == 64
    assert str(SECRET) not in repr(started)


def test_hints_and_guess_count(games: SecretGames) -> None:
    game_id = start(games)
    assert games.check_guess("alice", game_id, LOW).result == "higher"
    assert games.check_guess("alice", game_id, LOW + 99).result == "lower"
    result = games.check_guess("alice", game_id, SECRET)
    assert (result.result, result.guesses) == ("correct", 3)
    assert str(SECRET) not in repr(result)


def test_reveal_proves_the_secret(games: SecretGames) -> None:
    started = games.start("alice", LOW, LOW + 99)
    games.check_guess("alice", started.game_id, SECRET)
    reveal, commitment = games.reveal("alice", started.game_id)
    assert reveal.value == SECRET
    assert commitment == started.commitment
    assert verify(commitment, reveal)
    assert reveal.context == {"game_id": started.game_id, "low": LOW, "high": LOW + 99}


def test_a_player_can_give_up(games: SecretGames) -> None:
    game_id = start(games)
    reveal, _ = games.reveal("alice", game_id)
    assert reveal.value == SECRET


def test_reveal_ends_the_game(games: SecretGames) -> None:
    game_id = start(games)
    games.reveal("alice", game_id)
    with pytest.raises(GameNotFoundError):
        games.reveal("alice", game_id)
    with pytest.raises(GameNotFoundError):
        games.check_guess("alice", game_id, SECRET)


def test_no_guesses_after_the_right_one(games: SecretGames) -> None:
    game_id = start(games)
    games.check_guess("alice", game_id, SECRET)
    with pytest.raises(FairRandomError, match="already solved"):
        games.check_guess("alice", game_id, SECRET)


def test_games_belong_to_their_owner(games: SecretGames) -> None:
    game_id = start(games, owner="alice")
    with pytest.raises(GameNotFoundError, match="no open game"):
        games.check_guess("mallory", game_id, SECRET)
    with pytest.raises(GameNotFoundError, match="no open game"):
        games.reveal("mallory", game_id)


@pytest.mark.parametrize("guess", [LOW - 1, LOW + 100, True])
def test_bad_guesses_are_refused_and_not_counted(games: SecretGames, guess: int) -> None:
    game_id = start(games)
    with pytest.raises(ConfigError, match="guess must be"):
        games.check_guess("alice", game_id, guess)
    assert games.check_guess("alice", game_id, SECRET).guesses == 1


def test_games_expire() -> None:
    clock = FakeClock()
    games = SecretGames(FixedSource(41), MemoryStore(clock=clock), ttl_seconds=60)
    game_id = start(games)
    clock.now += 60
    with pytest.raises(GameNotFoundError, match="expired"):
        games.check_guess("alice", game_id, SECRET)


@pytest.mark.parametrize("ttl", [0, -5, True])
def test_ttl_must_be_positive(ttl: int) -> None:
    with pytest.raises(ConfigError, match="ttl_seconds"):
        SecretGames(FixedSource(0), MemoryStore(), ttl_seconds=ttl)


def test_low_above_high_is_refused(games: SecretGames) -> None:
    with pytest.raises(ConfigError, match="must not be greater"):
        games.start("alice", 10, 1)


def test_game_ids_are_unique(seeded: SeededSource) -> None:
    games = SecretGames(seeded, MemoryStore())
    ids = {games.start("alice", 1, 10).game_id for _ in range(500)}
    assert len(ids) == 500
```

- [ ] **Step 7: Run the game tests to see them fail**

Run: `uv run pytest tests/unit/test_games.py -v`
Expected: a collection error, `ModuleNotFoundError: No module named 'fair_random.core.games'`.

- [ ] **Step 8: Write the games service**

`src/fair_random/core/games.py`:

```python
"""Secret number games: the model hosts the game but never sees the number."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Literal

from fair_random.core.commit import Commitment, JSONValue, Reveal, commit
from fair_random.core.draws import random_int
from fair_random.core.sources import EntropySource
from fair_random.core.store import DEFAULT_TTL_SECONDS, GameState, SecretGame, SecretStore
from fair_random.errors import ConfigError, FairRandomError, GameNotFoundError

__all__ = ["GuessResult", "SecretGames", "StartedGame"]

GuessOutcome = Literal["higher", "lower", "correct"]


@dataclass(frozen=True)
class StartedGame:
    """What the model may see when a game starts: no secret, only its commitment."""

    game_id: str
    low: int
    high: int
    commitment: Commitment


@dataclass(frozen=True)
class GuessResult:
    """``result`` is "higher" when the secret is higher than the guess."""

    game_id: str
    result: GuessOutcome
    guesses: int


class SecretGames:
    """Starts games, checks guesses and reveals secrets, for many owners at once."""

    def __init__(
        self,
        source: EntropySource,
        store: SecretStore,
        *,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> None:
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or ttl_seconds <= 0:
            raise ConfigError("ttl_seconds must be a positive integer")
        self._source = source
        self._store = store
        self._ttl = ttl_seconds
        self._lock = threading.Lock()

    def start(self, owner: str, low: int, high: int) -> StartedGame:
        """Draw a secret from ``low`` to ``high``, store it, and return its commitment."""
        secret = random_int(self._source, low, high)[0]
        with self._lock:
            game_id = self._new_id()
            commitment, reveal = commit(self._source, secret, _context(game_id, low, high))
            game = SecretGame(
                game_id=game_id,
                owner=owner,
                low=low,
                high=high,
                secret=secret,
                nonce=bytes.fromhex(reveal.nonce_hex),
                commitment=commitment,
            )
            self._store.put(game, self._ttl)
        return StartedGame(game_id=game_id, low=low, high=high, commitment=commitment)

    def check_guess(self, owner: str, game_id: str, guess: int) -> GuessResult:
        """Compare ``guess`` with the secret without revealing it."""
        if isinstance(guess, bool) or not isinstance(guess, int):
            raise ConfigError(f"guess must be an integer, got {guess!r}")
        with self._lock:
            game = self._load(owner, game_id)
            if game.state is not GameState.ACTIVE:
                raise FairRandomError(f"game {game_id} is already solved; reveal it for the proof")
            if not game.low <= guess <= game.high:
                raise ConfigError(f"guess must be from {game.low} to {game.high}, got {guess}")
            game.guesses += 1
            result: GuessOutcome
            if guess < game.secret:
                result = "higher"
            elif guess > game.secret:
                result = "lower"
            else:
                result = "correct"
                game.state = GameState.SOLVED
            self._store.put(game, self._ttl)
            return GuessResult(game_id=game_id, result=result, guesses=game.guesses)

    def reveal(self, owner: str, game_id: str) -> tuple[Reveal, Commitment]:
        """End the game and return the secret with its proof. The game is deleted."""
        with self._lock:
            game = self._load(owner, game_id)
            self._store.delete(game_id)
        reveal = Reveal(
            value=game.secret,
            nonce_hex=game.nonce.hex(),
            context=_context(game.game_id, game.low, game.high),
        )
        return reveal, game.commitment

    def _load(self, owner: str, game_id: str) -> SecretGame:
        game = self._store.get(game_id)
        if game is None or game.owner != owner:
            raise GameNotFoundError(f"no open game {game_id!r}; it may have expired")
        return game

    def _new_id(self) -> str:
        while True:
            game_id = "g-" + self._source.token_bytes(4).hex()
            if self._store.get(game_id) is None:
                return game_id


def _context(game_id: str, low: int, high: int) -> dict[str, JSONValue]:
    return {"game_id": game_id, "low": low, "high": high}
```

- [ ] **Step 9: Run the game tests to see them pass**

Run: `uv run pytest tests/unit/test_games.py -v`
Expected: `16 passed`

- [ ] **Step 10: Run every gate**

Run: `uv run ruff format && uv run ruff check && uv run mypy && uv run pytest --cov`
Expected:
- ruff format: `22 files left unchanged`
- ruff check: `All checks passed!`
- mypy: `Success: no issues found in 22 source files`
- pytest: `112 passed`, then `Required test coverage of 90% reached.`

- [ ] **Step 11: Commit**

```bash
git add src/fair_random/core/store.py src/fair_random/core/games.py tests/helpers.py tests/unit/test_store.py tests/unit/test_games.py
git commit -m "feat(core): add the secret store and secret number games" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 5: Ledger, receipts and the per-turn draw cap

**Files:**
- Create: `src/fair_random/core/ledger.py`
- Test: `tests/unit/test_ledger.py`

**Interfaces:**
- Consumes: `ConfigError`, `DrawLimitError` (Task 1).
- Produces, in `fair_random.core.ledger`:
  - `DEFAULT_MAX_DRAWS_PER_TURN = 8` and `MAX_KEPT_RECEIPTS = 10_000`.
  - `Receipt`: a frozen dataclass with `receipt_id: str` (`r-` plus 8 hex digits), `turn_id: str` (`t-` plus 8 hex digits), `sequence: int` (from 1 within the turn), `tool: str`, `args: Mapping[str, Any]` (a copy), `values: tuple[Any, ...]`, `source: str`, `drawn_at: datetime` (UTC) and `relay_ok: bool | None = None`.
  - `Ledger(max_draws_per_turn: int = 8, *, on_draw: Callable[[Receipt], None] | None = None, clock: Callable[[], datetime] = <UTC now>)`, with the attribute `max_draws_per_turn`, plus `begin_turn() -> Turn`, `receipts() -> list[Receipt]` (a copy, oldest first, keeping the newest 10,000) and `now() -> datetime`. A cap below 1 raises `ConfigError`.
  - `Turn`, with:
    - `turn_id: str`, plus the properties `draws -> list[Receipt]` and `remaining -> int`.
    - `require_capacity() -> None`: raises `DrawLimitError("draw limit reached (N per turn); use the results you already have")`.
    - `record(tool: str, args: Mapping[str, Any], values: Sequence[Any], source: str) -> Receipt`: checks capacity first, then calls `on_draw`.
    - `mark_relay(ok: bool) -> None`: sets `relay_ok` on this turn's receipts, in the turn and in the ledger.

- [ ] **Step 1: Write the failing ledger tests**

`tests/unit/test_ledger.py`:

```python
"""Tests for the ledger, its receipts and the per-turn draw cap."""

from __future__ import annotations

import re
import threading
from datetime import datetime, timezone

import pytest

from fair_random.core.ledger import MAX_KEPT_RECEIPTS, Ledger, Receipt
from fair_random.errors import ConfigError, DrawLimitError

NOON = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def test_receipts_record_each_draw_in_order() -> None:
    ledger = Ledger(clock=lambda: NOON)
    turn = ledger.begin_turn()
    first = turn.record("random_int", {"low": 1, "high": 50}, [23], "os")
    second = turn.record("coin_flip", {"count": 1}, ["heads"], "os")
    assert (first.sequence, second.sequence) == (1, 2)
    assert first.turn_id == second.turn_id == turn.turn_id
    assert first.values == (23,)
    assert first.source == "os"
    assert first.drawn_at == NOON
    assert first.relay_ok is None
    assert ledger.receipts() == [first, second]
    assert turn.draws == [first, second]


def test_ids_are_short_and_prefixed() -> None:
    turn = Ledger().begin_turn()
    receipt = turn.record("coin_flip", {}, ["tails"], "os")
    assert re.fullmatch(r"t-[0-9a-f]{8}", turn.turn_id)
    assert re.fullmatch(r"r-[0-9a-f]{8}", receipt.receipt_id)


def test_the_cap_stops_a_turn_from_drawing_again() -> None:
    ledger = Ledger(max_draws_per_turn=2)
    turn = ledger.begin_turn()
    turn.record("coin_flip", {}, ["heads"], "os")
    turn.require_capacity()
    turn.record("coin_flip", {}, ["tails"], "os")
    assert turn.remaining == 0
    with pytest.raises(DrawLimitError, match="use the results you already have"):
        turn.require_capacity()
    with pytest.raises(DrawLimitError):
        turn.record("coin_flip", {}, ["heads"], "os")
    assert len(ledger.receipts()) == 2


def test_each_turn_has_its_own_cap() -> None:
    ledger = Ledger(max_draws_per_turn=1)
    ledger.begin_turn().record("coin_flip", {}, ["heads"], "os")
    assert ledger.begin_turn().remaining == 1


def test_the_default_cap_is_eight() -> None:
    assert Ledger().max_draws_per_turn == 8


@pytest.mark.parametrize("cap", [0, -3, True])
def test_the_cap_must_be_positive(cap: int) -> None:
    with pytest.raises(ConfigError, match="max_draws_per_turn"):
        Ledger(max_draws_per_turn=cap)


def test_on_draw_sees_every_receipt() -> None:
    seen: list[Receipt] = []
    turn = Ledger(on_draw=seen.append).begin_turn()
    receipt = turn.record("roll_dice", {"sides": 6, "count": 1}, [4], "os")
    assert seen == [receipt]


def test_mark_relay_updates_only_this_turn() -> None:
    ledger = Ledger()
    other = ledger.begin_turn().record("coin_flip", {}, ["heads"], "os")
    turn = ledger.begin_turn()
    turn.record("random_int", {}, [5], "os")
    turn.mark_relay(False)
    assert [receipt.relay_ok for receipt in turn.draws] == [False]
    assert [receipt.relay_ok for receipt in ledger.receipts()] == [None, False]
    assert ledger.receipts()[0] == other


def test_receipts_returns_a_copy() -> None:
    ledger = Ledger()
    ledger.begin_turn().record("coin_flip", {}, ["heads"], "os")
    ledger.receipts().clear()
    assert len(ledger.receipts()) == 1


def test_args_are_copied() -> None:
    args = {"count": 1}
    receipt = Ledger().begin_turn().record("coin_flip", args, ["heads"], "os")
    args["count"] = 99
    assert receipt.args == {"count": 1}


def test_only_the_newest_receipts_are_kept() -> None:
    ledger = Ledger(max_draws_per_turn=1)
    for _ in range(MAX_KEPT_RECEIPTS + 5):
        ledger.begin_turn().record("coin_flip", {}, ["heads"], "os")
    assert len(ledger.receipts()) == MAX_KEPT_RECEIPTS


def test_many_threads_at_once() -> None:
    ledger = Ledger(max_draws_per_turn=100)

    def worker() -> None:
        turn = ledger.begin_turn()
        for _ in range(100):
            turn.record("coin_flip", {}, ["heads"], "os")

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(ledger.receipts()) == 800
```

- [ ] **Step 2: Run the ledger tests to see them fail**

Run: `uv run pytest tests/unit/test_ledger.py -v`
Expected: a collection error, `ModuleNotFoundError: No module named 'fair_random.core.ledger'`.

- [ ] **Step 3: Write the ledger**

`src/fair_random/core/ledger.py`:

```python
"""Receipts for every draw, and the per-turn cap that stops re-rolling."""

from __future__ import annotations

import secrets
import threading
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any

from fair_random.errors import ConfigError, DrawLimitError

__all__ = ["DEFAULT_MAX_DRAWS_PER_TURN", "MAX_KEPT_RECEIPTS", "Ledger", "Receipt", "Turn"]

DEFAULT_MAX_DRAWS_PER_TURN = 8
MAX_KEPT_RECEIPTS = 10_000


@dataclass(frozen=True)
class Receipt:
    """A record of one draw. It never holds a secret that has not been revealed."""

    receipt_id: str
    turn_id: str
    sequence: int
    tool: str
    args: Mapping[str, Any]
    values: tuple[Any, ...]
    source: str
    drawn_at: datetime
    relay_ok: bool | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Ledger:
    """Keeps the most recent receipts (up to 10,000) and hands out turns."""

    def __init__(
        self,
        max_draws_per_turn: int = DEFAULT_MAX_DRAWS_PER_TURN,
        *,
        on_draw: Callable[[Receipt], None] | None = None,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        if (
            isinstance(max_draws_per_turn, bool)
            or not isinstance(max_draws_per_turn, int)
            or max_draws_per_turn < 1
        ):
            raise ConfigError("max_draws_per_turn must be a positive integer")
        self.max_draws_per_turn = max_draws_per_turn
        self._on_draw = on_draw
        self._clock = clock
        self._receipts: deque[Receipt] = deque(maxlen=MAX_KEPT_RECEIPTS)
        self._lock = threading.Lock()

    def begin_turn(self) -> Turn:
        """Start a turn: one create() call, including every tool-call round inside it."""
        return Turn(self, "t-" + secrets.token_hex(4))

    def receipts(self) -> list[Receipt]:
        """A copy of the kept receipts, oldest first."""
        with self._lock:
            return list(self._receipts)

    def now(self) -> datetime:
        return self._clock()

    def _add(self, receipt: Receipt) -> None:
        with self._lock:
            self._receipts.append(receipt)
        if self._on_draw is not None:
            self._on_draw(receipt)

    def _swap(self, old: Receipt, new: Receipt) -> None:
        with self._lock:
            for index, kept in enumerate(self._receipts):
                if kept.receipt_id == old.receipt_id:
                    self._receipts[index] = new
                    return


class Turn:
    """The draws made during one turn."""

    def __init__(self, ledger: Ledger, turn_id: str) -> None:
        self._ledger = ledger
        self.turn_id = turn_id
        self._draws: list[Receipt] = []

    @property
    def draws(self) -> list[Receipt]:
        return list(self._draws)

    @property
    def remaining(self) -> int:
        return self._ledger.max_draws_per_turn - len(self._draws)

    def require_capacity(self) -> None:
        """Raise DrawLimitError when this turn has used every allowed draw."""
        if self.remaining <= 0:
            raise DrawLimitError(
                f"draw limit reached ({self._ledger.max_draws_per_turn} per turn); "
                "use the results you already have"
            )

    def record(
        self, tool: str, args: Mapping[str, Any], values: Sequence[Any], source: str
    ) -> Receipt:
        """Record one draw and return its receipt."""
        self.require_capacity()
        receipt = Receipt(
            receipt_id="r-" + secrets.token_hex(4),
            turn_id=self.turn_id,
            sequence=len(self._draws) + 1,
            tool=tool,
            args=dict(args),
            values=tuple(values),
            source=source,
            drawn_at=self._ledger.now(),
        )
        self._draws.append(receipt)
        self._ledger._add(receipt)
        return receipt

    def mark_relay(self, ok: bool) -> None:
        """Store the relay check's verdict on every receipt of this turn."""
        updated = [replace(receipt, relay_ok=ok) for receipt in self._draws]
        for old, new in zip(self._draws, updated, strict=True):
            self._ledger._swap(old, new)
        self._draws = updated
```

- [ ] **Step 4: Run the ledger tests to see them pass**

Run: `uv run pytest tests/unit/test_ledger.py -v`
Expected: `14 passed`

- [ ] **Step 5: Run every gate**

Run: `uv run ruff format && uv run ruff check && uv run mypy && uv run pytest --cov`
Expected:
- ruff format: `24 files left unchanged`
- ruff check: `All checks passed!`
- mypy: `Success: no issues found in 24 source files`
- pytest: `126 passed`, then `Required test coverage of 90% reached.`

- [ ] **Step 6: Commit**

```bash
git add src/fair_random/core/ledger.py tests/unit/test_ledger.py
git commit -m "feat(core): add the ledger, receipts and per-turn draw cap" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 6: Intent detector

**Files:**
- Create: `src/fair_random/core/intent.py`
- Test: `tests/unit/test_intent.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces, in `fair_random.core.intent`:
  - `IntentKind = Literal["number", "coin", "dice", "shuffle", "pick", "secret_game", "none"]`.
  - `FORCE_THRESHOLD = 0.8`, `NUDGE_THRESHOLD = 0.4` and `MAX_CHARS = 4_000`.
  - `Intent(kind: IntentKind, confidence: float, params: dict[str, int] = {})`: a frozen dataclass.
  - `detect(message: str) -> Intent`: scores only the last 4,000 characters. `number` intents carry `{"low": int, "high": int}` when the message gives a range with low not above high. `dice` intents carry `{"count": int, "sides": int}`. Every other intent has empty params.
  - Words that ask for judgement ("best", "good", "recommend" and similar) turn a `number` or `pick` intent into `Intent("none", 0.2)`, unless the message also says "random", "at random", "fairly", "unbiased" or "arbitrary". Such a word also lifts a `pick` intent to at least 0.85.

- [ ] **Step 1: Write the failing intent tests**

`tests/unit/test_intent.py`. The first table repeats the illustrative scores in `docs/flows.md` section 7. The last test feeds the detector long runs of words and digits, and fails if any of them takes 0.1 seconds:

```python
"""Tests for the intent detector."""

from __future__ import annotations

import time

import pytest

from fair_random.core.intent import (
    FORCE_THRESHOLD,
    MAX_CHARS,
    NUDGE_THRESHOLD,
    Intent,
    IntentKind,
    detect,
)


@pytest.mark.parametrize(
    ("message", "kind", "confidence", "params"),
    [
        ("Pick a random number between 1 and 50", "number", 0.95, {"low": 1, "high": 50}),
        ("Flip a coin", "coin", 0.95, {}),
        ("Roll 2d6", "dice", 0.9, {"count": 2, "sides": 6}),
        ("Shuffle these names: Ana, Ben, Tom", "shuffle", 0.9, {}),
        ("Who should go first, Ana or Ben?", "pick", 0.6, {}),
        ("Think of a number and I'll guess it", "secret_game", 0.9, {}),
        ("Pick a good name for my cat", "none", 0.2, {}),
    ],
)
def test_the_examples_in_the_design(
    message: str, kind: IntentKind, confidence: float, params: dict[str, int]
) -> None:
    assert detect(message) == Intent(kind, confidence, params)


def band(confidence: float) -> str:
    if confidence >= FORCE_THRESHOLD:
        return "force"
    if confidence >= NUDGE_THRESHOLD:
        return "nudge"
    return "none"


@pytest.mark.parametrize(
    ("message", "kind", "expected_band"),
    [
        ("heads or tails?", "coin", "force"),
        ("roll a die", "dice", "force"),
        ("Randomly choose one of these: pizza, tacos", "pick", "force"),
        ("Pick a winner from the list", "pick", "force"),
        ("Choose the best restaurant at random", "pick", "force"),
        ("Flip a coin to pick the best option", "coin", "force"),
        ("Who goes first, Ana or Ben? Decide fairly.", "pick", "force"),
        ("Choose one for me, fairly", "pick", "force"),
        ("Let's play a guessing game", "secret_game", "nudge"),
        ("Can you pick up milk on the way home?", "none", "none"),
        ("What is the capital of France?", "none", "none"),
        ("Name the number of planets in the solar system", "none", "none"),
        ("Give me a nice number for the report", "none", "none"),
        ("Which framework is better?", "none", "none"),
        ("", "none", "none"),
    ],
)
def test_kinds_and_bands(message: str, kind: IntentKind, expected_band: str) -> None:
    intent = detect(message)
    assert (intent.kind, band(intent.confidence)) == (kind, expected_band)


@pytest.mark.parametrize(
    ("message", "params"),
    [
        ("Give me a number from one to one hundred", {"low": 1, "high": 100}),
        ("pick a number between twenty-five and 1,000", {"low": 25, "high": 1000}),
        ("random number from -5 to 5", {"low": -5, "high": 5}),
        ("random number 1\u201310", {"low": 1, "high": 10}),
        ("Pick a number between 50 and 1", {}),
        ("roll a d20", {"count": 1, "sides": 20}),
        ("roll 0d6", {}),
    ],
)
def test_params(message: str, params: dict[str, int]) -> None:
    assert detect(message).params == params


def test_only_the_end_of_a_long_message_counts() -> None:
    assert detect("Flip a coin. " + "x" * MAX_CHARS).kind == "none"


@pytest.mark.parametrize(
    "message",
    [
        "pick " * 50_000 + "1" * 5_000 + " d" * 5_000 + "-1" * 2_000,
        "random number " + "1" * 3_980,  # one long run of digits inside the window
        "roll " + "1" * 3_990 + "d",
    ],
)
def test_hostile_messages_stay_fast(message: str) -> None:
    start = time.perf_counter()
    detect(message)
    assert time.perf_counter() - start < 0.1
```

- [ ] **Step 2: Run the intent tests to see them fail**

Run: `uv run pytest tests/unit/test_intent.py -v`
Expected: a collection error, `ModuleNotFoundError: No module named 'fair_random.core.intent'`.

- [ ] **Step 3: Write the intent detector**

`src/fair_random/core/intent.py`. Each rule is a bounded regular expression with a score. The highest-scoring match wins, then the judgement and randomness words adjust the result. Number words up to "thousand" become digits before the range is read:

```python
"""A rule-based guess at whether a message asks for randomness. It makes no model calls."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

__all__ = ["FORCE_THRESHOLD", "MAX_CHARS", "NUDGE_THRESHOLD", "Intent", "IntentKind", "detect"]

IntentKind = Literal["number", "coin", "dice", "shuffle", "pick", "secret_game", "none"]

FORCE_THRESHOLD = 0.8
NUDGE_THRESHOLD = 0.4
MAX_CHARS = 4_000


@dataclass(frozen=True)
class Intent:
    """The most likely kind of request, a confidence from 0 to 1, and any parameters found."""

    kind: IntentKind
    confidence: float
    params: dict[str, int] = field(default_factory=dict)


_NUMBER = r"\b(?:numbers?|integers?|digits?)\b(?! of)"
_PICK_VERB = r"\b(?:pick|choose|select|draw)\b"
_RULES: tuple[tuple[IntentKind, re.Pattern[str], float], ...] = (
    ("secret_game", re.compile(r"\bthink of a (?:random |secret )?number\b"), 0.9),
    (
        "secret_game",
        re.compile(r"\b(?:number guessing game|guess (?:the|my|your|a) number)\b"),
        0.9,
    ),
    ("secret_game", re.compile(r"\bguessing game\b"), 0.6),
    ("coin", re.compile(r"\b(?:flip|toss)\b.{0,30}\bcoins?\b"), 0.95),
    ("coin", re.compile(r"\b(?:coin (?:flip|toss)|heads or tails)\b"), 0.95),
    ("dice", re.compile(r"\broll\b.{0,30}(?:\bdice\b|\bdie\b|\b\d*d\d+\b)"), 0.9),
    ("dice", re.compile(r"\b\d*d\d+\b"), 0.5),
    ("shuffle", re.compile(r"\b(?:shuffle|randomi[sz]e (?:the )?order|random order)\b"), 0.9),
    ("number", re.compile(r"\brandom (?:whole )?" + _NUMBER), 0.95),
    (
        "number",
        re.compile(r"\b(?:pick|choose|give me|generate|select|name|draw)\b.{0,30}" + _NUMBER),
        0.85,
    ),
    ("pick", re.compile(_PICK_VERB + r".{0,40}\b(?:winners?|at random|randomly)\b"), 0.9),
    ("pick", re.compile(r"\b(?:randomly|at random)\b.{0,20}" + _PICK_VERB), 0.9),
    (
        "pick",
        re.compile(
            r"\b(?:who|which one|which of)\b.{0,40}"
            r"\b(?:should|goes|go|gets|wins)\b.{0,40}\bor\b"
        ),
        0.6,
    ),
    ("pick", re.compile(r"\b(?:pick|choose|select)\b"), 0.3),
)
# "Pick a good name" asks for judgement, not a draw. Coins, dice and shuffles are always random.
_JUDGEMENT = re.compile(
    r"\b(?:best|good|great|nice|favou?rite|recommend|suggest|ideal|perfect|smart|clever)\b"
)
_JUDGEMENT_KINDS = ("number", "pick")
_RANDOM_WORD = re.compile(r"\b(?:random(?:ly)?|at random|fair(?:ly)?|unbiased|arbitrary)\b")

_ONES = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_TEENS = (
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_UNITS = {word: value for value, word in enumerate(_ONES, start=1)}
_WORDS = {
    "zero": 0,
    **_UNITS,
    **{word: value for value, word in enumerate(_TEENS, start=10)},
    **{word: 10 * value for value, word in enumerate(_TENS, start=2)},
    "hundred": 100,
    "thousand": 1000,
}
_COMPOUND = re.compile(r"\b(" + "|".join(_TENS) + r")[- ](" + "|".join(_UNITS) + r")\b")
_SIMPLE = re.compile(r"\b(" + "|".join(_WORDS) + r")\b")
_MULTIPLY = re.compile(r"\b(\d+) (100|1000)\b")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
# A range starts at the beginning of a number, so a long run of digits is scanned once.
_RANGE = re.compile(r"(?<![\d-])(-?\d+)\s*(?:-|\u2013|\u2014|to|and|through)\s*(-?\d+)")
_DICE = re.compile(r"\b(\d*)d(\d+)\b")


def detect(message: str) -> Intent:
    """Score ``message`` (only its last 4,000 characters) and return the most likely Intent."""
    text = " ".join(message[-MAX_CHARS:].lower().split())
    kind: IntentKind = "none"
    score = 0.0
    for rule_kind, pattern, rule_score in _RULES:
        if rule_score > score and pattern.search(text):
            kind, score = rule_kind, rule_score
    has_random_word = _RANDOM_WORD.search(text) is not None
    if kind == "pick" and has_random_word and score < 0.85:
        score = 0.85
    if kind in _JUDGEMENT_KINDS and not has_random_word and _JUDGEMENT.search(text):
        return Intent("none", 0.2)
    if kind == "pick" and score < NUDGE_THRESHOLD:
        return Intent("none", score)  # a bare "pick" is too weak to count
    return Intent(kind, score, _params(kind, text))


def _params(kind: IntentKind, text: str) -> dict[str, int]:
    if kind == "number":
        match = _RANGE.search(_to_digits(text))
        if match:
            low, high = int(match[1]), int(match[2])
            if low <= high:
                return {"low": low, "high": high}
    if kind == "dice":
        match = _DICE.search(text)
        if match:
            count = int(match[1]) if match[1] else 1
            sides = int(match[2])
            if count >= 1 and sides >= 2:
                return {"count": count, "sides": sides}
    return {}


def _to_digits(text: str) -> str:
    text = _THOUSANDS.sub("", text)
    text = _COMPOUND.sub(lambda m: str(_WORDS[m[1]] + _UNITS[m[2]]), text)
    text = _SIMPLE.sub(lambda m: str(_WORDS[m[1]]), text)
    return _MULTIPLY.sub(lambda m: str(int(m[1]) * int(m[2])), text)
```

- [ ] **Step 4: Run the intent tests to see them pass**

Run: `uv run pytest tests/unit/test_intent.py -v`
Expected: `33 passed`

- [ ] **Step 5: Run every gate**

Run: `uv run ruff format && uv run ruff check && uv run mypy && uv run pytest --cov`
Expected:
- ruff format: `26 files left unchanged`
- ruff check: `All checks passed!`
- mypy: `Success: no issues found in 26 source files`
- pytest: `159 passed`, then `Required test coverage of 90% reached.`

- [ ] **Step 6: Commit**

```bash
git add src/fair_random/core/intent.py tests/unit/test_intent.py
git commit -m "feat(core): add the rule-based intent detector" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 7: Relay check

**Files:**
- Create: `src/fair_random/core/relay.py`
- Test: `tests/unit/test_relay.py`

**Interfaces:**
- Consumes: `Ledger` and `Receipt` (Task 5).
- Produces, in `fair_random.core.relay`:
  - `RelayResult(ok: bool, missing: tuple[str, ...] = ())`: a frozen dataclass.
  - `check(reply: str, draws: Sequence[Receipt]) -> RelayResult`: normalizes the reply to NFC, then looks for each receipt's values:
    - `random_int` and `roll_dice` values must appear as whole numbers. "1,000" counts as 1000, "-5" is not 5, and "2.3" holds neither 2 nor 3.
    - `coin_flip` results and `pick` items must appear as whole words, in any case.
    - `shuffle` items must appear in the drawn order.
    - `start_secret_number` needs the game id in the reply.
    - Other tools are not checked.
  - Each entry in `missing` names one value, for example `"random_int value 23"`, `"coin_flip result tails"`, `"picked item Ana"`, `"shuffled order: Tom, Ana, Ben"` or `"game id g-7f3a9c1e"`.
  - `correction_note(result: RelayResult) -> str`: the retry note. It lists each missing entry on a `- ` line and ends its first paragraph with "Do not draw again."

- [ ] **Step 1: Write the failing relay tests**

`tests/unit/test_relay.py`:

```python
"""Tests for the relay check."""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any

import pytest

from fair_random.core.ledger import Ledger, Receipt
from fair_random.core.relay import RelayResult, check, correction_note


def receipt(tool: str, values: Sequence[Any], **args: Any) -> Receipt:
    return Ledger().begin_turn().record(tool, args, values, "os")


@pytest.mark.parametrize(
    ("reply", "ok"),
    [
        ("Your number is 23.", True),
        ("**23**", True),
        ("23", True),
        ("Your number is 123.", False),
        ("Your number is 2.3", False),
        ("Your number is 23.5", False),
        ("I picked 37", False),
    ],
)
def test_numbers_must_appear_as_whole_tokens(reply: str, ok: bool) -> None:
    assert check(reply, [receipt("random_int", [23])]).ok is ok


def test_thousands_separators_and_negative_numbers() -> None:
    draws = [receipt("random_int", [1000, -5])]
    assert check("Got 1,000 and -5.", draws).ok
    assert check("Got 1000 and -5", draws).ok
    assert not check("Got 1,000 and 5", draws).ok


def test_lists_without_spaces_and_ranges() -> None:
    assert check("Your numbers: 1,2,3", [receipt("random_int", [1, 2, 3])]).ok
    assert check("From 1-50 I drew 23", [receipt("random_int", [23])]).ok


def test_a_minus_sign_makes_a_different_number() -> None:
    assert not check("It is -5", [receipt("random_int", [5])]).ok


def test_a_number_inside_a_bigger_number_does_not_count() -> None:
    assert not check("about 1,000 people", [receipt("random_int", [1])]).ok
    assert not check("about 1,000.5 units", [receipt("random_int", [1])]).ok
    assert not check("It is 2.3", [receipt("random_int", [3])]).ok


def test_huge_numbers_in_a_reply_are_skipped() -> None:
    assert check("9" * 5_000 + " and 23", [receipt("random_int", [23])]).ok


def test_dice_use_the_number_rules() -> None:
    draws = [receipt("roll_dice", [4, 6])]
    assert check("You rolled 4 and 6", draws).ok
    assert not check("You rolled 4", draws).ok
    assert check("You rolled 4", [receipt("roll_dice", ["4"])]).ok  # a value stored as text


def test_coin_results_ignore_case() -> None:
    draws = [receipt("coin_flip", ["heads", "heads", "tails"])]
    assert check("Heads, heads, then TAILS!", draws).ok
    assert check("Heads twice", draws) == RelayResult(ok=False, missing=("coin_flip result tails",))


def test_picked_items() -> None:
    assert check("The winner is zo\u00cb!", [receipt("pick", ["Zo\u00eb"])]).ok
    assert not check("The winner is Bob", [receipt("pick", ["Ana"])]).ok
    assert not check("Banana", [receipt("pick", ["Ana"])]).ok  # only whole words count


def test_unicode_forms_are_normalised() -> None:
    decomposed = "Zoe\u0308"  # "e" followed by a combining diaeresis
    assert check(f"The winner is {decomposed}", [receipt("pick", ["Zo\u00eb"])]).ok


def test_shuffled_items_must_keep_their_order() -> None:
    draws = [receipt("shuffle", ["Tom", "Ana", "Ben"])]
    assert check("Order: 1. Tom 2. Ana 3. Ben", draws).ok
    assert not check("Order: Ana, Tom, Ben", draws).ok


def test_shuffles_with_repeated_items() -> None:
    draws = [receipt("shuffle", ["a", "b", "a"])]
    assert check("a, b, a", draws).ok
    assert not check("a, b", draws).ok


def test_a_secret_game_needs_its_id() -> None:
    draws = [receipt("start_secret_number", [], game_id="g-7f3a9c1e", low=1, high=100)]
    assert check("Game g-7f3a9c1e has started.", draws).ok
    assert check("Game started.", draws).missing == ("game id g-7f3a9c1e",)


def test_items_that_are_not_text_are_matched_as_json() -> None:
    assert check('picked {"name": "x"}', [receipt("pick", [{"name": "x"}])]).ok


def test_no_draws_is_fine() -> None:
    assert check("anything", []) == RelayResult(ok=True)


def test_other_tools_are_not_checked() -> None:
    assert check("", [receipt("check_guess", [])]).ok


def test_the_correction_note_lists_what_is_missing() -> None:
    note = correction_note(check("I picked 37", [receipt("random_int", [23])]))
    assert "- random_int value 23" in note
    assert "Do not draw again." in note


def test_large_draws_stay_fast() -> None:
    values = list(range(1_000))
    draws = [receipt("random_int", values) for _ in range(8)]
    reply = " ".join(str(value) for value in values)
    start = time.perf_counter()
    assert check(reply, draws).ok
    assert time.perf_counter() - start < 2.0
```

- [ ] **Step 2: Run the relay tests to see them fail**

Run: `uv run pytest tests/unit/test_relay.py -v`
Expected: a collection error, `ModuleNotFoundError: No module named 'fair_random.core.relay'`.

- [ ] **Step 3: Write the relay check**

`src/fair_random/core/relay.py`. The reply is split into whole numbers once per receipt, rather than searched once per value, so eight draws of 1,000 values take milliseconds:

```python
"""Checks that the model's reply contains every value drawn for it."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from fair_random.core.ledger import Receipt

__all__ = ["RelayResult", "check", "correction_note"]

# A whole number in text: "1,000" or "1000", maybe negative, not part of "2.5" or "123".
_NUMBER = re.compile(
    r"(?<![\d.])-?(?:\d{1,3}(?:,\d{3})+(?![\d,]|\.\d)|\d+(?!\d|\.\d|,\d{3}(?!\d)))"
)


@dataclass(frozen=True)
class RelayResult:
    """``ok`` is True when every drawn value appears. ``missing`` says which did not."""

    ok: bool
    missing: tuple[str, ...] = ()


def check(reply: str, draws: Sequence[Receipt]) -> RelayResult:
    """Look for each value of ``draws`` in ``reply``."""
    text = unicodedata.normalize("NFC", reply)
    missing: list[str] = []
    for receipt in draws:
        missing.extend(_missing(text, receipt))
    return RelayResult(ok=not missing, missing=tuple(missing))


def correction_note(result: RelayResult) -> str:
    """A note for one retry that lists the exact results the reply must state."""
    lines = "\n".join(f"- {item}" for item in result.missing)
    return (
        "Your reply did not state these drawn results exactly. Rewrite it so it states each "
        "one exactly as drawn. Do not draw again.\n" + lines
    )


def _missing(reply: str, receipt: Receipt) -> list[str]:
    tool, values = receipt.tool, receipt.values
    if tool in ("random_int", "roll_dice"):
        numbers = _numbers_in(reply)
        return [
            f"{tool} value {_text(v)}"
            for v in _unique(values)
            if not _has_number(reply, numbers, v)
        ]
    if tool in ("coin_flip", "pick"):
        label = "coin_flip result" if tool == "coin_flip" else "picked item"
        texts = [_text(v) for v in _unique(values)]
        return [f"{label} {text}" for text in texts if not _has_item(reply, text)]
    if tool == "shuffle":
        order = [_text(v) for v in values]
        return [] if _in_order(reply, order) else ["shuffled order: " + ", ".join(order)]
    if tool == "start_secret_number":
        game_id = str(receipt.args.get("game_id", ""))
        return [] if game_id and game_id in reply else [f"game id {game_id}"]
    return []


def _text(value: object) -> str:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _unique(values: Iterable[object]) -> list[object]:
    seen: dict[str, object] = {}
    for value in values:
        seen.setdefault(_text(value), value)
    return list(seen.values())


def _numbers_in(reply: str) -> set[int]:
    numbers: set[int] = set()
    for token in _NUMBER.findall(reply):
        try:
            numbers.add(int(token.replace(",", "")))
        except ValueError:  # more digits than Python reads from text; no draw is that long
            continue
    return numbers


def _has_number(reply: str, numbers: set[int], value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, int):
        return _has_item(reply, _text(value))
    return value in numbers


def _item_pattern(item: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(item)}(?!\w)", re.IGNORECASE)


def _has_item(reply: str, item: str) -> bool:
    return _item_pattern(item).search(reply) is not None


def _in_order(reply: str, items: Sequence[str]) -> bool:
    position = 0
    for item in items:
        match = _item_pattern(item).search(reply, position)
        if match is None:
            return False
        position = match.end()
    return True
```

- [ ] **Step 4: Run the relay tests to see them pass**

Run: `uv run pytest tests/unit/test_relay.py -v`
Expected: `24 passed`

- [ ] **Step 5: Run every gate**

Run: `uv run ruff format && uv run ruff check && uv run mypy && uv run pytest --cov`
Expected:
- ruff format: `28 files left unchanged`
- ruff check: `All checks passed!`
- mypy: `Success: no issues found in 28 source files`
- pytest: `183 passed`, then `Required test coverage of 90% reached.`

- [ ] **Step 6: Commit**

```bash
git add src/fair_random/core/relay.py tests/unit/test_relay.py
git commit -m "feat(core): add the relay check" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 8: Tool definitions and dispatcher

**Files:**
- Create: `src/fair_random/core/tools.py`
- Test: `tests/unit/test_tools.py`

**Interfaces:**
- Consumes: the draw functions (Task 2); `Reveal` and `verify` (Task 3); `SecretGames` and `MemoryStore` (Task 4); `Ledger` and `Turn` (Task 5); `EntropySource` and `SeededSource` (Task 1); `ConfigError` and `FairRandomError`; `tests.helpers.FixedSource`.
- Produces, in `fair_random.core.tools`:
  - `ToolSpec(name: str, description: str, parameters: dict[str, Any])`: a frozen dataclass. `parameters` is a JSON Schema object.
  - `ToolResult(content: dict[str, Any], is_error: bool = False)`: a frozen dataclass with `to_json() -> str` (compact JSON that keeps Unicode).
  - `TOOL_NAMES = ("random_int", "coin_flip", "roll_dice", "shuffle", "pick", "start_secret_number", "check_guess", "reveal_secret_number", "verify_commitment")`.
  - `Dispatcher(source: EntropySource, games: SecretGames, *, prefix: str = "", allow_model_reveal: bool = True)`, with:
    - `prefix: str`. A prefix outside `[A-Za-z0-9_-]{1,16}` raises `ConfigError`.
    - `specs() -> list[ToolSpec]`: fresh copies with the prefix applied. `allow_model_reveal=False` leaves out `reveal_secret_number`.
    - `handles(name: str) -> bool`.
    - `call(name: str, arguments: Mapping[str, Any] | str | None, *, turn: Turn, owner: str) -> ToolResult`: `arguments` may be a mapping, a JSON string, `None` or a blank string. Any `FairRandomError` becomes `ToolResult({"error": message}, is_error=True)`, and so does an unknown tool name.
  - Result content:
    - `random_int` and `coin_flip`: `{"values": [...], "receipt_id": "r-..."}`.
    - `roll_dice`: the same, plus `"total"` when `count` is above 1.
    - `shuffle`: `{"items": [...], "receipt_id": ...}`.
    - `pick`: `{"picked": [...], "receipt_id": ...}`.
    - `start_secret_number`: `game_id`, `low`, `high`, `commitment` (hex), `scheme`, `receipt_id` and `note`. Never the secret.
    - `check_guess`: `game_id`, `result` and `guesses`.
    - `reveal_secret_number`: `game_id`, `value`, `nonce`, `context`, `commitment`, `scheme` and `how_to_verify`.
    - `verify_commitment`: `{"valid": bool}`.
  - The five draw tools and `start_secret_number` record a receipt and count against the turn's cap. The other three tools do neither.
  - Integer arguments may arrive as integers, whole floats (`50.0`) or digit strings (`"1"`), but not as `true` or `1.5`. `items` may be a list, a JSON array in a string, or comma-separated text. Every item becomes text.

- [ ] **Step 1: Write the failing tool tests**

`tests/unit/test_tools.py`:

```python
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
```

- [ ] **Step 2: Run the tool tests to see them fail**

Run: `uv run pytest tests/unit/test_tools.py -v`
Expected: a collection error, `ModuleNotFoundError: No module named 'fair_random.core.tools'`.

- [ ] **Step 3: Write the tool definitions and dispatcher**

`src/fair_random/core/tools.py`. Each draw tool's description tells the model the result is final, which discourages re-rolling. Parsing errors, including JSON nested too deeply and integers too long for Python to read from text, become error results:

```python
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
    else:
        parsed = dict(arguments)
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
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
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
```

- [ ] **Step 4: Run the tool tests to see them pass**

Run: `uv run pytest tests/unit/test_tools.py -v`
Expected: `46 passed`

- [ ] **Step 5: Run every gate**

Run: `uv run ruff format && uv run ruff check && uv run mypy && uv run pytest --cov`
Expected:
- ruff format: `30 files left unchanged`
- ruff check: `All checks passed!`
- mypy: `Success: no issues found in 30 source files`
- pytest: `229 passed`, then `Required test coverage of 90% reached.`

- [ ] **Step 6: Commit**

```bash
git add src/fair_random/core/tools.py tests/unit/test_tools.py
git commit -m "feat(core): add the tool definitions and dispatcher" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 9: FairRandom, the public API and the docs

**Files:**
- Create: `src/fair_random/_api.py`, `CHANGELOG.md`
- Modify: `src/fair_random/__init__.py` (replace the whole file)
- Modify: `docs/architecture.md` (sections 4, 5.9, 12 and 14), `docs/flows.md` (sections 7 and 10), `README.md` (Contributing)
- Test: `tests/unit/test_api.py`

**Interfaces:**
- Consumes: every module from Tasks 1 to 8.
- Produces:
  - `fair_random.FairRandom(*, source: EntropySource | None = None, store: SecretStore | None = None, max_draws_per_turn: int = 8, game_ttl_seconds: int = 86_400, tool_prefix: str = "", allow_model_reveal: bool = True, on_draw: Callable[[Receipt], None] | None = None)`.
    - Attributes: `source` (an `OsSource` by default), `store` (a `MemoryStore` by default), `ledger`, `games`, `dispatcher`, and `owner`, which is `o-` plus 16 hex digits and is new for each instance.
    - Members: the property `max_draws_per_turn -> int`, plus `tool_specs() -> list[ToolSpec]`, `begin_turn() -> Turn`, `call_tool(name: str, arguments: Mapping[str, Any] | str | None, *, turn: Turn) -> ToolResult` and `receipts() -> list[Receipt]`.
    - A bad setting raises `ConfigError`. The `repr` shows the source and the cap, never a secret.
  - The package's public names, all in `fair_random.__all__`: `Commitment`, `ConfigError`, `DrawLimitError`, `EntropySource`, `FairRandom`, `FairRandomError`, `GameNotFoundError`, `Intent`, `MemoryStore`, `OsSource`, `Receipt`, `RelayResult`, `Reveal`, `SecretStore`, `SeededSource`, `ToolResult`, `ToolSpec`, `Turn`, `__version__`, `check_relay` (the relay `check`), `detect_intent` (the intent `detect`) and `verify_commitment` (the commit `verify`).
  - Plan 2's adapters build on `FairRandom`: they call `begin_turn()`, offer `tool_specs()`, route tool calls through `call_tool()`, and pass the reply and `turn.draws` to `check_relay`.

- [ ] **Step 1: Write the failing API tests**

`tests/unit/test_api.py`:

```python
"""Tests for the FairRandom facade and the package's public names."""

from __future__ import annotations

import importlib.metadata
from typing import Any

import pytest

import fair_random
from fair_random import ConfigError, FairRandom, MemoryStore, OsSource, Receipt, SeededSource


def test_defaults() -> None:
    fr = FairRandom()
    assert isinstance(fr.source, OsSource)
    assert isinstance(fr.store, MemoryStore)
    assert fr.max_draws_per_turn == 8
    assert repr(fr) == "FairRandom(source=OsSource(), max_draws_per_turn=8)"


def test_a_turn_through_the_facade() -> None:
    seen: list[Receipt] = []
    fr = FairRandom(source=SeededSource("api", insecure=True), on_draw=seen.append)
    turn = fr.begin_turn()
    result = fr.call_tool("random_int", {"low": 1, "high": 6}, turn=turn)
    assert not result.is_error
    assert fr.receipts() == seen == turn.draws


def test_settings_reach_every_part() -> None:
    fr = FairRandom(max_draws_per_turn=1, tool_prefix="fr_", allow_model_reveal=False)
    names = {spec.name for spec in fr.tool_specs()}
    assert "fr_coin_flip" in names
    assert "fr_reveal_secret_number" not in names
    turn = fr.begin_turn()
    assert not fr.call_tool("fr_coin_flip", {}, turn=turn).is_error
    assert fr.call_tool("fr_coin_flip", {}, turn=turn).is_error


def test_each_instance_is_its_own_owner() -> None:
    shared = MemoryStore()
    alice = FairRandom(store=shared)
    bob = FairRandom(store=shared)
    started = alice.call_tool(
        "start_secret_number", {"low": 1, "high": 10}, turn=alice.begin_turn()
    )
    arguments = {"game_id": started.content["game_id"]}
    assert bob.call_tool("reveal_secret_number", arguments, turn=bob.begin_turn()).is_error
    assert alice.owner != bob.owner


@pytest.mark.parametrize(
    "settings", [{"max_draws_per_turn": 0}, {"game_ttl_seconds": 0}, {"tool_prefix": "a b"}]
)
def test_bad_settings_raise_config_error(settings: dict[str, Any]) -> None:
    with pytest.raises(ConfigError):
        FairRandom(**settings)


def test_version_comes_from_the_installed_package() -> None:
    assert fair_random.__version__ == importlib.metadata.version("fair-random")


def test_public_names() -> None:
    assert sorted(fair_random.__all__) == sorted(
        [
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
    )
    for name in fair_random.__all__:
        assert hasattr(fair_random, name)
```

- [ ] **Step 2: Run the API tests to see them fail**

Run: `uv run pytest tests/unit/test_api.py -v`
Expected: a collection error, `ImportError: cannot import name 'ConfigError' from 'fair_random'`.

- [ ] **Step 3: Write the FairRandom class**

`src/fair_random/_api.py`:

```python
"""FairRandom: the settings and the state that every integration shares."""

from __future__ import annotations

import secrets
from collections.abc import Callable, Mapping
from typing import Any

from fair_random.core.games import SecretGames
from fair_random.core.ledger import DEFAULT_MAX_DRAWS_PER_TURN, Ledger, Receipt, Turn
from fair_random.core.sources import EntropySource, OsSource
from fair_random.core.store import DEFAULT_TTL_SECONDS, MemoryStore, SecretStore
from fair_random.core.tools import Dispatcher, ToolResult, ToolSpec

__all__ = ["FairRandom"]


class FairRandom:
    """Holds the randomness source, the secret store, the ledger and the tool dispatcher."""

    def __init__(
        self,
        *,
        source: EntropySource | None = None,
        store: SecretStore | None = None,
        max_draws_per_turn: int = DEFAULT_MAX_DRAWS_PER_TURN,
        game_ttl_seconds: int = DEFAULT_TTL_SECONDS,
        tool_prefix: str = "",
        allow_model_reveal: bool = True,
        on_draw: Callable[[Receipt], None] | None = None,
    ) -> None:
        self.source: EntropySource = source if source is not None else OsSource()
        self.store: SecretStore = store if store is not None else MemoryStore()
        self.ledger = Ledger(max_draws_per_turn, on_draw=on_draw)
        self.games = SecretGames(self.source, self.store, ttl_seconds=game_ttl_seconds)
        self.dispatcher = Dispatcher(
            self.source,
            self.games,
            prefix=tool_prefix,
            allow_model_reveal=allow_model_reveal,
        )
        self.owner = "o-" + secrets.token_hex(8)

    @property
    def max_draws_per_turn(self) -> int:
        """How many draws one turn may make."""
        return self.ledger.max_draws_per_turn

    def tool_specs(self) -> list[ToolSpec]:
        """The tool definitions to offer the model."""
        return self.dispatcher.specs()

    def begin_turn(self) -> Turn:
        """Start a turn. Draws in one turn share the per-turn cap."""
        return self.ledger.begin_turn()

    def call_tool(
        self, name: str, arguments: Mapping[str, Any] | str | None, *, turn: Turn
    ) -> ToolResult:
        """Run one tool call for this instance's owner."""
        return self.dispatcher.call(name, arguments, turn=turn, owner=self.owner)

    def receipts(self) -> list[Receipt]:
        """Every kept receipt, oldest first."""
        return self.ledger.receipts()

    def __repr__(self) -> str:
        return f"FairRandom(source={self.source!r}, max_draws_per_turn={self.max_draws_per_turn})"
```

- [ ] **Step 4: Export the public API**

Replace all of `src/fair_random/__init__.py` with:

```python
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
```

- [ ] **Step 5: Run the API tests to see them pass**

Run: `uv run pytest tests/unit/test_api.py -v`
Expected: `9 passed`

- [ ] **Step 6: Bring `docs/architecture.md` in line with the code**

Make these six replacements. Each "Replace" text appears exactly once in the file.

Section 4, add `_api.py`. Replace:

```text
│   ├── __init__.py          # wrap(), FairRandom, public types
│   ├── py.typed
```

With:

```text
│   ├── __init__.py          # wrap(), FairRandom, public types
│   ├── _api.py              # the FairRandom class
│   ├── py.typed
```

Section 4, describe `commit.py` and add `games.py`. Replace:

```text
│   │   ├── commit.py        # commit(), reveal(), verify()
│   │   ├── store.py         # SecretStore protocol, MemoryStore
```

With:

```text
│   │   ├── commit.py        # commit(), verify(), Commitment, Reveal
│   │   ├── store.py         # SecretStore protocol, MemoryStore
│   │   ├── games.py         # SecretGames: start, check_guess, reveal
```

Section 5.9, trim `Commitment`. Replace:

```text
    class Commitment {
        +str game_id
        +str digest_hex
        +str scheme
        +dict context
    }
```

With:

```text
    class Commitment {
        +str digest_hex
        +str scheme
    }
```

Section 5.9, in `Receipt`, replace `        +list values` with `        +tuple values`.

Section 12, replace `Supported Python versions: 3.10 to 3.14.` with `Supported Python versions: 3.10 to 3.15.`

Section 14, replace `3. **Lowest Python version:** 3.10 (the MCP SDK's minimum) or 3.11?` with:

```markdown
3. **Lowest Python version:** settled on 3.10, the MCP SDK's minimum. CI tests 3.10 to 3.15.
```

- [ ] **Step 7: Bring `docs/flows.md` in line with the code**

Section 7, in the table, replace `| 0.9 | three items |` with `| 0.9 | |`, and replace `| 0.6 | two items |` with `| 0.6 | |`.

Section 7, after the line that starts `The last row shows why the detector scores`, add a blank line and then:

```markdown
The detector reads parameters only for number ranges and dice. Items to shuffle or pick come from the model's tool call, because pulling names out of free text is unreliable.
```

Section 10, replace `pytest on Python 3.10 to 3.14` with `pytest on Python 3.10 to 3.15`.

- [ ] **Step 8: Add the developer commands to `README.md`**

In the "Contributing" section, after the paragraph that ends with the open questions link, add:

````markdown
To work on the code, install [uv](https://docs.astral.sh/uv/), then run these from the repository root:

```bash
uv sync                              # create .venv with the package and the dev tools
uv run pytest --cov                  # every test, with coverage (at least 90%)
uv run pytest -m "not statistical"   # skip the statistical checks of the generator
uv run ruff format && uv run ruff check
uv run mypy                          # strict type checking
```
````

- [ ] **Step 9: Start the changelog**

`CHANGELOG.md`:

```markdown
# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Secure draws from the operating system's CSPRNG: `random_int`, `coin_flip`, `roll_dice`, `shuffle` and `pick`, with input limits.
- Commit-reveal for secret values: SHA-256 over a domain tag, a 32-byte nonce and canonical JSON, with test vectors in `tests/vectors/commit.json`.
- Secret number games kept out of the model's context, with a 24-hour time limit, a limit of 10,000 open games, owner checks and a proof on reveal.
- A ledger with a receipt for every draw and a per-turn draw cap (8 by default).
- A rule-based intent detector and a relay check for model replies.
- Nine tool definitions and a dispatcher that turns bad arguments into error results.
- The `FairRandom` class, which ties these parts together.
- CI on Python 3.10 to 3.15 with ruff, mypy in strict mode, and pytest with chi-square tests at alpha = 1e-6.

[Unreleased]: https://github.com/Aariyan007/Fair-Random/commits/main
```

- [ ] **Step 10: Check that no old version range is left**

Run: `grep -rn "3.10 to 3.14" README.md docs/architecture.md docs/flows.md`
Expected: no output.

- [ ] **Step 11: Run every gate and build the package**

Run: `uv run ruff format && uv run ruff check && uv run mypy && uv run pytest --cov && uv build`
Expected:
- ruff format: `32 files left unchanged`
- ruff check: `All checks passed!`
- mypy: `Success: no issues found in 32 source files`
- pytest: `238 passed`, then `Required test coverage of 90% reached.`
- uv build: `Successfully built dist/fair_random-0.1.0.dev0.tar.gz` and `Successfully built dist/fair_random-0.1.0.dev0-py3-none-any.whl`

- [ ] **Step 12: Commit**

```bash
git add src/fair_random/_api.py src/fair_random/__init__.py tests/unit/test_api.py CHANGELOG.md README.md docs/architecture.md docs/flows.md
git commit -m "feat: add the FairRandom class and the public API" -m "Also bring the docs in line with the code and start the changelog." -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

## After the last task

- [ ] Run `git log --oneline main..feat/core` and expect ten commits: this plan, then one per task.
- [ ] Use superpowers:finishing-a-development-branch to decide how to integrate `feat/core`. Push the branch or open a pull request only when the user asks.
- [ ] Plan 2 (the OpenAI and Anthropic adapters) starts from this branch's `FairRandom`, `Turn.draws`, `check_relay` and `correction_note`.

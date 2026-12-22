# fair-random architecture

> [!NOTE]
> **Status: draft design, open for review.** Nothing here is implemented yet. Names, defaults and limits may change before 0.1.0. The step-by-step flows are in [flows.md](flows.md).

## Contents

1. [Goals and non-goals](#1-goals-and-non-goals)
2. [System context](#2-system-context)
3. [Components](#3-components)
4. [Package layout](#4-package-layout)
5. [Core](#5-core)
6. [SDK adapters](#6-sdk-adapters)
7. [MCP server](#7-mcp-server)
8. [Gateway middleware (later)](#8-gateway-middleware-later)
9. [Bench](#9-bench)
10. [Security model](#10-security-model)
11. [Testing](#11-testing)
12. [Build, CI and release](#12-build-ci-and-release)
13. [Design decisions](#13-design-decisions)
14. [Open questions](#14-open-questions)

## 1. Goals and non-goals

**Goals**

- The model never chooses a random value. A cryptographically secure random number generator (CSPRNG) chooses it, and the model relays the result.
- Drop-in use: one line wraps an existing OpenAI or Anthropic client, and the result keeps the SDK's own type.
- A secret value, such as the number in a guessing game, never enters the model's context before it is revealed.
- Every result can be checked: each draw has a receipt, each secret has a commitment, and anyone can re-derive a public draw.
- Development and CI need no paid API keys.

**Non-goals**

- A general-purpose random library. fair-random covers the draws that LLM apps need.
- Gambling or regulated lotteries. There is no certification, audit or legal guarantee.
- "True" or hardware randomness. The OS CSPRNG is already cryptographically strong.
- Streaming responses in 0.1.0. Streams pass through unchanged.

## 2. System context

Who and what talks to fair-random.

```mermaid
flowchart TB
    subgraph fr["fair-random"]
        adapters["SDK adapters"]
        mcps["MCP server"]
        gwm["Gateway middleware (later)"]
        core["Core"]
    end
    dev["App developer"] -->|"fair_random.wrap(client)"| app["Your app + OpenAI or Anthropic SDK"]
    user["End user"] --> app
    user --> mcpc["MCP client: Claude Desktop, an IDE, an agent"]
    app --- adapters
    adapters <-->|"HTTPS"| llm["Model API: OpenAI, Anthropic"]
    mcpc <-->|"MCP over stdio or HTTP"| mcps
    mcpc <-->|"HTTPS"| llm
    gw["LLM gateway"] --- gwm
    gwm <--> llm
    adapters --> core
    mcps --> core
    gwm --> core
    core --> os["OS CSPRNG: Python secrets module"]
    core -.->|"public draws only"| drand["drand randomness beacon"]
```

- **Your app** imports fair-random and wraps its SDK client. The adapter runs inside your process, so there is no extra service to deploy.
- **MCP clients** start the MCP server as a subprocess (stdio) or connect to it over HTTP.
- **drand** is used only for public draws, where everyone must be able to verify the result. It never feeds a secret, because its output is public.

## 3. Components

```mermaid
flowchart TB
    subgraph integrations["Integrations"]
        direction LR
        oa["adapters.openai<br/>Chat Completions and Responses<br/>sync and async"]
        an["adapters.anthropic<br/>Messages<br/>sync and async"]
        toolloop["adapters._loop<br/>shared tool-call loop"]
        mcp["mcp_server<br/>FastMCP, stdio and HTTP"]
        gwm["gateway<br/>pre-call and post-call hooks (later)"]
    end
    subgraph core["Core: fair_random.core"]
        direction LR
        tools["tools<br/>tool schemas and dispatcher"]
        intent["intent<br/>intent detector"]
        relay["relay<br/>relay check"]
        ledger["ledger<br/>draw log, re-roll cap, receipts"]
        draws["draws<br/>int, coin, dice, shuffle, pick"]
        commit["commit<br/>commit-reveal"]
        store["store<br/>SecretStore"]
        public["public<br/>public draws"]
        derive["derive<br/>HMAC-DRBG derivation"]
    end
    subgraph randomness["Randomness"]
        direction LR
        src["EntropySource protocol"]
        os["OsSource<br/>secrets module"]
        seeded["SeededSource<br/>tests only"]
        beacon["DrandBeacon<br/>public rounds"]
    end
    oa --> toolloop
    an --> toolloop
    toolloop --> intent
    toolloop --> tools
    toolloop --> relay
    mcp --> tools
    gwm --> intent
    gwm --> tools
    gwm --> relay
    tools --> ledger
    tools --> draws
    tools --> commit
    tools --> public
    relay --> ledger
    commit --> store
    commit --> src
    draws --> src
    src --> os
    src --> seeded
    public --> derive
    public --> beacon
    bench["bench<br/>before and after charts"] -.-> oa
    bench -.-> an
```

| Module | Job | Depends on |
|---|---|---|
| `core.draws` | Unbiased integers, coin flips, dice, shuffles and picks | `EntropySource` |
| `core.commit` | Creates and checks commitments for secret values | `EntropySource`, `SecretStore` |
| `core.store` | Holds secrets outside the model context, with a time limit | nothing |
| `core.public` | Announces public draws and resolves them from a future drand round | `derive`, `DrandBeacon` |
| `core.derive` | Turns beacon bytes into draws deterministically, so anyone can repeat it | `hashlib`, `hmac` |
| `core.ledger` | Logs every draw in a turn, enforces the re-roll cap, issues receipts | nothing |
| `core.intent` | Scores how likely a message asks for randomness | nothing |
| `core.relay` | Checks that the model's reply contains the drawn values | `ledger` |
| `core.tools` | Provider-neutral tool definitions and the dispatcher that runs them | the modules above |
| `adapters._loop` | Runs the tool-call loop, shared by every SDK adapter | `core` |
| `adapters.openai`, `adapters.anthropic` | Patch the SDK client and convert tool formats | `_loop`, the SDK |
| `mcp_server` | Serves the same tools over MCP | `core.tools`, the MCP SDK |
| `gateway` | Hooks for LLM gateways (later) | `core` |

The core uses only the Python standard library. Each integration is an optional extra: `fair-random[openai]`, `fair-random[anthropic]`, `fair-random[mcp]` and `fair-random[drand]` (beacon signature checks).

## 4. Package layout

```text
fair-random/
├── src/fair_random/
│   ├── __init__.py          # wrap(), FairRandom, public types
│   ├── _api.py              # the FairRandom class
│   ├── py.typed
│   ├── errors.py            # FairRandomError and subclasses
│   ├── core/
│   │   ├── sources.py       # EntropySource, OsSource, SeededSource
│   │   ├── draws.py         # random_int, coin_flip, roll_dice, shuffle, pick
│   │   ├── commit.py        # commit(), verify(), Commitment, Reveal
│   │   ├── store.py         # SecretStore protocol, MemoryStore
│   │   ├── games.py         # SecretGames: start, check_guess, reveal
│   │   ├── ledger.py        # Ledger, Receipt, re-roll cap
│   │   ├── intent.py        # detect() returns an Intent with a confidence score
│   │   ├── relay.py         # check() returns a RelayResult
│   │   ├── public.py        # announce() and resolve() for public draws
│   │   ├── derive.py        # HMAC-DRBG and rejection sampling
│   │   ├── beacon.py        # DrandBeacon client, optional signature check
│   │   └── tools.py         # tool schemas and dispatcher
│   ├── adapters/
│   │   ├── _loop.py         # shared tool-call loop
│   │   ├── openai.py        # Chat Completions and Responses, sync and async
│   │   └── anthropic.py     # Messages, sync and async
│   ├── mcp_server/
│   │   ├── server.py        # FastMCP app and tool handlers
│   │   └── __main__.py      # fair-random-mcp entry point
│   └── gateway/             # later
├── bench/
│   ├── run.py               # N calls per model, baseline and wrapped
│   ├── providers.py         # Claude CLI, Groq, Gemini, OpenAI, Anthropic
│   ├── stats.py             # chi-square, entropy, top-value share
│   ├── plot.py              # charts for the README
│   └── data/                # cached raw replies, committed to the repo
├── tests/
│   ├── unit/
│   ├── statistical/         # marked "statistical", alpha 1e-6
│   ├── adapters/            # recorded HTTP fixtures, no live calls
│   └── vectors/             # commitment and derivation test vectors
├── docs/
├── Dockerfile               # MCP server image
├── CHANGELOG.md
└── pyproject.toml
```

## 5. Core

### 5.1 Randomness sources

```python
class EntropySource(Protocol):
    def randbelow(self, n: int) -> int: ...      # uniform in [0, n)
    def token_bytes(self, n: int) -> bytes: ...
```

- **`OsSource`** is the default. It calls `secrets.randbelow` and `secrets.token_bytes`, which read the operating system's CSPRNG.
- **`SeededSource`** is deterministic and exists for tests. Creating one requires `insecure=True`, so nobody switches it on by accident.
- **`DrandBeacon`** is deliberately not an `EntropySource`. It only feeds public draws (section 5.6), so it can never be used for a secret by mistake.

### 5.2 Draws

| Draw | Method | Limits |
|---|---|---|
| `random_int(low, high, count=1)` | `low + randbelow(high - low + 1)` per value | range up to 2^63 values, count up to 1,000 |
| `coin_flip(count=1)` | `randbelow(2)` | count up to 1,000 |
| `roll_dice(sides=6, count=1)` | `1 + randbelow(sides)` per die | 2 to 1,000 sides, count up to 1,000 |
| `shuffle(items)` | Fisher–Yates using `randbelow` | up to 10,000 items |
| `pick(items, k=1)` | partial Fisher–Yates, no repeats | `k` up to the number of items |

`secrets.randbelow` uses rejection sampling, so there is no modulo bias. Code like `random_bytes % n` is never used: for most `n` it favours small values.

### 5.3 Commit-reveal for secret values

```text
nonce       = 32 bytes from the OS CSPRNG
payload     = canonical JSON of {"value": ..., "context": {...}}
commitment  = SHA-256( "fair-random/commit/v1" || nonce || payload )
```

- The **nonce** stops brute force. Without it, a number from 1 to 100 has only 100 possible hashes.
- The **domain tag** `fair-random/commit/v1` versions the format and stops a commitment from being reused in another protocol.
- **Canonical JSON** means sorted keys, no extra spaces and UTF-8, so every implementation hashes the same bytes. The TypeScript port will check itself against `tests/vectors/commit.json`.
- **Reveal** returns the value, the nonce and the context, so anyone can recompute the hash.

What this proves: the value did not change after the commitment was published. What it does not prove: that the value was random, because whoever runs the server could have committed to 37. When that matters, use a public draw (section 5.6).

### 5.4 Secret store

```python
class SecretStore(Protocol):
    def put(self, game: SecretGame, ttl_seconds: int) -> None: ...
    def get(self, game_id: str) -> SecretGame | None: ...
    def delete(self, game_id: str) -> None: ...
```

- `MemoryStore` is the default: a dictionary with a time limit (24 hours) and a size limit (10,000 games). A Redis store can follow for apps that run several processes.
- Game ids look like `g-7f3a9c1e`. They are short because models copy short ids reliably and mangle long tokens.
- Each game belongs to an owner (the wrapped client, or the MCP session), so one user cannot query another user's game.
- When a game expires, its secret and nonce are deleted, so its commitment can never be opened.

### 5.5 Ledger, receipts and the re-roll guard

Every draw creates a `Receipt` in the ledger for the current turn. A turn is one `create()` call, including every tool-call round inside it.

- **Re-roll cap:** a turn allows at most `max_draws_per_turn` draws (default 8). After that, the tool returns "draw limit reached, use the results you already have". Without a cap, a model could keep calling `random_int` until it got a number it liked.
- **Receipts** are available through `fr.receipts()` and an optional `on_draw` callback. They are never added to the model's context.
- A receipt never contains a secret value before that value is revealed.

### 5.6 Public draws, verifiable by anyone

Public draws are for raffles, picking a winner, and anything else where people must be able to trust the result without trusting the operator.

1. **Announce:** publish the entrants (or their hash), the number of winners and a target drand round in the future, for example 20 rounds ahead (60 seconds on drand's quicknet).
2. **Wait** until that round is published. Before then, nobody knows its randomness, including the operator.
3. **Derive:** `key = HMAC-SHA256(round_randomness, "fair-random/public/v1" || announcement_hash)`, then draw with an HMAC-DRBG and rejection sampling.
4. **Verify:** anyone fetches the same round and repeats step 3. The byte-level spec and test vectors will live in `docs/spec/derivation.md` and `tests/vectors/derive.json`, so the TypeScript port produces identical results.

The announcement must be public before the target round. Otherwise an operator could prepare several announcements and keep the one they like. If drand is unreachable, the draw waits and then fails with a clear error. It never falls back to private randomness without saying so.

### 5.7 Intent detector

The intent detector is a rule-based scorer and makes no model calls. It reads the last user message and returns an `Intent`: `number`, `coin`, `dice`, `shuffle`, `pick`, `secret_game` or `none`. Each intent comes with a confidence from 0 to 1 and any parameters found, such as a range of 1 to 50.

| Score | What the adapter does |
|---|---|
| 0.8 or more | Forces the matching tool on the first round |
| 0.4 to 0.8 | Offers the tools and adds a short system note that nudges the model to use them |
| Below 0.4 | Offers the tools with no nudge |

The detector is a helper, not a security boundary: a miss costs one forced or one unforced tool call. Version 0.1.0 handles English only.

### 5.8 Relay check

After the final reply, the relay check looks for each of the turn's drawn values in the reply text: numbers as whole tokens, "heads" or "tails", picked items, and shuffled items in order. The `on_relay_mismatch` setting decides what happens when a value is missing.

| Policy | Behaviour |
|---|---|
| `"retry"` (default) | One retry with a note that lists the exact values. If it still fails, behave like `"warn"`. |
| `"warn"` | Return the reply, log a warning, and mark the receipt `relay_ok=False`. |
| `"raise"` | Raise `RelayMismatchError`. |

The check matches text, so a correct reply such as "the third option" can still fail it. That is why the default does not raise.

### 5.9 Data model

```mermaid
classDiagram
    class FairRandom {
        +EntropySource source
        +SecretStore store
        +int max_draws_per_turn
        +str on_relay_mismatch
        +str inject
        +wrap(client) client
        +receipts() list~Receipt~
    }
    class EntropySource {
        <<protocol>>
        +randbelow(n) int
        +token_bytes(n) bytes
    }
    class SecretStore {
        <<protocol>>
        +put(game, ttl_seconds) None
        +get(game_id) SecretGame
        +delete(game_id) None
    }
    class Receipt {
        +str receipt_id
        +str turn_id
        +int sequence
        +str tool
        +dict args
        +tuple values
        +str source
        +datetime drawn_at
        +bool relay_ok
    }
    class SecretGame {
        +str game_id
        +str owner
        +int low
        +int high
        +int guesses
        +str state
        -int secret
        -bytes nonce
    }
    class Commitment {
        +str digest_hex
        +str scheme
    }
    class Reveal {
        +int value
        +str nonce_hex
        +dict context
        +verify(commitment) bool
    }
    class PublicDraw {
        +str draw_id
        +str announcement_hash
        +int target_round
        +int winners
        +resolve(beacon_round) list
    }
    FairRandom --> EntropySource : draws from
    FairRandom --> SecretStore : keeps secrets in
    FairRandom "1" --> "*" Receipt : records
    SecretStore "1" --> "*" SecretGame : holds
    SecretGame "1" --> "1" Commitment : publishes
    SecretGame "1" --> "0..1" Reveal : ends with
    PublicDraw ..> Receipt : produces
```

`secret` and `nonce` are private. They never leave the `SecretStore` until reveal, and `SecretGame.__repr__` redacts them.

## 6. SDK adapters

### 6.1 `wrap()`

```python
@overload
def wrap(client: OpenAI) -> OpenAI: ...
@overload
def wrap(client: AsyncOpenAI) -> AsyncOpenAI: ...
@overload
def wrap(client: Anthropic) -> Anthropic: ...
@overload
def wrap(client: AsyncAnthropic) -> AsyncAnthropic: ...
```

- `wrap()` copies the client with `client.with_options()` and patches only `chat.completions.create`, `responses.create` and `messages.create` on the copy. Your original client does not change.
- The copy keeps the SDK's own type, so `mypy --strict` and editor completion keep working.
- `fair_random.wrap(client)` uses the default settings. `FairRandom(...).wrap(client)` applies your settings.

> [!NOTE]
> The first brief used `FairRandom(wrap=client)`. That form returns a proxy object, which type checkers see as `Any`. `wrap()` keeps the real type, so the brief's form was dropped.

### 6.2 Tools added to each request

- fair-random converts its provider-neutral tool definitions to the OpenAI or Anthropic format and adds them next to your own tools.
- If one of your tools has the same name, `wrap()` raises `ConfigError`. Set `tool_prefix="fr_"` to avoid the clash.
- While fair-random tools are present, parallel tool calls are off (`parallel_tool_calls=false` for OpenAI, `disable_parallel_tool_use=true` for Anthropic). Each model response then calls either a fair-random tool or one of yours, never both.
- A short system note tells the model to use the tools for anything random, to report results exactly, and to mention game ids and commitments in its reply.
- The tool definitions cost about 400 input tokens per request. Set `inject="on_intent"` to add them only when the intent score is 0.4 or more.

### 6.3 The tool-call loop

1. Call the model.
2. If it called a fair-random tool, run the tool, append the result and go back to step 1. The loop allows 4 rounds by default.
3. If it called one of your tools, return the response to your app as a normal tool call.
4. If it replied with text, run the relay check and return the response.

The fair-random tool calls and their results stay inside the wrapper. Your app gets a normal response object, so the next turn's history does not contain them. That is why the model must state game ids in its visible reply: later turns read them from the chat history.

### 6.4 Forcing the tool

When the intent score is 0.8 or more and your request did not set `tool_choice`, the first round forces the matching tool. Anthropic does not allow a forced tool together with extended thinking, so when thinking is on the adapter leaves `tool_choice` on auto and relies on the system note.

### 6.5 Streaming

Version 0.1.0 does not support streaming. A call with `stream=True` passes through unchanged and logs a one-time warning.

### 6.6 Errors

`FairRandomError` is the base class. Its subclasses are `ConfigError`, `DrawLimitError` (raised only when you call the core directly), `RelayMismatchError`, `GameNotFoundError` and `BeaconError`.

## 7. MCP server

| Tool | Arguments | Returns |
|---|---|---|
| `random_int` | `low`, `high`, `count=1` | values, receipt id |
| `coin_flip` | `count=1` | values, receipt id |
| `roll_dice` | `sides=6`, `count=1` | values, receipt id |
| `shuffle` | `items` | shuffled items, receipt id |
| `pick` | `items`, `k=1` | picked items, receipt id |
| `start_secret_number` | `low`, `high` | game id, commitment |
| `check_guess` | `game_id`, `guess` | `higher`, `lower` or `correct`, and the guess count |
| `reveal_secret_number` | `game_id` | value, nonce, context |
| `verify_commitment` | `commitment`, `value`, `nonce`, `context` | true or false |

- The server is built on the official MCP Python SDK (FastMCP).
- Transports: stdio (the default, for desktop clients) and streamable HTTP (`fair-random-mcp --http --port 8000`).
- State lives in a `MemoryStore` inside the server process, and games belong to the MCP session.
- `--no-model-reveal` removes `reveal_secret_number` from the tool list, so only the host can end a game.
- The server never sees the model's final reply, so it cannot run the relay check. Use the SDK adapter or the gateway when you need that check.
- Docker image: `ghcr.io/aariyan007/fair-random-mcp`, built on a slim Python base, running as a non-root user, for amd64 and arm64.

## 8. Gateway middleware (later)

```python
class GatewayHooks(Protocol):
    def pre_call(self, request: ChatRequest) -> ChatRequest: ...
    def post_call(self, request: ChatRequest, response: ChatResponse) -> ChatResponse: ...
```

- `pre_call` scores the intent and adds the tools, like the SDK adapter does.
- `post_call` runs the tool-call loop and the relay check.
- The first target is LiteLLM's proxy hooks. Other gateways can follow. This part of the design will be confirmed after the adapters ship.

## 9. Bench

The bench produces the README's before-and-after charts. Its pipeline is in [flows.md, section 9](flows.md#9-bench-pipeline).

- Each model runs in two conditions: **baseline** (the bare model) and **wrapped** (the same model through fair-random).
- Each condition sends the same prompt N times (default 1,000) at default sampling settings.
- Charts count the numbers in the model's **final text**, not in the draw log. The draw log is uniform by construction, so charting it would prove nothing about the model.
- Metrics: chi-square and p-value, top-value share, share of 37, share of picks ending in 7, distinct values, normalized entropy, tool-call rate and relay accuracy.
- Every raw reply is saved in `bench/data/` and committed. CI redraws the charts from those files, so CI never needs an API key.
- Free providers come first: the Claude CLI on a Claude subscription, and the Groq and Gemini free tiers. Paid APIs are optional.

The preliminary numbers in the README come from a throwaway version of this bench, run in December 2026.

## 10. Security model

fair-random protects three things: secret values before reveal, the integrity of every draw, and your API keys.

| Threat | Mitigation |
|---|---|
| The model makes up a number instead of calling the tool | Intent forcing and the relay check |
| The model re-rolls until it likes the result | Per-turn draw cap. Receipts show every draw. |
| The model reports a different value than it drew | Relay check: retry, warn or raise |
| A secret reaches the model before reveal | Secrets live only in the `SecretStore`, and tools return commitments. A test scans every outbound request for the secret. |
| A secret leaks through logs or tracing | Redacted `__repr__`. No secret in log records or tool results. |
| A player brute-forces the commitment | 32-byte nonce |
| The operator changes the secret mid-game | The commitment is shown when the game starts |
| The operator picks a "random" winner they like | Public draws bound to a future drand round and announced in advance |
| A prompt injection asks the model for the secret | The model does not know it. Revealing needs the reveal tool, which ends the game, and hosts can remove that tool from the model. |
| Huge ranges or lists exhaust memory | Input limits (section 5.2) |
| drand is down | Public draws fail with an error and never fall back to private randomness |

fair-random cannot protect against an operator who changes the library itself. For private draws, players must trust the operator. Public draws remove the need for that trust.

## 11. Testing

- **Unit tests** use `SeededSource`, so every result is repeatable.
- **Property tests** (Hypothesis) check that ranges are inclusive, a shuffle is a permutation and a pick has no repeats.
- **Statistical tests** draw 100,000 values from `OsSource` and run chi-square checks on integers, coins, dice and shuffle positions. They use alpha = 1e-6, so a correct generator fails about once in a million runs instead of once in 20. They are marked `statistical`.
- **Test vectors** pin the commitment and derivation formats for other languages.
- **Adapter tests** replay recorded HTTP exchanges (both SDKs use `httpx`), so CI makes no live calls and needs no keys.
- **A leak test** hooks the HTTP transport and scans every outbound request body for the secret and the nonce, in decimal, hex and JSON form.
- Gates: `ruff`, `mypy --strict`, and at least 90% coverage.

## 12. Build, CI and release

The pipeline diagram is in [flows.md, section 10](flows.md#10-ci-and-release).

- Tooling: `uv` for environments and `hatchling` for builds. Supported Python versions: 3.10 to 3.15.
- Versions follow Semantic Versioning. 0.x releases may change the API. `CHANGELOG.md` follows the Keep a Changelog format.
- PyPI publishing uses trusted publishing (OIDC), so the repository stores no long-lived token.
- Each release also publishes the MCP server's Docker image to GitHub Container Registry.

## 13. Design decisions

| # | Decision | Why | Rejected alternative |
|---|---|---|---|
| 1 | Tool calling comes first. The intent detector only forces a tool or guides a gateway. | The model knows when it needs randomness. Keyword detection alone is brittle. | Generating a number up front and injecting it into the prompt: this leaks secrets and needs perfect detection |
| 2 | `wrap(client)` returns a patched copy with the same type | Keeps type checking and leaves your client untouched | A `__getattr__` proxy, which type checkers see as `Any` |
| 3 | Commitments use a 32-byte nonce and a domain tag | Small ranges are trivial to brute-force without a nonce | Plain `sha256(value)` |
| 4 | Public draws use a future drand round | Commit-reveal proves a value did not change, not that it was random | Commit-reveal alone |
| 5 | drand never feeds secrets | Beacon output is public | Mixing beacon output into private draws |
| 6 | No random.org | It needs an API key, a network call and trust in a third party, for no gain over the OS CSPRNG | A random.org source |
| 7 | `SecretStore` protocol with an in-memory default | Simple now, with Redis possible later for several processes | Encrypted secrets passed through the chat: models copy long tokens badly |
| 8 | Per-turn draw cap and receipts | Stops re-rolling until a "nice" value appears | Unlimited tool calls |
| 9 | Relay check after every reply | Models can misreport a drawn value | Trusting the reply |
| 10 | Parallel tool calls are off while fair-random tools are present | Keeps fair-random calls and app calls in separate responses | Splitting mixed responses |
| 11 | No streaming in 0.1.0 | A tool loop inside a stream is complex | Streaming from the start |
| 12 | The bench counts the model's final text | The draw log is uniform by construction | Charting the CSPRNG output |
| 13 | Statistical tests use alpha = 1e-6, and unit tests use a seeded source | A test at p < 0.05 fails one CI run in 20 | The usual 0.05 threshold |
| 14 | Free providers come first in the bench | Contributors may not have paid keys | Paid APIs only |

## 14. Open questions

1. **Hidden tool calls followed by an app tool call.** If the model draws a value and then calls one of your tools, the next request's history lacks the hidden draw. Option A (preferred): keep the hidden messages for a short time and splice them back in on the next call, matched by tool-call id. Option B: return them to the app as extra messages, which breaks drop-in use.
2. **Default relay policy:** retry and then warn, or raise?
3. **Lowest Python version:** settled on 3.10, the MCP SDK's minimum. CI tests 3.10 to 3.15.
4. **Gateway:** is LiteLLM the right first target?
5. **Package name:** is `fair-random` still free on PyPI?

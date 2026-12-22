# fair-random flows

> [!NOTE]
> **Status: draft design, open for review.** These diagrams describe planned behaviour. The components are described in [architecture.md](architecture.md).

## Contents

1. [Request lifecycle in an SDK adapter](#1-request-lifecycle-in-an-sdk-adapter)
2. [Pick a number](#2-pick-a-number)
3. [Secret number game](#3-secret-number-game)
4. [Secret game states](#4-secret-game-states)
5. [Public draw: pick a winner](#5-public-draw-pick-a-winner)
6. [MCP client](#6-mcp-client)
7. [Intent detector](#7-intent-detector)
8. [Relay check and draw cap](#8-relay-check-and-draw-cap)
9. [Bench pipeline](#9-bench-pipeline)
10. [CI and release](#10-ci-and-release)

## 1. Request lifecycle in an SDK adapter

This is what happens inside `chat.completions.create()`, `responses.create()` or `messages.create()` on a wrapped client.

```mermaid
flowchart TD
    A["App calls create() on the wrapped client"] --> B{"stream=True?"}
    B -->|yes| P["Pass through unchanged<br/>log a one-time warning"]
    B -->|no| C["Score the last user message<br/>with the intent detector"]
    C --> D["Add fair-random tools<br/>turn off parallel tool calls"]
    D --> E{"Score 0.8 or more,<br/>and no tool_choice set by the app?"}
    E -->|yes| F["Force the matching tool<br/>on this first round"]
    E -->|no| G["Leave tool_choice on auto"]
    F --> H["Call the model"]
    G --> H
    H --> I{"What came back?"}
    I -->|"a fair-random tool call"| J{"Draw cap reached?"}
    J -->|no| K["Draw from the OS CSPRNG<br/>write a receipt to the ledger"]
    J -->|yes| L["Tool result: limit reached,<br/>use the draws you have"]
    K --> M["Append the tool result"]
    L --> M
    M --> N{"Round limit reached?"}
    N -->|no| H
    N -->|yes| X["Call the model once more<br/>with tools turned off"]
    X --> R
    I -->|"a call to one of the app's tools"| Q["Return the response to the app<br/>as a normal tool call"]
    I -->|"a text reply"| R{"Relay check: does the reply<br/>contain every drawn value?"}
    R -->|yes| S["Return the response<br/>receipts in fr.receipts()"]
    R -->|no| T{"on_relay_mismatch"}
    T -->|"retry, first time"| U["Add a note with the exact values<br/>and retry once"]
    U --> H
    T -->|"warn, or retry already used"| V["Return the response<br/>receipt marked relay_ok = false"]
    T -->|raise| W["Raise RelayMismatchError"]
```

Key points:

- The app always gets back the SDK's normal response type.
- Fair-random tool calls never reach the app. App tool calls always do.
- Because parallel tool calls are off, one model response never mixes both kinds.

## 2. Pick a number

This is the common case through the OpenAI adapter. The Anthropic adapter follows the same steps with Anthropic's tool format.

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant App as Your app
    participant W as Wrapped client
    participant Core as fair-random core
    participant OS as OS CSPRNG
    participant LLM as Model API

    User->>App: Pick a number between 1 and 50
    App->>W: chat.completions.create(messages)
    W->>Core: detect intent
    Core-->>W: number, confidence 0.95, range 1 to 50
    W->>LLM: request + fair-random tools<br/>tool_choice forces random_int, parallel calls off
    LLM-->>W: tool call random_int(low=1, high=50)
    W->>Core: run random_int(1, 50)
    Core->>OS: randbelow(50)
    OS-->>Core: 22
    Core-->>W: value 23 (1 + 22), receipt r-01
    W->>LLM: history + tool result: 23
    LLM-->>W: Your number is 23.
    W->>Core: relay check: is 23 in the reply?
    Core-->>W: yes
    W-->>App: normal ChatCompletion object
    App-->>User: Your number is 23.
    Note over W,Core: The tool exchange stays inside the wrapper.<br/>The app reads receipts from fr.receipts().
```

## 3. Secret number game

The model hosts a guessing game but never learns the number. It only sees a game id and a commitment until the reveal.

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant LLM as Model
    participant FR as fair-random (adapter or MCP server)
    participant Store as SecretStore

    User->>LLM: Think of a number from 1 to 100 and I will guess it
    LLM->>FR: start_secret_number(low=1, high=100)
    FR->>FR: secret = 1 + randbelow(100)<br/>nonce = 32 random bytes<br/>commitment = SHA-256(tag, nonce, secret, context)
    FR->>Store: save game g-7f3a9c1e with secret and nonce
    FR-->>LLM: game id g-7f3a9c1e, commitment 9c1e...b04d
    Note over LLM,FR: The model gets only the game id and the commitment.<br/>It never sees the secret.
    LLM-->>User: Got one. Game g-7f3a9c1e, commitment 9c1e...b04d. Your guess?
    loop Each wrong guess
        User->>LLM: 50
        LLM->>FR: check_guess(g-7f3a9c1e, 50)
        FR->>Store: load g-7f3a9c1e
        FR-->>LLM: lower
        LLM-->>User: Lower!
    end
    User->>LLM: 23
    LLM->>FR: check_guess(g-7f3a9c1e, 23)
    FR-->>LLM: correct, 6 guesses
    LLM->>FR: reveal_secret_number(g-7f3a9c1e)
    FR->>Store: load, then delete g-7f3a9c1e
    FR-->>LLM: value 23, nonce 5a0f..., context
    LLM-->>User: Correct, it was 23 after 6 guesses. Nonce 5a0f... proves it.
    User->>User: SHA-256(tag, nonce, 23, context) equals 9c1e...b04d
```

Later turns work because the game id is in the visible chat history. The adapter hides its own tool exchanges, so the model must say the id in its reply, and the system note tells it to.

## 4. Secret game states

```mermaid
stateDiagram-v2
    [*] --> Active: start_secret_number
    Active --> Active: check_guess, wrong
    Active --> Solved: check_guess, correct
    Active --> Revealed: reveal_secret_number
    Solved --> Revealed: reveal_secret_number
    Active --> Expired: time limit passes
    Solved --> Expired: time limit passes
    Revealed --> [*]
    Expired --> [*]
```

- **Expired** deletes the secret and the nonce, so that game's commitment can never be opened.
- Hosts that pass `--no-model-reveal` (MCP) or `allow_model_reveal=False` (adapters) keep the model from reaching **Revealed** on its own. Only the host can reveal.

## 5. Public draw: pick a winner

A public draw lets anyone check a raffle without trusting the host. The result depends on a drand round that did not exist when the draw was announced.

```mermaid
sequenceDiagram
    autonumber
    actor Host as Host app
    participant FR as fair-random
    participant D as drand network
    actor Anyone as Any entrant

    Host->>FR: announce_public_draw(entrants, winners=1)
    FR->>D: what is the latest round?
    D-->>FR: round R
    FR->>FR: target round T = R + 20 (about 60 s ahead)<br/>announcement = SHA-256 of entrants, winners and T
    FR-->>Host: draw id d-91c2, announcement hash, target round T
    Host-->>Anyone: publish the announcement before round T exists
    Note over FR,D: Nobody knows the randomness of round T yet, including the host.
    FR->>D: fetch round T once it is published
    D-->>FR: randomness and BLS signature for round T
    FR->>FR: check the signature (optional extra)<br/>winners = derive(randomness, announcement)
    FR-->>Host: winners and a proof bundle
    Host-->>Anyone: publish the winners and the proof
    Anyone->>D: fetch round T
    Anyone->>Anyone: re-derive with the published spec and compare winners
```

## 6. MCP client

Any MCP client, such as Claude Desktop or an IDE, gets the tools without code changes.

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Client as MCP client
    participant LLM as Model
    participant S as fair-random-mcp

    Client->>S: initialize, then tools/list
    S-->>Client: random_int, coin_flip, roll_dice, shuffle, pick,<br/>start_secret_number, check_guess, reveal_secret_number, verify_commitment
    User->>Client: Shuffle our team list for the standup order
    Client->>LLM: prompt + tool definitions
    LLM-->>Client: tool use: shuffle(items)
    Client->>S: tools/call shuffle
    S-->>Client: shuffled list + receipt id
    Client->>LLM: tool result
    LLM-->>Client: Standup order: Priya, Tom, Ana, Ben
    Client-->>User: Standup order: Priya, Tom, Ana, Ben
    Note over Client,S: The MCP server never sees the final reply,<br/>so the relay check needs the SDK adapter or the gateway.
```

## 7. Intent detector

```mermaid
flowchart LR
    M["Last user message"] --> N["Normalize<br/>lowercase, number words to digits"]
    N --> R["Pattern rules per intent<br/>number, coin, dice, shuffle, pick, secret game"]
    R --> S["Score each intent from 0 to 1<br/>keywords, verbs, ranges, lists"]
    S --> T{"Best score"}
    T -->|"0.8 or more"| F["Force the matching tool"]
    T -->|"0.4 to 0.8"| H["Offer the tools, tool_choice on auto,<br/>system note nudges tool use"]
    T -->|"below 0.4"| P["Offer the tools with no nudge<br/>or skip them with inject=on_intent"]
```

Illustrative scores:

| Message | Intent | Score | Parameters |
|---|---|---|---|
| "Pick a random number between 1 and 50" | `number` | 0.95 | low 1, high 50 |
| "Flip a coin" | `coin` | 0.95 | |
| "Roll 2d6" | `dice` | 0.9 | sides 6, count 2 |
| "Shuffle these names: Ana, Ben, Tom" | `shuffle` | 0.9 | |
| "Who should go first, Ana or Ben?" | `pick` | 0.6 | |
| "Think of a number and I'll guess it" | `secret_game` | 0.9 | |
| "Pick a good name for my cat" | `none` | 0.2 | |

The last row shows why the detector scores instead of matching keywords: "pick" alone does not mean random.

The detector reads parameters only for number ranges and dice. Items to shuffle or pick come from the model's tool call, because pulling names out of free text is unreliable.

## 8. Relay check and draw cap

**Relay check**, after the model's final reply:

```mermaid
flowchart TD
    A["Final reply text"] --> B["Collect this turn's draws<br/>from the ledger"]
    B --> C{"Any draws?"}
    C -->|no| OK["Return the reply"]
    C -->|yes| D["Look for each drawn value in the reply<br/>numbers as whole tokens, heads or tails,<br/>picked items, shuffled items in order"]
    D --> E{"All found?"}
    E -->|yes| OK
    E -->|no| F{"on_relay_mismatch"}
    F -->|"retry, first time"| G["Retry once with a note<br/>listing the exact values"]
    F -->|"warn, or retry already used"| H["Return the reply<br/>receipt marked relay_ok = false"]
    F -->|raise| I["Raise RelayMismatchError"]
```

**Draw cap**, on every fair-random tool call:

```mermaid
flowchart LR
    A["Model calls a fair-random tool"] --> B{"Draws this turn<br/>under the cap?"}
    B -->|yes| C["Draw, write a receipt,<br/>return the value"]
    B -->|no| D["Return: draw limit reached,<br/>use the results you have"]
    C --> E["Every draw stays visible in fr.receipts()"]
    D --> E
```

## 9. Bench pipeline

```mermaid
flowchart LR
    subgraph providers["Providers"]
        direction TB
        p1["Claude CLI on a subscription"]
        p2["Groq free tier"]
        p3["Gemini free tier"]
        p4["OpenAI and Anthropic APIs<br/>paid, optional"]
    end
    providers --> run["bench run<br/>N calls per model<br/>baseline and wrapped"]
    run --> raw[("bench/data/*.jsonl<br/>every raw reply")]
    raw --> parse["Parse the model's final text"]
    parse --> stats["Stats: chi-square, top value, ends in 7,<br/>distinct values, entropy,<br/>tool-call rate, relay accuracy"]
    stats --> chart["Charts and tables<br/>README hero image"]
    raw -.->|"CI redraws from cached data, no API keys"| chart
```

The wrapped condition is charted from the model's final text, not from the draw log. That way it measures whether the model relays the draw, not whether the CSPRNG works.

## 10. CI and release

```mermaid
flowchart LR
    pr["Push or pull request"] --> lint["ruff lint and format check"]
    lint --> types["mypy --strict"]
    types --> tests["pytest on Python 3.10 to 3.15<br/>coverage at least 90%"]
    tests --> stat["Statistical tests<br/>alpha 1e-6"]
    stat --> build["Build sdist and wheel<br/>check metadata"]
    tag["Tag vX.Y.Z"] --> rel{"All checks green?"}
    build --> rel
    rel -->|yes| pypi["Publish to PyPI<br/>trusted publishing, no tokens"]
    rel -->|yes| ghcr["Build and push the Docker image<br/>ghcr.io, amd64 and arm64"]
    rel -->|yes| ghr["GitHub release<br/>notes from CHANGELOG.md"]
```

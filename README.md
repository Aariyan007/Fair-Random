# fair-random

**Language models are bad at random. With fair-random, a real random number generator makes the pick and the model only relays it.**

> [!WARNING]
> **Status: design phase.** There is no code yet, and `pip install fair-random` does not work. The API on this page is the planned interface. The design is in [docs/architecture.md](docs/architecture.md) and [docs/flows.md](docs/flows.md). Feedback is welcome in the issues.

## The problem

Ask a language model for a random number and it predicts the most likely answer instead of drawing a fair one. The most likely answer is the same few numbers, over and over.

Before writing any code, we measured current models (December 2026). Each one got the same prompt 250 times: *"Pick a random number between 1 and 50. Reply with only the number."*

| Model | Most common picks | Distinct values used (of 50) | Picks ending in 7 |
|---|---|---|---|
| Claude Sonnet 5.5 | 37 (100%) | 1 | 100% |
| Claude Haiku 5.5 | 37 (72%), 27 (15%), 17 (12%) | 4 | 99.6% |
| Claude Opus 5.5 | 27 (53%), 37 (42%) | 4 | 98% |
| Claude Haiku 5.5, thinking on | 37 (84%), 27 (15%) | 4 | 99.6% |
| **Fair reference** (OS random generator) | 26 (4%) | **49** | **9%** |

A fair picker uses nearly all 50 values, and about 10% of its picks end in 7. The models used one to four values, and almost every pick ended in 7. Turning thinking on made the bias stronger.

This matters wherever randomness is the point: games, raffles, picking a winner, shuffling a list, assigning A/B groups, or sampling test data.

<details>
<summary>How this was measured, and the caveats</summary>

- Calls went through the Claude Code CLI (`claude -p`) with the system prompt "You are a helpful assistant.", no tools, default sampling and low effort. The "thinking on" row used the default effort.
- The CLI adds a little context of its own, such as the working directory and the date. No priming was visible: numbers from that context were never picked.
- Only Anthropic models so far. The full benchmark in `bench/` will call provider APIs directly, add other vendors and publish every raw reply.

</details>

## The idea

The model never chooses the number. A cryptographically secure random number generator (CSPRNG) chooses it, and the model passes it on.

```mermaid
flowchart LR
    U["User: pick a number from 1 to 50"] --> M["LLM"]
    M -->|"tool call: random_int(1, 50)"| F["fair-random<br/>OS CSPRNG"]
    F -->|"23, plus a receipt"| M
    M --> A["Reply: 23"]
    F -.->|"relay check: does the reply match the draw?"| A
```

fair-random plugs in at three points:

| Where | How it works | Who it is for |
|---|---|---|
| **SDK adapters** | Wraps your OpenAI or Anthropic client, adds random tools to each request and runs them locally | Apps that call a model API |
| **MCP server** | Serves the same tools over the Model Context Protocol | Claude Desktop, IDEs, any MCP client |
| **Gateway middleware** (later) | Runs inside an LLM gateway, before the request reaches the model | Teams with a shared gateway |

## Planned usage

These snippets show the target API. They do not run yet.

**Wrap an OpenAI client**

```python
from openai import OpenAI
import fair_random

client = fair_random.wrap(OpenAI())  # a patched copy, still typed as OpenAI

reply = client.chat.completions.create(
    model="gpt-5-mini",
    messages=[{"role": "user", "content": "Pick a random number between 1 and 50."}],
)
print(reply.choices[0].message.content)  # the number came from the OS CSPRNG
```

**Wrap an Anthropic client**

```python
from anthropic import Anthropic
import fair_random

client = fair_random.wrap(Anthropic())

reply = client.messages.create(
    model="claude-sonnet-5-5",
    max_tokens=200,
    messages=[{"role": "user", "content": "Flip a coin for me."}],
)
```

**Settings and receipts**

```python
fr = fair_random.FairRandom(
    max_draws_per_turn=8,         # stops the model from re-rolling until it likes a result
    on_relay_mismatch="retry",    # the reply must contain the drawn value
)
client = fr.wrap(OpenAI())

# ... make calls ...

for receipt in fr.receipts():
    print(receipt.tool, receipt.values, receipt.source, receipt.drawn_at)
```

**A secret number the model never sees**

```text
User:  Think of a number from 1 to 100 and I'll guess it.
Model: Got one. Game g-7f3a9c1e, commitment 9c1e...b04d. Your guess?
User:  50
Model: Lower.        (from the check_guess tool: the model still does not know the number)
...
Model: Correct, it was 23. Nonce 5a0f...: hash it with 23 and you get the commitment.
```

**MCP server**

```bash
pip install "fair-random[mcp]"
fair-random-mcp                                         # stdio
docker run -i --rm ghcr.io/aariyan007/fair-random-mcp   # or Docker
```

```json
{
  "mcpServers": {
    "fair-random": { "command": "fair-random-mcp" }
  }
}
```

## Planned features

- **Unbiased draws:** integers, coin flips, dice, shuffles and picks from the OS CSPRNG (`secrets`), with no modulo bias.
- **Secret values with commit-reveal:** the secret stays out of the model's context until reveal, and anyone can check the SHA-256 commitment afterwards.
- **Public, verifiable draws:** bind a raffle to a future [drand](https://drand.love) beacon round, so anyone can re-derive the winner.
- **Re-roll guard:** a per-turn draw cap, and receipts that list every draw.
- **Relay check:** confirms the model's reply contains the drawn value.
- **Intent detection:** forces the tool when a request is clearly about randomness, so the model cannot skip it and answer 37.
- **Leak protection:** secrets never appear in `repr()`, logs, traces or tool results before reveal.
- **Typed:** clean under `mypy --strict`, and ships `py.typed`.

## How it fits together

```mermaid
flowchart TB
    subgraph integrations["Integrations"]
        direction LR
        oa["OpenAI adapter"]
        an["Anthropic adapter"]
        mcp["MCP server"]
        gw["Gateway middleware (later)"]
    end
    subgraph core["Core"]
        direction LR
        tools["Tools and dispatcher"]
        draws["Unbiased draws"]
        commit["Commit-reveal and secret store"]
        ledger["Ledger, receipts, re-roll cap"]
        checks["Intent detector and relay check"]
    end
    subgraph randomness["Randomness"]
        direction LR
        os["OS CSPRNG"]
        drand["drand beacon, public draws only"]
    end
    oa --> tools
    an --> tools
    mcp --> tools
    gw --> tools
    oa --> checks
    an --> checks
    gw --> checks
    tools --> draws
    tools --> commit
    tools --> ledger
    draws --> os
    commit --> os
    tools -.-> drand
```

The full component, data model, sequence and state diagrams are in [docs/architecture.md](docs/architecture.md) and [docs/flows.md](docs/flows.md).

## Roadmap

| Milestone | Scope |
|---|---|
| 1 | Core, OpenAI and Anthropic adapters (sync and async, non-streaming), bench with before and after charts |
| 2 | MCP server (stdio and HTTP) and Docker image |
| 3 | First PyPI release, 0.1.0 |
| Later | Streaming, gateway middleware, Gemini adapter, TypeScript port |

## Contributing

The design is open for review. Open an issue for anything that looks wrong or missing, especially the [open questions](docs/architecture.md#14-open-questions).

To work on the code, install [uv](https://docs.astral.sh/uv/), then run these from the repository root:

```bash
uv sync                              # create .venv with the package and the dev tools
uv run pytest --cov                  # every test, with coverage (at least 90%)
uv run pytest -m "not statistical"   # skip the statistical checks of the generator
uv run ruff format && uv run ruff check
uv run mypy                          # strict type checking
```

## License

[MIT](LICENSE)

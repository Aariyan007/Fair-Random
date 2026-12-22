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

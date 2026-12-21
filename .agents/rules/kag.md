---
trigger: always_on
description: kag-harness-universal core operating rules
---

# kag-harness-universal Agent Instructions

This repository operates a local, zero-API-key, zero-vector KAG-style knowledge base (KB).
All commands use `uv run` so they work identically on macOS, Linux, and Windows.

## Core Rules

1. **Answer in plain Korean** when speaking to the user, citing real evidence returned by `uv run scripts/query.py`. Standard KB paths: `kb/`, `examples/shop/kb`, `examples/town-library/kb`.
2. **Evidence or unverified**: anything without an evidence record is shown as `미확인` (`heuristic`). Never invent citations.
3. **Single write gateway**: NEVER edit `kb/**/dumps/*`, `kb.db*`, `.state/jsonstore.json`, or already-applied `packs/*/migrations/*` directly. Use `uv run scripts/record.py`, `uv run scripts/review.py`, `uv run scripts/promote.py`, `uv run scripts/build.py`, and `uv run scripts/migrate.py`.
4. **No secret reads**: never read `.env*` (except `.env.example`), `*.pem`, `*.key`, `*.p12`, `*.jks`, `*.keystore`, `id_rsa*`, `id_ed25519*`, `.netrc`, `.npmrc`, `.pypirc`, or files whose names contain `secret` or `credential`.
5. **Fetch freshness**: if any command exits with code `4`, run `uv run scripts/fetch.py --kb <dir>` and retry.
6. **Independent review**: never review or promote rows you wrote yourself; delegate verification to `kb-reviewer` with only the row and its evidence.
7. **Projections are generated**: edit only `agent-src/` and run `uv run scripts/project.py`. Verify with `uv run scripts/project.py --check`.

---
trigger: always_on
description: kag-harness-universal core operating rules
---

# kag-harness-universal

Zero-API-key, zero-vector KAG knowledge base (`uv run` on macOS/Linux/Windows).

## Rules
1. Answer in plain Korean with real citations from `uv run scripts/query.py` (`kb/`, `examples/shop/kb`, `examples/town-library/kb`).
2. Mark claims without evidence as `미확인` (`heuristic`); never invent citations.
3. Single write gateway: never edit `kb/**/dumps/*`, `kb.db*`, or applied `packs/*/migrations/*` directly. Use `scripts/record.py`, `review.py`, `promote.py`, `build.py`, `migrate.py`.
4. Never read `.env*` (except `.env.example`), keys/certs (`*.pem`, `*.key`, `id_rsa*`, `id_ed25519*`), or `*secret*`/`*credential*` files.
5. Exit code `4` = stale fetch; run `uv run scripts/fetch.py --kb <dir>` and retry.
6. Independent review: never promote your own rows; delegate to `kb-reviewer` with only row + evidence.
7. Edit only `agent-src/`, then run `uv run scripts/project.py` (check with `--check`).

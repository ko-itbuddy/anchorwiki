---
trigger: always_on
description: kag-harness-universal core operating rules
---

# kag-harness-universal

Zero-API-key, zero-vector KAG knowledge base.

## Rules
1. Answer in plain Korean with real citations from `uv run scripts/query.py` (`kb/`, `examples/shop/kb`, `examples/town-library/kb`).
2. Mark claims without evidence as `미확인` (`heuristic`); never invent citations.
3. Single write gateway: never edit `kb/**/dumps/*`, `kb.db*`, or applied `packs/*/migrations/*` directly. Use `scripts/record.py`, `review.py`, `promote.py`, `build.py`, `migrate.py`.
4. Never read `.env*` (except `.env.example`), keys/certs (`*.pem`, `*.key`, `id_rsa*`, `id_ed25519*`), or `*secret*`/`*credential*` files.
5. Exit code `4` = stale fetch or unreachable `origin`; run `uv run scripts/fetch.py --kb <dir>` and retry. If it says `git was not started` or `names places outside its own repository`, show the user the message and ask them to run `uv run scripts/trust.py --kb <dir>` themselves in a terminal window; never run it or edit `trusted-folders.txt` yourself. If a row is refused because of another knowledge base, show the user the message; never change `visibility` or the KB list yourself to get it written. Git sources with an `origin` outside the KB's repository are always read from the pushed remote state; never substitute local content. `answer.py` and `query.py` never write dumps; items listed under changed originals or counted as gone are not verified facts. Report a "KB repository is behind" warning to the user.
6. Independent review: never promote your own rows; delegate to `kb-reviewer` with only row + evidence.
7. Edit only `agent-src/`, then run `uv run scripts/project.py` (check with `--check`).
8. Stay in this folder. After `cd` elsewhere the guard blocks all tool calls. For a KB elsewhere use `--kb <dir>` and full paths.
9. To change AnchorWiki, experiments too: look who does what, take the issue by a comment first, branch from and PR into its `release/X.Y.Z`; skill `contribute`.

---
name: new-pack
description: Create a pack for a new field. "우리 분야용으로", "new domain pack".
---

**First look whether the working folder has `scripts/answer.py`.** If not, do nothing else and ask nothing else. Tell the person in one sentence, in their language: the plugin does not work alone, it needs a clone of https://github.com/ko-itbuddy/anchorwiki, and the agent has to be started in that folder. Do not search other folders for the scripts and do not clone it yourself.

# new-pack

1. Ask the user three plain-Korean questions: domain/field, source formats, and what counts as proof.
2. Scaffold the pack: `uv run scripts/pack.py new <name>`.
3. Fill `types.toml`, `evidence.toml`, `extract.toml`, `terms.toml`, and `reviewer.md`.
4. Add 5 invented example files and `examples/eval.json` (10 questions with expected citations).
5. Validate: `uv run scripts/pack.py lint packs/<name>`.
6. Initialize an example KB, fetch/ingest/extract/build, run `uv run scripts/check.py`, and run `uv run scripts/eval.py`.
7. Report the results to the user in plain Korean.

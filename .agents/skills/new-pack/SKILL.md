---
name: new-pack
description: Create a pack for a new field. "우리 분야용으로", "new domain pack".
---

# new-pack

1. Ask the user three plain-Korean questions: domain/field, source formats, and what counts as proof.
2. Scaffold the pack: `uv run scripts/pack.py new <name>`.
3. Fill `types.toml`, `evidence.toml`, `extract.toml`, `terms.toml`, and `reviewer.md`.
   For a wiki that has a pack already, a small pack beside it needs only `pack.toml` and `types.toml`; a type with a `role` joins the types of the other packs. Bring it in with `uv run scripts/pack.py add '<folder>' --kb <dir>`. When it says `nothing written`, show the user what would need a new review before you add `--apply`.
4. Add 5 invented example files and `examples/eval.json` (10 questions with expected citations).
5. Validate: `uv run scripts/pack.py lint packs/<name>`.
6. Initialize an example KB, fetch/ingest/extract/build, run `uv run scripts/check.py`, and run `uv run scripts/eval.py`.
7. Report the results to the user in plain Korean.

---
name: new-pack
description: Create a pack for a new field. "우리 분야용으로", "new domain pack".
---

# new-pack

1. Ask the user three plain-Korean questions: domain/field, source formats, and what counts as proof.
2. Scaffold the pack: `uv run scripts/pack.py new <name>`.
3. Fill `types.toml`, `evidence.toml`, `extract.toml`, `terms.toml`, and `reviewer.md`.
4. Add 5 invented example files and `examples/eval.json` (10 questions with expected citations).
5. Validate: `uv run scripts/pack.py lint packs/<name>`.
6. Try it with an example KB. It lies in `examples/kb`, because `eval.py` reads the `eval.json` beside the KB folder; a location that is not a full path starts at the KB folder, so `..` is `examples`:
   1. `uv run scripts/init.py --pack packs/<name> --name <name>-example --visibility private --kb packs/<name>/examples/kb`
   2. `uv run scripts/add_source.py examples .. --kind doc --kb packs/<name>/examples/kb`
   3. `uv run scripts/update.py --kb packs/<name>/examples/kb`
   4. `uv run scripts/check.py --kb packs/<name>/examples/kb`
   5. `uv run scripts/eval.py --kb packs/<name>/examples/kb`: `cited=` has to name all questions.
7. Report the results to the user in plain Korean.

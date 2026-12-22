---
name: ask
description: Answer questions from the KB with citations. "어디서 처리해?", "근거가 뭐야?", "where is this handled?".
---

# ask

1. Run the DB-first static sync + standardized answer script:
   ```bash
   uv run scripts/answer.py --kb <dir> "<question>"
   ```
   Standard KB paths: `kb/`, `examples/shop/kb`, `examples/town-library/kb`.
   (`answer.py` automatically runs static sync first so Git commit hashes and document revisions are fresh before querying SQLite.)
2. For custom multi-hop graph queries, pass `--plan <plan.json>` using `Seed`, `Expand`, `Path`, `Chunks`, `Filter`, `Sort`, `Count`, `Source`, `Drift`, `Output` (literal node IDs allowed in `Path.a`/`Path.b`).
3. Explain the Python output to the user in plain Korean, keeping the provenance table intact:
   - Confidence badge (`[confirmed:model]`: another model checked it against the evidence, no person did; `[confirmed:person]`: a person confirmed it; `[tool-checked]`: found by a tool in the code, not reviewed; `[heuristic:미확인]`). Copy the badge exactly as printed, and keep a note such as `[address reviewed by a model only: ...]` or `[address not reviewed: ...]` beside its relation
   - Source repo/space + exact locator (`file:line`, article, `figma:<file_key>/<node_id>`, `confluence:<page_id>`)
   - Commit hash / document version (`git:<sha>`, `rev:<n>`, `effective:<date>`)
4. Never invent citations; mark unsupported claims as `미확인`. When the packet has no evidence, say so and offer the next step: `map` for how screens and APIs connect, `refresh` for content that looks outdated, `add-source` for something not registered.

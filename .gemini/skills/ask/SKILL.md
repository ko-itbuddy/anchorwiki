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
3. Before you answer, read the excerpt or source line of every row you want to use, and ask: does this text state what was asked? A row that is found is not yet an answer, also when it carries no mark. A rule about late returns does not say whether a fee can be paid by card.
   - The text states it: answer from it and cite it.
   - `[weak: ...]` or `[검토 안 된 일상어로만 찾음: ...]` (`found only through unreviewed everyday words` in `query.py`) on the row: never give it as the answer. The mark does not go away because the text sounds right.
   - `[undecided: ...]`: it is recorded that this is still open. Say so; do not turn it into a rule.
   - No row states it: say first that the KB does not answer this question. Then say what is recorded nearby, with its citation, and that it is about something else. Do not conclude yes or no from it, and do not fill the gap from general knowledge.
   - `맞는 기록이 없습니다` / `RESULT nothing`: ask once more with the similar words it lists, if they mean what the user meant. Still nothing: say that the KB does not hold it.
   When a line `넓혀 찾은 말` / `searched "X" as "Y"` changes what was asked, tell the user.
4. Explain the Python output to the user in plain Korean, keeping the provenance table intact:
   - Confidence badge (`[confirmed:model]`: another model checked it against the evidence, no person did; `[confirmed:person]`: a person confirmed it; `[tool-checked]`: found by a tool in the code, not reviewed; `[heuristic:미확인]`). Copy the badge exactly as printed, and keep a note such as `[address reviewed by a model only: ...]` or `[address not reviewed: ...]` beside its relation
   - Source repo/space + exact locator (`file:line`, article, `figma:<file_key>/<node_id>`, `confluence:<page_id>`)
   - Commit hash / document version (`git:<sha>`, `rev:<n>`, `effective:<date>`)
5. Never invent citations; mark unsupported claims as `미확인`. When the question is not answered, offer the one next step that fits: `build-terms` when the right row exists but was not found or was found only through unreviewed words, `map` for how screens and APIs connect, `refresh` for content that looks outdated, `add-source` for something not registered.

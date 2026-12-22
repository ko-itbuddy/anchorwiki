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
3. Before you answer, read the excerpt or source line of every row you want to use, and ask: does this text state what was asked? A row that is found is not yet an answer, also when it carries no mark. A rule about late returns does not say whether a fee can be paid by card. What the marks look like is listed under "Marks" below.
   - An unmarked row states it: answer from it and cite it.
   - A row marked as fitting only **in part** is never given as the answer; the mark does not go away because the text sounds right.
   - **Leads** are listed behind the answer and are no part of it: only words that nobody has reviewed led to them. When the question is already answered, leave them out. Otherwise read the source line of the lead. If it is about what was asked, say after "the KB does not answer this question" what it states, cite it with its badge, and say that it was found only through an unreviewed word. If it is about something else, leave it out. A lead marked as standing in the answer too counts as the row in the table.
   - A row marked as **open**: it is recorded that this is not decided yet. Say so; do not turn it into a rule.
   - No unmarked row states it: say first that the KB does not answer this question. Then say what is recorded nearby, with its citation and mark. Do not conclude yes or no from it, and do not fill the gap from general knowledge.
   - The output says **nothing** was found: ask once more with the similar words it lists, if they mean what the user meant. Still nothing: say that it is not recorded, and add a lead that fits.
   - The output says the search was **widened**, and that changes what was asked: tell the user.
4. Explain the Python output to the user in plain Korean, keeping the provenance table intact:
   - Confidence badge (`[confirmed:model]`: another model checked it against the evidence, no person did; `[confirmed:person]`: a person confirmed it; `[tool-checked]`: found by a tool in the code, not reviewed; `[heuristic:미확인]`). Copy the badge exactly as printed, and keep a note such as `[address reviewed by a model only: ...]` or `[address not reviewed: ...]` beside its relation
   - Source repo/space + exact locator (`file:line`, article, `figma:<file_key>/<node_id>`, `confluence:<page_id>`)
   - Commit hash / document version (`git:<sha>`, `rev:<n>`, `effective:<date>`)
5. Never invent citations; mark unsupported claims as `미확인`. When the question is not answered, offer the one next step that fits: `build-terms` when the right row exists but was not found or is only a lead, `map` for how screens and APIs connect, `refresh` for content that looks outdated, `add-source` for something not registered.

## Marks

As printed by `answer.py`, then by `query.py`:

- in part: `[weak: 질문의 일부만 맞음]`, `[weak: holds only a part of the question]`
- lead: `답이 아닌 단서`, `[leads]`; the words that led there: `검토 안 된 일상어로만 찾음`, `found only through unreviewed everyday words`
- lead that stands in the answer too: `위의 표에도 있음`, `also in the answer`
- open: `[undecided: 아직 정해지지 않음]`, `[undecided: `
- nothing: `맞는 기록이 없습니다`, `RESULT nothing`
- widened: `넓혀 찾은 말`, `searched` (at the start of a line)

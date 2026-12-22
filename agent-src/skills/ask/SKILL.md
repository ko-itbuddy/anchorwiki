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
   - A row with a **doubt** mark is never given as the answer; the mark does not go away because the text sounds right. Such rows stand behind the ones found without them. Leave them out when an unmarked row answers, or name one as "also recorded, perhaps related".
   - A row with the **open** mark: it is recorded that this is not decided yet. Say so; do not turn it into a rule.
   - No unmarked row states it: say first that the KB does not answer this question. Then say what is recorded nearby, with its citation and mark. Do not conclude yes or no from it, and do not fill the gap from general knowledge.
   - The output says **nothing** was found: ask once more with the similar words it lists, if they mean what the user meant. Still nothing: say that the KB does not hold it.
   - The output says the search was **widened**, and that changes what was asked: tell the user.
4. Explain the Python output to the user in plain Korean, keeping the provenance table intact:
   - Confidence badge (`[confirmed:model]`: another model checked it against the evidence, no person did; `[confirmed:person]`: a person confirmed it; `[tool-checked]`: found by a tool in the code, not reviewed; `[heuristic:미확인]`). Copy the badge exactly as printed, and keep a note such as `[address reviewed by a model only: ...]` or `[address not reviewed: ...]` beside its relation
   - Source repo/space + exact locator (`file:line`, article, `figma:<file_key>/<node_id>`, `confluence:<page_id>`)
   - Commit hash / document version (`git:<sha>`, `rev:<n>`, `effective:<date>`)
5. Never invent citations; mark unsupported claims as `미확인`. When the question is not answered, offer the one next step that fits: `build-terms` when the right row exists but was not found or was found only through unreviewed words, `map` for how screens and APIs connect, `refresh` for content that looks outdated, `add-source` for something not registered.

## Marks

As printed by `answer.py`, then by `query.py`:

- doubt, only a part of the question fits: `[weak: 질문의 일부만 맞음]`, `[weak: holds only a part of the question]`
- doubt, found only through words nobody has reviewed: `검토 안 된 일상어로만 찾음`, `found only through unreviewed everyday words`
- open: `[undecided: 아직 정해지지 않음]`, `[undecided]`
- nothing: `맞는 기록이 없습니다`, `RESULT nothing`
- widened: `넓혀 찾은 말`, `searched` (at the start of a line)

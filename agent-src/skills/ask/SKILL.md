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
3. A row marked as fitting only **in part** counts as an answer when its cited sentence states what was asked; keep the mark beside it. **Leads** and rows marked **open** are not the answer. How the marks look is listed under "Marks".
4. Of decisions, only one in force is the answer. Replaced: name the one that replaced it. Two in conflict, or doubt about the newest: say so and do not choose. Open: say who decides and what is used until then.
5. Explain the Python output to the user in plain Korean, keeping the provenance table intact:
   - Confidence badge (`[confirmed:model]`: another model checked it against the evidence, no person did; `[confirmed:person]`: a person confirmed it; `[tool-checked]`: found by a tool in the code, not reviewed; `[heuristic:미확인]`). Copy the badge exactly as printed, and keep a note such as `[address reviewed by a model only: ...]` or `[address not reviewed: ...]` beside its relation
   - Source repo/space + exact locator (`file:line`, article, `figma:<file_key>/<node_id>`, `confluence:<page_id>`)
   - Commit hash / document version (`git:<sha>`, `rev:<n>`, `effective:<date>`)
   - Dates as printed, when the user asks how old something is: beside the citation, when the original last changed; behind the summary, when the wiki got the row. "Or earlier" stays with the date.
6. Never invent citations; mark unsupported claims as `미확인`. When the packet has no evidence, say so and offer the next step: `map` for how screens and APIs connect, `refresh` for content that looks outdated, `add-source` for something not registered.

## Marks

As printed by `answer.py`, then by `query.py`:

- in part: `[weak: 질문의 일부만 맞음]`, `[weak: holds only a part of the question]`
- lead: `답이 아닌 단서`, `[leads]`; the words that led there: `검토 안 된 일상어로만 찾음`, `found only through unreviewed everyday words`
- lead that stands in the answer too, and counts as that row: `위의 표에도 있음`, `also in the answer`
- open, recorded but not decided yet: `[undecided: 아직 정해지지 않음]`, `[undecided: `
- in force: `[valid since `; replaced: `[replaced by `; in conflict: `[conflicts with `; not certain: `what holds now is not certain`, `[not certain: `; from before states were recorded: `[state not recorded]`

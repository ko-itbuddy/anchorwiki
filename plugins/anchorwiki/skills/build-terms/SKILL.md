---
name: build-terms
description: Add everyday words and links. "검색에 안 나와", "같은 말로 묶어", "search misses this".
---

**First look whether the working folder has `scripts/answer.py`.** If not, do nothing else and ask nothing else. Tell the person in one sentence, in their language: the plugin does not work alone, it needs a clone of https://github.com/ko-itbuddy/anchorwiki, and the agent has to be started in that folder. Do not search other folders for the scripts and do not clone it yourself.

# build-terms

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

Words only help a search to find a row. They are never evidence and never cited.

1. Find the row the user meant: `uv run scripts/query.py --kb <dir> '<words of the row itself>'`. If no row holds it, words do not help: say that it is not recorded and offer `add-source` or `record`.
2. Choose the kind:
   - What people call **one row**: everyday words, step 3.
   - Two words that mean the same **everywhere**: `concept`, `term`, `concept_rel` and `node_concept` rows via `uv run scripts/record.py` as `heuristic`, checked with `review`.
3. Add everyday words: `uv run scripts/words.py --kb <dir> --row '<id>' --add 'word; two words'`. For many rows, take them from `--missing` and give `--file words.json` with `{"<id>": ["word", "two words"]}`.
   - 6 to 10 short phrases for a row, 1 to 4 words each, as people who do not know the official name would say it. Name what sets this row apart from the rows beside it.
   - Add no fact, number or rule that the row does not state.
   - A word that already belongs to a term or another row is refused. Choose a word that means only this row. A word that was refuted for this row is refused for good; do not try it again in another spelling. Use `--reason '<why both have it>'` only when both really have it.
   - Do not read `eval.blind.json`, and do not copy the questions of an eval file.
4. `uv run scripts/build.py --kb <dir>`.
5. Have the words reviewed. Until then they change no answer; the rows they lead to are only named behind it as leads.
   - `uv run scripts/words.py --kb <dir> --review` prints one row, its unreviewed words and the rows beside it (`--row '<id>'` for a certain row).
   - Give ONLY this JSON to `kb-reviewer`. It must not be the agent that wrote the words.
   - Save the list of verdicts it returns to a file outside the KB and run `uv run scripts/words.py --kb <dir> --judge <file>`. A mistake in one verdict writes none of them.
   - Repeat until it prints `ok words review none`, then build again.
6. Measure with `uv run scripts/eval.py --kb <dir>` when the KB has questions for it. Exit 1 means below the floor, or no questions.

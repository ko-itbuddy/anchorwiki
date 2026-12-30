---
name: build-terms
description: Add everyday words and links. "search misses this".
---

# build-terms

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

Words only help a search to find a row. They are never evidence and never cited.

**Keywords: the first way.** A wiki has few keywords, and many words lead to each. Do this when `map.py` or `update.py` printed a `words:` line, or when nobody named one row.

a. `uv run scripts/words.py --kb <dir> --ask` prints the keywords with their words, and the words of names that lead nowhere, each with places. It joins the certain ones itself first; its line `words: program n, Jev n, left n` counts them. When the user configured `auto_cli` (`codex` or `agy`) in `keyword-chooser.toml`, `uv run scripts/words.py --kb <dir> --auto` runs `--ask`, read-only CLI classification, and independent review in one command (obeying the same `public` / `allow_private` / `allow_kbs` / `deny_kbs` rules).
b. Jev API is used only with this user's own `TYPESAFE_API_KEY` and `keyword-chooser.toml` (private wikis stay out of Jev unless enabled by the user). If `--ask` or `--auto` reports `Jev off` or any open words, stop and report how many words remain before doing anything else. Continue with steps c-e only if the user explicitly requests model classification.
c. Give the open business words and their places to `kb-reader`. It returns only `{"choices": [{"word": "...", "choice": "<keyword>|none|nothing|unsure", "sure": true|false}]}`.
   - For `none` or `unsure`, or when the wiki has no keywords, ask `kb-writer` to propose keywords in `"new": [{"key": "settlement", "words": ["payout", "settlement"], "from": ["settle"], "reason": ""}]`. Use `words` for terms in the user's language and the language of the names, and `from` for the words in those names that lead to the keyword.
   - Judge by the places. A word with two meanings in its places is `nothing`, and so is a verb of programming.
d. Write both lists into one file outside the KB, then `uv run scripts/words.py --kb <dir> --answers <file>`. A `refused` or `waits` line says why; do not push a refused one through in another spelling.
e. `uv run scripts/build.py --kb <dir>`, then have the new words reviewed as in step 5. `--decisions` lists them.

**One row, or two words that mean the same:**

1. Find the row the user meant: `uv run scripts/query.py --kb <dir> '<words of the row itself>'`. If no row holds it, words do not help: say that it is not recorded and offer `add-source` or `record`.
2. Choose the kind:
   - What people call **one row**: everyday words, step 3.
   - Two words that mean the same **everywhere**: rows via `uv run scripts/record.py <table> --kb <dir> --json '{...}'`, checked with `review`. Each table takes exactly these columns, `evidence` as `<source>:<document>`:
     - To replace a refuted phrase on an existing keyword, keep its key and supply the new phrase with
       `uv run scripts/record.py concept --json '{"key": "<concept>", "phrase": "<new>", "confidence": "heuristic"}' --kb <dir>`.
     - `concept`: `{"key": "<key>", "phrase": "<word>", "confidence": "heuristic"}`
     - `term`: `{"term": "<other word>", "concept": "<key>", "origin": "agent", "evidence": "<place>", "confidence": "heuristic"}`
     - `node_concept`: `{"node_id": "<id>", "concept": "<key>", "evidence": "<place>", "confidence": "heuristic"}`
     - `concept_rel`: `{"src": "<key>", "rel": "isA", "dst": "<key>", "evidence": "<place>", "confidence": "heuristic"}`
3. Add everyday words: `uv run scripts/words.py --kb <dir> --row '<id>' --add 'word; two words'`. `--missing --count` gives the numbers by type. For many rows, take them from `--missing` and give `--file words.json` with `{"<id>": ["word", "two words"]}`.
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

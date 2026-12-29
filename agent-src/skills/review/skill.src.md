---
name: review
description: Check unconfirmed rows. "verify these facts".
---

# review

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

1. Fetch the next unreviewed row: `uv run scripts/review.py next --kb <dir>`. After filling the map, take only the filled rows: add `--filled`, or `--row-key '<key>'` for one.
   Many descriptions written by an AI: start with `uv run scripts/review.py next --kb <dir> --sample` and review the drawn `row_keys` one by one with `--row-key`. When `review_all_from_refuted` or more of them are refuted, review all the others too. Otherwise tell the user how many were not reviewed; they stay unconfirmed.
2. Invoke `kb-reviewer` with ONLY the returned JSON and the file its `checklist` names (no writer notes). It must not be the agent that wrote the row, and do not tell it the verdict you expect, also when asking again.
3. Record the verdict with the command under `ways` in the JSON that was reviewed. Its `--sha256` names the text that was read: when the row has changed since, nothing is written; go back to step 1 with `--row-key '<key>'`. Never take the hash from anywhere else. It counts as a model's verdict. Never use `--by-person`: when the user wants to confirm a row personally, give them the command to run in their own terminal. When it refuses because the evidence is changed or gone, go to step 7 of the `refresh` skill.
   A node or relation whose `evidence` is empty cannot pass by a model's review, and `review.py add` refuses it. Record `unresolved`, have its source recorded with `record.py ... --evidence '<place>'`, and review it again. No source to be found: show the user the row and give them the command with `--by-person` to run in their own terminal.
4. Act on the verdict:
   - `pass`: promote with `uv run scripts/promote.py '<key>' --kb <dir>`. When it refuses a base address because only part of the calls fit, another server fits as well, or no line of the server names the host of the address, the row stays unconfirmed: show the user what fits and give them `uv run scripts/review.py add --kb <dir> --row-key '<key>' --verdict pass --reason '<reason>' --by-person` to run in their own terminal, then promote.
   - `refuted`: the row does not become a fact. For a filled gap, the gap is open again and the refuted target is listed under `refuted`; the row itself stays unconfirmed with its reviews. The gap can be filled with another target if evidence shows one; the same target needs new evidence. A refuted `none` answer opens the gap again too (`none_refuted`).
   - `unresolved`: the row stays unconfirmed. Do not ask for another verdict on the same evidence: `review.py add` refuses a `pass` on it, after `refuted` as well. It stands after a merge too, whatever passes the other branch brings, and `check.py` (C9) names a confirmed row that has one. New evidence or a corrected row opens the review again; else a person decides with `--by-person`.
   - A line of the work log (`node:log.<date>.<id>`): only a session that did not write it can pass it, and a helper such as `kb-reviewer` counts as the session that started it. When `add` refuses, leave the line to another session or give the user `uv run scripts/log.py confirm <id>`.
5. Everyday words of single rows are not in this list; `uv run scripts/words.py --kb <dir> --review` hands them out. Follow step 5 of the `build-terms` skill.
6. Repeat until `next` prints `none`, then verify with `uv run scripts/build.py --kb <dir>` and `uv run scripts/check.py --kb <dir>`.

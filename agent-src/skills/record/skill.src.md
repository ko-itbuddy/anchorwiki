---
name: record
description: Save a fact with evidence, or link wikis. "note this fact".
---

# record

Not linked = not stored: a new item you write goes in one call with its relation (`--to 'REL' 'ID'` or `--from`, else `--alone 'because ...'`), the words people use (`--say 'a; b'`) and one question they would ask (`--ask`). Without them `record.py` writes nothing and says what to add (exit 2). No relation of the pack fits, or nothing stands beside it yet: `--alone`. Exit 7: its words wait for a review, so do it now, as step 5 of the skill `build-terms` says: run the printed `words.py --review` (all rows of a `many` file in one call), let another than you judge that JSON alone, and store the verdicts with `words.py --judge <file>`; that asks the question again. Never judge your own words; where your tool has no helper for that, review as the skill `review` says. Exit 6: another row came first for the question even so, and nothing is written; write the words of the question into its name or summary and run the call again. This is for a new item: one that is stored already is written again as before, with a note of what it lacks; a row that fills a gap (`--gap`) needs none of it. Words an older row has: it is shown, choose `--merge-into` (same), `--replaces`, or `--reason` (both, how they differ).

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

1. Never open or edit `kb/**/dumps/*` or `kb.db*`.
2. Call `uv run scripts/record.py <table> --kb <dir> --json '{...}' --evidence '<place>'` with `confidence: "heuristic"` and `origin: "agent"`. A `node` also takes the options named above.
   Point, never copy: what a skill, document or code already says becomes one item with one sentence and its place; its text stays where it is. Asked "is it recorded?", answer with the place; one line that points there is no gap. A `copied text` warning: rewrite that part as one sentence of your own.
   No row without a source: a new item or relation needs `--evidence` at a registered source; only what is written nowhere yet goes into a document in a git folder first (commit, `add_source.py`, cite it). Search words, reviews and open gaps need none.
   An `edge` joins two items. Which relation, and which way: `uv run scripts/record.py relations --between '<id>' '<id>' --kb <dir>` prints each that fits, with its row and what it can say (why, since when).
   A place is `<source>:<path>:<line>` or `<source>:<path>:<first>-<last>` in code, `<source>:<document>:<heading>` in a document, `<source>:<number or name>` for a whole ticket, page or screen (`tickets:SHOP-7`). The place that an answer printed can be given back as it is. Repeat `--evidence` for more than one.
   A rule from a document, as a whole: `record.py node --kb <dir> --json '{"id": "rule.<short-name>", "type": "policy_rule", "label": "<name>", "summary": "<the fact in one sentence>", "attrs_json": {"doc_id": "<document>"}, "origin": "agent", "confidence": "heuristic"}' --evidence '<source>:<document>:<heading>' --alone 'because <why it has no relation>' --say '<a word people use>; <another>' --ask '<a question it answers>'` (`--to` or `--from` in place of `--alone` when an item stands beside it). That is the pack `code-repo`. In another pack the type is `obligation` (`policy-docs`), `requirement` (`jira-tickets`) or `spec_rule` (`confluence-wiki`, `ui-design`, `marketing`), each with `"attrs_json": {}`. A row of another type has the same seven fields; `types.toml` of the pack says what `attrs_json` holds, and a refused type is answered with the types there are.
   A relation that tools draw (`calls`, `imports`, `requests`, `routes`) is refused unless `--gap '<gap id>'` names the open gap it fills: use the `map` skill for those.
   A document that you wrote for the wiki has to be committed, that one file alone, before `update.py` reads it: step 1 of `add-source` has the commands.
3. A decision is a node of type `decision` with a state in `attrs_json`. The packs `code-repo` and `jira-tickets` have that type; in another one record what holds now as a rule (step 2) and tell the user. Name the **role** that decides, never a person. When the user did not say one of the fields, ask; do not make it up.
   - Not decided yet: `{"state": "open", "question": "...", "owner": "<role that decides>", "default": "<what is used until then, or none>"}`.
   - Decided: `{"state": "valid", "decided_on": "YYYY-MM-DD", "decided_by": "<role>"}`, with `--evidence` of the passage that states it. From minutes or a note, give the place as `{"kind": "minutes", "source": "...", "locator_json": {"doc_id": "...", "section": "<heading> > <heading below it>", "paragraph": 1}}` (`minutes` or `note`): of two decisions that contradict each other, minutes are shown first and notes last. A proposal or an opinion in the text is not a decision.
   - It decides an older one anew: record the new one, then an `edge` with `"rel": "replaces"` from the new to the old one. Leave the old row as it is. Two that contradict each other and nobody has settled: an `edge` with `"rel": "same_subject"`, and tell the user.
   - It changes only a part of one: give the new one `"changed": "<the part, one sentence>"`, edge `"rel": "amends"`. Read each older one that `record.py` lists for it.
   Many facts at once (notes of a meeting): write one `{"table": ..., "row": {...}, "evidence": ["<place>"]}` per line, a node line also with `"say"`, `"ask"` and, when no line of table `edge` joins it, `"alone"`, into a file outside the KB and run `record.py many --file <file> --kb <dir>`. All are written or none; each refused line is named. Items come before their relations.
4. Rebuild with `uv run scripts/build.py --kb <dir>` if needed.
5. Verify with `uv run scripts/check.py --kb <dir>`. On a new KB `NOT YET` (C3, C6 to C10) and `not indexed` (C15) say what is still missing, not that this row is wrong.
   When the KB has a question file (`eval.json` or `eval.*.json` beside its folder), run `uv run scripts/eval.py --kb <dir>` after writing and tell the user which question lost its place.
6. A fact that is wrong and has no right one to replace it: the `delete` skill.
7. Hand the row to `review` before treating it as `confirmed`.

## Link to an item of another knowledge base

"Link this to that item in the team wiki": the link is a row of this knowledge base; the other one is read and never changed. Relations inside one knowledge base are step 2, and calls between screens and APIs the `map` skill.

1. The other one is on the user's list: `uv run scripts/peers.py list`. If not, ask where its folder is, then `uv run scripts/peers.py add <folder>`. Never add `--trust` yourself: it says that the user or their team writes it, so ask.
   No item named ("Link this to another wiki"): look for what could be linked, in place of 2 and 3. `uv run scripts/link.py scan '<name>' --kb <dir> --limit 5` for each other one on the list; it only shows. Say how many items would be linked and by which keys. After the yes the same command with `--apply`, then 4. No other one on the list: `uv run scripts/peers.py list --copies` shows those seen on this computer. None there either: give the user `uv run scripts/peers.py find <folder>` for their own terminal; they allow the folder, not you.
2. Find both items: this one with a normal question, that one with `uv run scripts/link.py find <name> <words>`. Several fit: show them and ask. None: say so and link nothing.
3. `uv run scripts/link.py add '<id here>' <name> '<id there>' --kb <dir>`, with `--rel same_as` only when both state the same thing; without it the link means "see also". Pass on every `note:` line: who will see the name of the item, and that teammates need an address (`--address`, from the user, never a guess).
   - Refused because this knowledge base is public or of unknown visibility: show the message and stop. Do not change the visibility.
   - Refused because the name is taken here: ask what to call the other one, then `--as <name>`.
4. `uv run scripts/build.py --kb <dir>`, then hand the link to `review` like any row.
5. Take one away: `uv run scripts/link.py remove '<id here>' <name> '<id there>' --reason '<why>' --kb <dir>`. The command it prints for taking the names out for good is the user's decision.

---
name: record
description: Save a fact with evidence. "이 사실 적어 둬", "위키에 남겨", "note this fact".
---

**First look whether the working folder has `scripts/answer.py`.** If not, do nothing else and ask nothing else. Tell the person in one sentence, in their language: the plugin does not work alone, it needs a clone of https://github.com/ko-itbuddy/anchorwiki, and the agent has to be started in that folder. Do not search other folders for the scripts and do not clone it yourself.

# record

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

1. Never edit `kb/**/dumps/*` or `kb.db*` directly.
2. Call `uv run scripts/record.py <table> --kb <dir> --json '{...}' --evidence '<place>'` with `confidence: "heuristic"` and `origin: "agent"`.
   A place is `<source>:<path>:<line>` or `<source>:<path>:<first>-<last>` in code, `<source>:<document>:<heading>` in a document. Repeat `--evidence` for more than one.
   A rule from a document, as a whole: `record.py node --kb <dir> --json '{"id": "rule.<short-name>", "type": "policy_rule", "label": "<name>", "summary": "<the fact in one sentence>", "attrs_json": {"doc_id": "<document>"}, "origin": "agent", "confidence": "heuristic"}' --evidence '<source>:<document>:<heading>'`. A row of another type has the same seven fields; the types and what `attrs_json` holds stand in `types.toml` of the pack.
   A relation that tools draw (`calls`, `imports`, `requests`, `routes`) is refused unless `--gap '<gap id>'` names the open gap it fills: use the `map` skill for those.
3. A decision is a node of type `decision` with a state in `attrs_json`. Name the **role** that decides, never a person. When the user did not say one of the fields, ask; do not make it up.
   - Not decided yet: `{"state": "open", "question": "...", "owner": "<role that decides>", "default": "<what is used until then, or none>"}`.
   - Decided: `{"state": "valid", "decided_on": "YYYY-MM-DD", "decided_by": "<role>"}`, with `--evidence` of the passage that states it. From minutes or a note, give the place as `{"kind": "minutes", "source": "...", "locator_json": {"doc_id": "...", "section": "<heading> > <heading below it>", "paragraph": 1}}` (`minutes` or `note`): of two decisions that contradict each other, minutes are shown first and notes last. A proposal or an opinion in the text is not a decision.
   - It decides an older one anew: record the new one, then an `edge` with `"rel": "replaces"` from the new to the old one. Leave the old row as it is. Two that contradict each other and nobody has settled: an `edge` with `"rel": "same_subject"`, and tell the user.
4. Rebuild with `uv run scripts/build.py --kb <dir>` if needed.
5. Verify with `uv run scripts/check.py --kb <dir>`. On a new KB `empty input` (C3, C7 to C10) and `not indexed` (C15) say what is still missing, not that this row is wrong.
6. A fact that is wrong and has no right one to replace it: the `delete` skill.
7. Hand the row to `review` before treating it as `confirmed`.

---
name: impact-report
description: Map code, data, and screen impacts with cited evidence. "impact report".
---

**`gye` below is short for `sh "<folder of this SKILL.md>/../../scripts/gye"`**, on Windows for `powershell -NoProfile -ExecutionPolicy Bypass -File "<folder of this SKILL.md>/../../scripts/gye.ps1"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`gye peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `gye` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `gye NAME` (for `scripts/gye.py VERB`, `gye VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of Gungye Wiki) by hand. What a message leaves to a person, above all `gye trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# Impact report

Use this skill when a change needs a compact impact map and screen-change report. Keep conclusions tied to evidence; label invented screenshots as fictional.

## Decide each item's kind

Every item has an explicit `kind`:

- `code`: source changes and deployment are needed.
- `hit`: source stays the same, but a visible value or result changes.
- `data`: add or change data rows only.
- `wait`: a person must answer a named question before impact can be decided.
- `none`: no impact. Use only when explicitly decided.

Never guess `kind`. A person decides it. If undecided, ask and leave the item unclassified in the working notes; the renderer must refuse it until a person chooses.

## Build the map

List every component and connection. For each item include its id, name, source, `kind`, what changes, and evidence as `file:line`. Include an evidence list when more than one location supports the claim. A `frontend` item must include `way_in`: the route from entry point through menu and control to the screen. Include each conditional route separately.

Render the diagram and the grouped lists together. Keep the kind name visible as well as its color; use a dashed outline for `hit`. Include files that do not appear in the screenshot and explain excluded files.

## Show a screen change

Use invented before and after screenshots. Never use customer data. Record screenshot dimensions and verify them against the PNG files. Put numbered marks on the relevant areas and pair each mark with what changes and the `file:line` evidence. A missing `way_in` or mismatched screenshot size is an error; do not silently continue.

## Final checklist

- Every component has an explicitly chosen kind; no missing id is hidden as `none`.
- Every frontend item has a complete `way_in`, including conditional routes.
- Claims have `file:line` evidence, or are clearly marked as unconfirmed.
- Before and after screenshots are fictional and their dimensions match.
- The HTML includes both the diagram and grouped lists, with keyboard-operable filters and readable kind names.
- Unseen files, exclusions, unanswered questions, and remaining gaps are stated.

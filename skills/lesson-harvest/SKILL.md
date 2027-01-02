---
name: lesson-harvest
description: Recurring lesson candidates. "harvest lessons".
---

**`gye` below is short for `sh "<folder of this SKILL.md>/../../scripts/gye"`**, on Windows for `powershell -NoProfile -ExecutionPolicy Bypass -File "<folder of this SKILL.md>/../../scripts/gye.ps1"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`gye peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `gye` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `gye NAME` (for `scripts/gye.py VERB`, `gye VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of Gungye Wiki) by hand. What a message leaves to a person, above all `gye trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# lesson-harvest

1. Export `gye log lessons --kb @work --project <repo> --audit-skills --json` from the intended repository. Keep the JSON in the scope of that log.
2. Summarize recurring candidates by count and skill, with lesson IDs. Inspect reported contradictions and redundancy before asking a human to approve one sentence and its destination.
3. Rerun the read-only report after an approved rewrite and record the context byte delta. Keep project-scoped lessons in their own project.

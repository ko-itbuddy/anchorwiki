---
name: grounded-pr-review
description: Evidence for PRs. "review with citations".
---

**`gye` below is short for `sh "<folder of this SKILL.md>/../../scripts/gye"`**, on Windows for `powershell -NoProfile -ExecutionPolicy Bypass -File "<folder of this SKILL.md>/../../scripts/gye.ps1"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`gye peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `gye` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `gye NAME` (for `scripts/gye.py VERB`, `gye VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of Gungye Wiki) by hand. What a message leaves to a person, above all `gye trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# grounded-pr-review

Put command arguments such as names and IDs in single quotes. An argument with a straight or curly single quote or a line break never goes into a command: show it to the user for review.

1. Pin the PR head and base. Compare the change with the acceptance criteria and preserve a citation for each finding.
2. Read `gye answer --kb <dir> --max-bytes 3800 '<question>'`. Save the same query with `--format json` in place of `--max-bytes 3800` to an AnswerPacket file.
3. Write the findings with file, line, commit and confidence. Validate the draft with `gye answer --validate-file <draft.md> --against <packet.json>`. Record the exit code and fix errors before posting.
4. Keep unsupported claims unconfirmed. State the exact tested head and the checks you ran.

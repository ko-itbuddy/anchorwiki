---
name: wiki-hygiene
description: Read-only KB checks. "check wiki hygiene".
---

**`anc` below is short for `sh "<folder of this SKILL.md>/../../scripts/anc"`**, on Windows for `& "<folder of this SKILL.md>\..\..\scripts\anc.cmd"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`anc peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `anc` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `anc NAME` (for `scripts/anc.py VERB`, `anc VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of AnchorWiki) by hand. What a message leaves to a person, above all `anc trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# wiki-hygiene

Run the checks against the named KB. Report each row with the exit code and counts. Leave changes to an approved follow-up.

| Check | Command |
| --- | --- |
| Health | `anc doctor --no-lsp --kb <dir>` |
| Data | `anc check --kb <dir>` |
| Push guard | `anc push_check --status --kb <dir>` |
| Changed evidence | `anc review changed --kb <dir>` |
| Unconfirmed rows | Read the unconfirmed total from the change review or the checked query output |

List stale originals and unreachable origins with the affected source. Keep unconfirmed rows out of confirmed totals.

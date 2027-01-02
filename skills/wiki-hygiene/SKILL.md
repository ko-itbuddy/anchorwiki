---
name: wiki-hygiene
description: Read-only KB checks. "check wiki hygiene".
---

**`gye` below is short for `sh "<folder of this SKILL.md>/../../scripts/gye"`**, on Windows for `powershell -NoProfile -ExecutionPolicy Bypass -File "<folder of this SKILL.md>/../../scripts/gye.ps1"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`gye peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `gye` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `gye NAME` (for `scripts/gye.py VERB`, `gye VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of Gungye Wiki) by hand. What a message leaves to a person, above all `gye trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# wiki-hygiene

Run the checks against the named KB. Report each row with the exit code and counts. Leave changes to an approved follow-up.

| Check | Command |
| --- | --- |
| Health | `gye doctor --no-lsp --kb <dir>` |
| Data | `gye check --kb <dir>` |
| Push guard | `gye push_check --status --kb <dir>` |
| Changed evidence | `gye review changed --kb <dir>` |
| Unconfirmed rows | Read the unconfirmed total from the change review or the checked query output |

List stale originals and unreachable origins with the affected source. Keep unconfirmed rows out of confirmed totals.

---
name: wiki-hygiene
description: Read-only KB checks. "check wiki hygiene".
---

# wiki-hygiene

Run the checks against the named KB. Report each row with the exit code and counts. Leave changes to an approved follow-up.

| Check | Command |
| --- | --- |
| Health | `uv run scripts/doctor.py --no-lsp --kb <dir>` |
| Data | `uv run scripts/check.py --kb <dir>` |
| Push guard | `uv run scripts/push_check.py --status --kb <dir>` |
| Changed evidence | `uv run scripts/review.py changed --kb <dir>` |
| Unconfirmed rows | Read the unconfirmed total from the change review or the checked query output |

List stale originals and unreachable origins with the affected source. Keep unconfirmed rows out of confirmed totals.

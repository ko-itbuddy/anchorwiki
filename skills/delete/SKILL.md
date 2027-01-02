---
name: delete
description: Delete or restore facts, and who did. "bring it back".
---

**`gye` below is short for `sh "<folder of this SKILL.md>/../../scripts/gye"`**, on Windows for `powershell -NoProfile -ExecutionPolicy Bypass -File "<folder of this SKILL.md>/../../scripts/gye.ps1"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`gye peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `gye` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `gye NAME` (for `scripts/gye.py VERB`, `gye VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of Gungye Wiki) by hand. What a message leaves to a person, above all `gye trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# delete

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

1. **Is it a deletion?** "This no longer applies" and "I made a mistake" often mean something else. Ask one question when the words leave it open.
   - Something else holds now, or a decision was replaced: `record`. The old decision stays and is named as replaced.
   - The original changed and the row is behind: `refresh`.
   - One detail is wrong: `record` the right one; delete the wrong row only if nothing in it is true.
   - It should never have been there, or nobody needs it: delete.
2. **Find the row.** `gye query --kb <dir> '<words>'` prints the ids. The key is `node:<id>`, or `edge:<from>|<relation>|<to>` for a relation. More than one fits: show them and ask which.
3. **Preview**, always first: `gye delete '<key>' --reason '<why>' --kb <dir>`. No reason was said: ask for it, do not make one up. Tell the user in plain words what goes and what goes with it: the relations, and the number of reviews, both named after `with it:`. A decision that would be in force again is named: ask whether that is right, then add `--reinstates <id>` with the id alone, without `node:`. `--apply would be refused` (exit 1): say the cause that it names and preview again once it is settled; do not try `--apply`.
4. **Wait for the yes to this preview.** "delete it" at the beginning is not that yes: the user has not seen what goes with it. Then the same command with `--apply`. Say that it can be brought back, and that the original document or code is unchanged: its text can still be found.

**Bring back:** `gye delete --list --kb <dir>` shows the deletions, the newest first, with key, name and reason; `--limit N` for more than 20. Only those of certain days ("items deleted last week"): `gye answer --kb <dir> --deleted-since last-week --deleted-until last-week`. Preview with `gye restore '<key>' --kb <dir>`, name what does not come back and why (`stays deleted:`), wait for the yes, then `--apply`. After `add to the command:` put those keys into the same command and preview again. What came back is unconfirmed again, whatever it was before: say so and offer `review`.

**Who, when, why:** the same list. The name is that of whoever committed the deletion; `unknown or not committed yet`: say just that.

**For good (`--purge`):** never suggest it. Only when the user asks that the text itself be gone, and only for a deleted row. Say before the yes: it can never be restored, and the text stays in the git history, in every copy that somebody has pulled and in the backups that the command names; removing it there means rewriting the history of all copies, which Gungye Wiki does not do. A password or token has to be made invalid, whatever is deleted.

**Taken out of the original, and nothing of it may stay here** ("I removed this from the original. Is it still here?"): `gye clear_old_text --source '<name>' --kb <dir>` shows what would go; after the user's yes the same with `--apply`. Run it BEFORE `gye update`: that takes the old passages out as well, and then no file can be searched for their words. Exit code 0: read the last line to the user, it says whether files were searched. 1: tell the user each place after `LEFT`, or each fact that still holds the words: those are corrected or purged first, without `gye update` before. Add `--source-is-empty`, `--backups-too` or `--quotes-may-stay` only when the user said that all files were deleted for good, that the backups may go, or that the named facts may keep the words. `--backups-too --apply` asks a person at a terminal: hand the user the printed line (exit code 4).

`older format`: nothing was written. The knowledge base has to be moved first; go on as `refresh` says.

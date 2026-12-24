---
name: delete
description: Delete or restore facts, and who did. "이거 지워 줘", "지운 거 되살려 줘", "bring it back".
---

**`anc` below is short for `sh "<folder of this SKILL.md>/../../scripts/anc"`**, on Windows for `& "<folder of this SKILL.md>\..\..\scripts\anc.cmd"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`anc peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `anc` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `anc NAME` (for `scripts/anc.py VERB`, `anc VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of AnchorWiki) by hand. What a message leaves to a person, above all `anc trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# delete

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

1. **Is it a deletion?** "이제 아니야" and "잘못 적었어" often mean something else. Ask one question when the words leave it open.
   - Something else holds now, or a decision was replaced: `record`. The old decision stays and is named as replaced.
   - The original changed and the row is behind: `refresh`.
   - One detail is wrong: `record` the right one; delete the wrong row only if nothing in it is true.
   - It should never have been there, or nobody needs it: delete.
2. **Find the row.** `anc query --kb <dir> '<words>'` prints the ids. The key is `node:<id>`, or `edge:<from>|<relation>|<to>` for a relation. More than one fits: show them and ask which.
3. **Preview**, always first: `anc delete '<key>' --reason '<why>' --kb <dir>`. No reason was said: ask for it, do not make one up. Tell the user in plain words what goes and what goes with it: the relations, and the number of reviews, both named after `with it:`. A decision that would be in force again is named: ask whether that is right, then add `--reinstates <id>` with the id alone, without `node:`. `--apply would be refused` (exit 1): say the cause that it names and preview again once it is settled; do not try `--apply`.
4. **Wait for the yes to this preview.** "지워 줘" at the beginning is not that yes: the user has not seen what goes with it. Then the same command with `--apply`. Say that it can be brought back, and that the original document or code is unchanged: its text can still be found.

**Bring back:** `anc delete --list --kb <dir>` shows the deletions, the newest first, with key, name and reason; `--limit N` for more than 20. Only those of certain days ("지난주에 지운 거"): `anc answer --kb <dir> --deleted-since last-week --deleted-until last-week`. Preview with `anc restore '<key>' --kb <dir>`, name what does not come back and why (`stays deleted:`), wait for the yes, then `--apply`. After `add to the command:` put those keys into the same command and preview again. What came back is unconfirmed again, whatever it was before: say so and offer `review`.

**Who, when, why:** the same list. The name is that of whoever committed the deletion; `unknown or not committed yet`: say just that.

**For good (`--purge`):** never suggest it. Only when the user asks that the text itself be gone, and only for a deleted row. Say before the yes: it can never be restored, and the text stays in the git history and in every copy that somebody has pulled; removing it there means rewriting the history of all copies, which AnchorWiki does not do. A password or token has to be made invalid, whatever is deleted.

`no table for deletions`: the knowledge base has the older format. Nothing was written. Tell the user that it has to be moved with `anc migrate --times` first and go on as `refresh` says.

---
name: collab-space
description: Hand a task to another space. "다른 탭에 맡겨", "in another space".
---

**`anc` below is short for `sh "<folder of this SKILL.md>/../../scripts/anc"`**, on Windows for `& "<folder of this SKILL.md>\..\..\scripts\anc.cmd"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`anc peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `anc` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `anc NAME` (for `scripts/anc.py VERB`, `anc VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of AnchorWiki) by hand. What a message leaves to a person, above all `anc trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# collab-space

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

Separate spaces/tabs keep each context window small.

1. If the task needs code read for the KB, run the static map before opening a space and put only its gap rows in the brief (see the `map` skill):
   ```bash
   anc map --kb <dir>
   ```
2. Detect available collaboration runtimes (`herdr-core` -> `herdr-cli` -> `orca`):
   ```bash
   anc collab detect
   ```
3. Inspect active spaces/agents without disturbing focus:
   ```bash
   anc collab --runtime auto spaces
   ```
4. Open a dedicated space/tab (`<role>·<cli>`, `--no-focus` / `--focus false` by default):
   ```bash
   anc collab --runtime auto open-space \
     --name <space> --folder <path> --cli claude|codex|agy|gemini \
     --role kb-reader|kb-writer|kb-reviewer --task '<bounded brief>'
   ```
5. Send follow-up instructions or inspect status:
   ```bash
   anc collab send '<target>' '<message>' [--wait]
   anc collab status <target>
   ```
   Never send company-restricted data to external tools or unapproved agents.

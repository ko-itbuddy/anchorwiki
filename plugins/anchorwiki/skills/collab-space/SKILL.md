---
name: collab-space
description: Hand a task to another space. "다른 탭에 맡겨", "in another space".
---

**First look whether the working folder has `scripts/answer.py`.** If not, do nothing else and ask nothing else. Tell the person in one sentence, in their language: the plugin does not work alone, it needs a clone of https://github.com/ko-itbuddy/anchorwiki, and the agent has to be started in that folder. Do not search other folders for the scripts and do not clone it yourself.

# collab-space

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

Separate spaces/tabs keep each context window small.

1. If the task needs code read for the KB, run the static map before opening a space and put only its gap rows in the brief (see the `map` skill):
   ```bash
   uv run --extra map scripts/map.py --kb <dir>
   ```
2. Detect available collaboration runtimes (`herdr-core` -> `herdr-cli` -> `orca`):
   ```bash
   uv run scripts/collab.py detect
   ```
3. Inspect active spaces/agents without disturbing focus:
   ```bash
   uv run scripts/collab.py --runtime auto spaces
   ```
4. Open a dedicated space/tab (`<role>·<cli>`, `--no-focus` / `--focus false` by default):
   ```bash
   uv run scripts/collab.py --runtime auto open-space \
     --name <space> --folder <path> --cli claude|codex|agy \
     --role kb-reader|kb-writer|kb-reviewer --task '<bounded brief>'
   ```
5. Send follow-up instructions or inspect status:
   ```bash
   uv run scripts/collab.py send '<target>' '<message>' [--wait]
   uv run scripts/collab.py status <target>
   ```
   Never send company-restricted data to external tools or unapproved agents.

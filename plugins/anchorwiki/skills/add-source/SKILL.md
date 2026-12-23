---
name: add-source
description: Add a repo, folder, document or page. "이 저장소도 넣어줘", "이 문서도 추가", "add this repo".
---

**First look whether the working folder has `scripts/answer.py`.** If not, do nothing else and ask nothing else. Tell the person in one sentence, in their language: the plugin does not work alone, it needs a clone of https://github.com/ko-itbuddy/anchorwiki, and the agent has to be started in that folder. Do not search other folders for the scripts and do not clone it yourself.

# add-source

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

1. Register the source: `uv run scripts/add_source.py '<name>' '<location>' --kind <kind> [--branch main] --kb <dir>`.
2. Read it: `uv run scripts/update.py --kb <dir>`. Code that a web, Java or PHP project holds gets a map, which needs its language servers; `uv run scripts/anc.py install <name>` shows source and size, and `--yes` needs the user's word. `--no-map` leaves the map out. A document source has no nodes yet: use `record.py` to record them with evidence.

   A `refused <source>:<file>:<line>` line on stdout means that content was left out of the KB: tell the user each such line, whatever the exit code, and do not edit the source to get it through. The rest is stored. Pass on every other line under `NOT UP TO DATE` too.

3. For a code repository that calls or serves HTTP APIs, continue with the `map` skill to see what it connects to.
4. On a brand-new KB, `update.py` prints `NOT YET` for each check that has nothing to look at so far, with the next step, and ends with 0: nothing was checked there, so do not call it passed. `check.py` prints the same checks as `FAIL ... empty input` and ends with 1 until something was recorded, reviewed and promoted; that is normal on a new KB. `FAIL C3_inputs_present` with `chunks=0 from <source>` or `nodes=0 from <source>` in `update.py` is not: nothing in that source could be read. Look at its folder and its `--kind`, and tell the user.

---
name: add-source
description: Add a repo, folder, document or page. "이 저장소도 넣어줘", "이 문서도 추가", "add this repo".
---

**`anc` below is short for `sh "<folder of this SKILL.md>/../../scripts/anc"`**, on Windows for `& "<folder of this SKILL.md>\..\..\scripts\anc.cmd"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`anc peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `anc` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `anc NAME` (for `scripts/anc.py VERB`, `anc VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of AnchorWiki) by hand. What a message leaves to a person, above all `anc trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# add-source

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

1. Register the source: `anc add_source '<name>' '<location>' --kind <kind> [--branch main] --kb <dir>`.
2. Read it: `anc update --kb <dir>`. Code that a web, Java or PHP project holds gets a map, which needs its language servers; `anc install <name>` shows source and size, and `--yes` needs the user's word. `--no-map` leaves the map out. A document source has no nodes yet: use `anc record` to record them with evidence.

   A `refused <source>:<file>:<line>` line on stdout means that content was left out of the KB: tell the user each such line, whatever the exit code, and do not edit the source to get it through. The rest is stored. Pass on every other line under `NOT UP TO DATE` too.

3. For a code repository that calls or serves HTTP APIs, continue with the `map` skill to see what it connects to.
4. On a brand-new KB, `anc update` prints `NOT YET` for each check that has nothing to look at so far, with the next step, and ends with 0: nothing was checked there, so do not call it passed. `anc check` prints the same checks as `FAIL ... empty input` and ends with 1 until something was recorded, reviewed and promoted; that is normal on a new KB. `FAIL C3_inputs_present` with `chunks=0 from <source>` or `nodes=0 from <source>` in `anc update` is not: nothing in that source could be read. Look at its folder and its `--kind`, and tell the user.

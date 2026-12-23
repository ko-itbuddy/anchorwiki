---
name: add-source
description: Add a repo, folder, document or page. "이 저장소도 넣어줘", "이 문서도 추가", "add this repo".
---

**First look whether the working folder has `scripts/answer.py`.** If not, do nothing else and ask nothing else. Tell the person in one sentence, in their language: the plugin does not work alone, it needs a clone of https://github.com/ko-itbuddy/anchorwiki, and the agent has to be started in that folder. Do not search other folders for the scripts and do not clone it yourself.

# add-source

1. Register the source: `uv run scripts/add_source.py <name> <location> --kind <kind> [--branch main] --kb <dir>`.
2. Read it: `uv run scripts/update.py --kb <dir>`. Code that a web, Java or PHP project holds gets a map, which needs its language servers; `uv run scripts/anc.py install <name>` shows source and size, and `--yes` needs the user's word. `--no-map` leaves the map out. A document source has no nodes yet: use `record.py` to record them with evidence.

   A `refused <source>:<file>:<line>` line on stdout means that content was left out of the KB: tell the user each such line, whatever the exit code, and do not edit the source to get it through. The rest is stored. Pass on every other line under `NOT UP TO DATE` too.

3. For a code repository that calls or serves HTTP APIs, continue with the `map` skill to see what it connects to.
4. On a brand-new KB, `update.py` prints `NOT YET` for `C9` and `C10` and ends with 0: nothing was checked there, so do not call it passed. That takes documents and code. With documents only, or code only, it still ends with 1 and `empty input` on `C3` and others, and so does `check.py`, until a document was read and at least one node with evidence, one `isA` `concept_rel`, and one reviewed+promoted row (`review.py add` + `promote.py`) exist.

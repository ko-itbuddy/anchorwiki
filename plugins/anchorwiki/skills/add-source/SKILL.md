---
name: add-source
description: Add a repo, folder, document or web page. "이 저장소도 넣어줘", "이 문서도 추가", "add this repo".
---

# add-source

1. Register the source: `uv run scripts/add_source.py <name> <location> --kind <kind> [--branch main] --kb <dir>`.
2. Read it: `uv run scripts/update.py --kb <dir>`. Code that a web, Java or PHP project holds gets a map, which needs its language servers; `uv run scripts/anc.py install <name>` shows source and size, and `--yes` needs the user's word. `--no-map` leaves the map out. A document source has no nodes yet: use `record.py` to record them with evidence.

   A `refused <source>:<file>:<line>` line on stdout means that content was left out of the KB: tell the user each such line, whatever the exit code, and do not edit the source to get it through. The rest is stored. Pass on every other line under `NOT UP TO DATE` too.

3. For a code repository that calls or serves HTTP APIs, continue with the `map` skill to see what it connects to.
4. On a brand-new KB, the check at the end is expected to report `empty input` on `C3` and `C7-C10` until at least one node with evidence, one `isA` `concept_rel`, and one reviewed+promoted row (`review.py add` + `promote.py`) exist.

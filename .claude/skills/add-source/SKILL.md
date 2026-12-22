---
name: add-source
description: Add a repo, folder, document or web page. "이 저장소도 넣어줘", "이 문서도 추가", "add this repo".
---

# add-source

1. Register the source: `uv run scripts/add_source.py <name> <location> --kind <kind> [--branch main] --kb <dir>`.
2. Fetch and stamp: `uv run scripts/fetch.py --kb <dir>`.
3. Ingest chunks: `uv run scripts/ingest.py --source <name> --kb <dir>`.
4. Extract nodes/edges if applicable: `uv run scripts/extract.py --source <name> --kb <dir>`. Note: `extract.py` handles deterministic extractors (`code`, `law`) and exits `1` on docs-only sources with `empty input` — only that case is expected; use `ingest.py` for chunks and `record.py` to record nodes with evidence.

   A `refused <source>:<file>:<line>` line on stdout means that content was left out of the KB: tell the user each such line, whatever the exit code, and do not edit the source to get it through.

5. For a code repository that calls or serves HTTP APIs, continue with the `map` skill to see what it connects to.
6. Rebuild and verify: `uv run scripts/build.py --kb <dir>` and `uv run scripts/check.py --kb <dir>`. On a brand-new KB, `check.py` is expected to report `empty input` on `C3` and `C7-C10` until at least one node with evidence, one `isA` `concept_rel`, and one reviewed+promoted row (`review.py add` + `promote.py`) exist.

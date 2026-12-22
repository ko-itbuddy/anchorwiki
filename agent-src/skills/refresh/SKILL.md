---
name: refresh
description: Re-check sources and stale evidence. "낡은 것 같아", "최신으로 맞춰", "looks outdated".
---

# refresh

1. Run `uv run scripts/fetch.py --kb <dir>`.
2. Run `uv run scripts/refresh.py --kb <dir>` (checks `current_revision` once per revisioned doc before re-fetching).
3. Re-run `uv run scripts/ingest.py --kb <dir>` and `uv run scripts/extract.py --kb <dir>` when sources changed.

   A `refused <source>:<file>:<line>` line on stdout means that content was left out of the KB: tell the user each such line, whatever the exit code, and do not edit the source to get it through. This applies to steps 2 and 3.

   `extract.py` reports `stranded=N` when a file moved (ids follow the path): rerun `uv run scripts/migrate.py --ids --kb <dir> --resolve-path <source>:<old>=<new>`, then with `--apply`. If it stops because of old-form ids (a KB from 0.1.0), run `uv run scripts/migrate.py --ids --kb <dir>`, show the user the `held`, `lowered` and `deleted` lines, then add `--apply`. Never pick a `--resolve` target without evidence.

   If the KB holds a map of API calls, redraw it: `uv run --extra map scripts/map.py --kb <dir>`.

4. Run `uv run scripts/build.py --kb <dir>` and `uv run scripts/check.py --kb <dir>`.
5. Send any `review_needed` rows to `review`, then run `uv run scripts/cache.py prune --kb <dir>`.

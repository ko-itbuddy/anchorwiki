---
name: refresh
description: Refresh sources, mechanically re-anchor moved/unchanged-revision evidence, downgrade changed rows, and prune cache.
---

# refresh

1. Run `uv run scripts/fetch.py --kb <dir>`.
2. Run `uv run scripts/refresh.py --kb <dir>` (checks `current_revision` once per revisioned doc before re-fetching).
3. Re-run `uv run scripts/ingest.py --kb <dir>` and `uv run scripts/extract.py --kb <dir>` when sources changed.
4. Run `uv run scripts/build.py --kb <dir>` and `uv run scripts/check.py --kb <dir>`.
5. Send any `review_needed` rows to `review`, then run `uv run scripts/cache.py prune --kb <dir>`.

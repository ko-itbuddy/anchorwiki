---
name: record
description: Record a newly learned fact into the KB as heuristic with evidence via the gateway.
---

# record

1. Never edit `kb/**/dumps/*` or `kb.db*` directly.
2. Call `uv run scripts/record.py <table> --kb <dir> --json '{...}' --evidence '{...}'` with `confidence: "heuristic"`.
3. Rebuild with `uv run scripts/build.py --kb <dir>` if needed.
4. Verify with `uv run scripts/check.py --kb <dir>`.
5. Hand the row to `review` before treating it as `confirmed`.

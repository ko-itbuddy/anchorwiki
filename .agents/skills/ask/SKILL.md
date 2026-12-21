---
name: ask
description: Answer any question about the KB sources with real evidence citations (max 3 reflection rounds).
---

# ask

1. If the fetch stamp is older than 30 minutes (or a command exits `4`), run `uv run scripts/fetch.py --kb <dir>`.
2. If dumps changed, run `uv run scripts/build.py --kb <dir>`.
3. Run `uv run scripts/query.py --kb <dir> "<question>"` (default plan).
4. If evidence is incomplete, write a logical-form JSON plan and run `uv run scripts/query.py --kb <dir> --plan <plan.json>` (at most 3 total rounds).
5. Answer the user in plain Korean, citing every formatted evidence locator (`path:line@sha`, `effective_from`, etc.). Mark unsupported parts as `미확인`.

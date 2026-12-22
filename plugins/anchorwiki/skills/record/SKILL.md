---
name: record
description: Save a fact with evidence. "이 사실 적어 둬", "위키에 남겨", "note this fact".
---

# record

1. Never edit `kb/**/dumps/*` or `kb.db*` directly.
2. Call `uv run scripts/record.py <table> --kb <dir> --json '{...}' --evidence '<place>'` with `confidence: "heuristic"` and `origin: "agent"`.
   A place is `<source>:<path>:<line>` or `<source>:<path>:<first>-<last>` in code, `<source>:<document>:<heading>` in a document. Repeat `--evidence` for more than one.
   A relation that tools draw (`calls`, `imports`, `requests`, `routes`) is refused unless `--gap "<gap id>"` names the open gap it fills: use the `map` skill for those.
3. Rebuild with `uv run scripts/build.py --kb <dir>` if needed.
4. Verify with `uv run scripts/check.py --kb <dir>`.
5. Hand the row to `review` before treating it as `confirmed`.

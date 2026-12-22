---
name: build-terms
description: Add everyday words and concept links. "검색에 안 나와", "같은 말로 묶어", "search misses this".
---

# build-terms

1. List chunks and node labels with `uv run scripts/query.py --kb <dir> "<word the user used>"`.
2. Propose `concept`, `term`, `concept_rel`, and `node_concept` rows via `uv run scripts/record.py` as `heuristic`.
3. Rebuild with `uv run scripts/build.py --kb <dir>`.
4. Measure impact with `uv run scripts/eval.py --kb <dir>`.
5. Hand proposed rows to `review` before promoting to `confirmed`.

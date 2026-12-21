---
name: build-terms
description: Propose everyday Korean/English terms and concept relations (synonym/isA/partOf/causes) for better recall.
---

# build-terms

1. Read chunks and node labels via `uv run scripts/query.py` or inspecting ingested sources.
2. Propose `concept`, `term`, `concept_rel`, and `node_concept` rows via `uv run scripts/record.py` as `heuristic`.
3. Rebuild with `uv run scripts/build.py --kb <dir>`.
4. Measure impact with `uv run scripts/eval.py --kb <dir>`.
5. Hand proposed rows to `review` before promoting to `confirmed`.

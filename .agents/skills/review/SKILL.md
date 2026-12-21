---
name: review
description: Run independent adversarial review on heuristic rows using the pack checklist and promote passing rows.
---

# review

1. Fetch the next unreviewed row: `uv run scripts/review.py next --kb <dir>`.
2. Invoke `kb-reviewer` with ONLY the returned JSON and the pack's `reviewer.md` (no writer notes).
3. Record the verdict: `uv run scripts/review.py add --kb <dir> --row-key "<key>" --verdict <pass|refuted|unresolved> --reason "<reason>"`.
4. If the verdict is `pass`, promote: `uv run scripts/promote.py "<key>" --kb <dir>`.
5. Verify with `uv run scripts/build.py --kb <dir>` and `uv run scripts/check.py --kb <dir>`.

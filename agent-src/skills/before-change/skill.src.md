---
name: before-change
description: Local change evidence. "scope this change".
---

# before-change

Put command arguments such as names and IDs in single quotes. An argument with a straight or curly single quote or a line break never goes into a command: show it to the user for review.

1. Identify the current repository, files and exact identifiers affected. Ask its KB with `uv run scripts/answer.py --kb <dir> --max-bytes 3800 '<question>'`.
2. Read applicable work-log lessons with `anc log lessons --kb @work --project <repo> --files <path[,path]>`. Use the current repository's KB and its work-log scope. Avoid a broad `--every-kb` search.
3. Cite the existing behavior, callers, tests and gaps. Treat changed original excerpts and heuristic rows as unconfirmed. Give the smallest supported scope for the change.

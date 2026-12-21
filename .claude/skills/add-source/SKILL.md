---
name: add-source
description: Register a new code repo, doc folder, regulation, paper, or web snapshot source into the KB.
---

# add-source

1. Register the source: `uv run scripts/add_source.py <name> <location> --kind <kind> [--branch main] --kb <dir>`.
2. Fetch and stamp: `uv run scripts/fetch.py --kb <dir>`.
3. Ingest chunks: `uv run scripts/ingest.py --source <name> --kb <dir>`.
4. Extract nodes/edges if applicable: `uv run scripts/extract.py --source <name> --kb <dir>`.
5. Rebuild and verify: `uv run scripts/build.py --kb <dir>` and `uv run scripts/check.py --kb <dir>`.

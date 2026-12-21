---
name: confluence-read
description: Sync Confluence pages, labels, and images into `.unit.md` bundles.
---

# confluence-read

1. Parse page or space target:
   ```bash
   uv run scripts/connect.py confluence parse-url "<confluence-url-or-id>"
   ```
2. Check remote revision cheaply before downloading full content:
   ```bash
   uv run scripts/connect.py confluence status "<url-or-id>" --kb <dir> --source <src> --unit-id <id>
   ```
   Skip syncing when `status` is `"unchanged"`.
3. Sync page HTML -> Markdown, labels -> `keywords`, and attached images -> external cache (`<= 4096px`):
   ```bash
   uv run scripts/connect.py confluence sync "<url-or-id>" --kb <dir> --source <src>
   ```
   Requires `CONFLUENCE_BASE_URL` and `CONFLUENCE_TOKEN` (+ `CONFLUENCE_EMAIL` for Cloud Basic auth) in shell env only.
4. Optional lightweight summary via Haiku or local Ollama:
   ```bash
   uv run scripts/reader.py summarize --file <source_dir>/<unit_id>.unit.md [--backend ollama]
   ```
5. Index and verify: `fetch.py -> ingest.py -> extract.py -> build.py -> check.py`. Cite `confluence:<page_id>`.

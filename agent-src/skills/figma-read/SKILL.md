---
name: figma-read
description: Capture Figma frames/components or local exports as unit bundles.
---

# figma-read

## Rule 0: Never Dump Full Canvases
- Never capture a full Figma page/canvas screenshot or dump a deep recursive node tree into context.
- Always list shallow hierarchy first (`Page -> Section -> top-level Frame / Component` names, `node-id`s, and `width x height` bounds) and fetch only individual target units (`<= 4096px`).
- Never commit binary images inside the repository or KB `dumps/`. `scripts/design_unit.py` stores images only in the external cache (`$KAG_CACHE_DIR/design-units/` or `~/.cache/kag-harness/design-units/`, `0700`/`0600`) and writes lightweight `.unit.md` specs with relative cache paths and SHA-256 hashes.

## Step 1: Parse URL and Check Cache Status
1. If given a Figma URL, extract canonical `file_key` and `node_id`:
   ```bash
   uv run scripts/design_unit.py parse-url "<figma-url>"
   ```
   If `has_node_id` is `false`, list top-level Frames/Components first via shallow metadata and pick target `node-id`s before fetching screenshots or design context.
2. Check whether the unit is already cached and unchanged:
   ```bash
   uv run scripts/design_unit.py status --kb <dir> --source <src> --unit-id <id> --version <ver>
   ```
   If `status` is `"unchanged"`, skip re-fetching that unit from Figma MCP.

## Step 2A: Figma MCP Per-Unit Capture
For each missing or `"stale"` Frame/Component `node-id`:
1. Request only that single `node-id`'s design context/metadata and unit screenshot (save the image temporarily outside the repo).
2. Summarize the key UI specification facts concisely: title, visible copy/labels, interactive states, layout/token constraints, and navigation targets.
3. Validate, externally cache the image (`<= 4096px`, `<= 10 MiB`), and write `<unit_id>.unit.md`:
   ```bash
   uv run scripts/design_unit.py save \
     --kb <dir> --source <src> \
     --unit-id <id> --title "<title>" \
     --unit-kind screen|component|section \
     --url "<figma-url-with-node-id>" \
     --version <ver> \
     [--parent-unit-id <screen-id>] \
     --image <tmp-unit.png> \
     --text "<spec summary>"
   ```
   Always pass `--url` (or `--origin-url`) containing `node-id=`. Plain text is auto-wrapped into `## 요약` / `## 구성 및 문구` / `## 상태 및 동작` with the origin link. Delete the temporary image file after saving if no longer needed.

## Step 2B: Local Exported Unit Image Folder
When per-unit images are already exported locally (`.png`, `.jpg`, `.jpeg`, `.webp`, `.svg` with optional `<stem>.md` / `<stem>.txt` sidecar notes or `manifest.json` `{"units": {"<stem>": {...}}}`):
```bash
uv run scripts/design_unit.py import-dir <export_dir> --kb <dir> --source <src> [--unit-kind screen] [--version v1]
```

## Step 3: Index into KB and Cite Evidence
```bash
uv run scripts/fetch.py --kb <dir>
uv run scripts/ingest.py --source <src> --kb <dir>
uv run scripts/extract.py --source <src> --kb <dir>
uv run scripts/build.py --kb <dir>
uv run scripts/check.py --kb <dir>
```
When answering questions, cite the unit evidence returned by `uv run scripts/query.py` (`figma:<file_key>/<node_id>` or `design:<unit_id>@<version>`).

---
name: collab-space
description: Delegate tasks to separate spaces via herdr-core, herdr CLI, or orca.
---

# collab-space

Use separate spaces/tabs so each agent keeps a minimal context window.

1. Detect available collaboration runtimes (`herdr-core` -> `herdr-cli` -> `orca`):
   ```bash
   uv run scripts/collab.py detect
   ```
2. Inspect active spaces/agents without disturbing focus:
   ```bash
   uv run scripts/collab.py --runtime auto spaces
   ```
3. Open a dedicated space/tab (`<role>·<cli>`, `--no-focus` / `--focus false` by default):
   ```bash
   uv run scripts/collab.py --runtime auto open-space \
     --name <space> --folder <path> --cli claude|codex|agy \
     --role kb-reader|kb-writer|kb-reviewer --task "<bounded brief>"
   ```
4. Send follow-up instructions or inspect status:
   ```bash
   uv run scripts/collab.py send <target> "<message>" [--wait]
   uv run scripts/collab.py status <target>
   ```
   Never send company-restricted data to external tools or unapproved agents.

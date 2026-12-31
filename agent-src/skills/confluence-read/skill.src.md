---
name: confluence-read
description: Sync Confluence pages. "confluence page".
---

# confluence-read

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

Never call Rovo, Atlassian Intelligence or the search tools of an Atlassian MCP server, even when one is connected: they can cost extra. To find pages, run `connect.py confluence list` on the space address, which also gives every version, or ask the user for the page address.

For Atlassian Cloud, run `uv run scripts/connect.py login atlassian` and let the user approve read access in the browser. With no `CONFLUENCE_TOKEN`, `list`, `check`, `status` and `sync` use this sign-in. Use the full page or space URL. If the administrator blocks browser access, the user can set `CONFLUENCE_TOKEN` and the other REST variables in their own terminal. Keep tokens out of chat and agent commands.

For an existing tool response, use the tool client's raw export or save feature. Import the complete file directly. Never copy, summarize or retype the response.

```bash
uv run scripts/connect.py confluence import-tool '<raw-file>' --url '<page-url>' --source '<src>' --kb '<dir>'
```

A `WARN connect ... not taken` line names what was not read: tell the user.

1. Parse page or space target:
   ```bash
   uv run scripts/connect.py confluence parse-url '<confluence-url-or-id>'
   ```
2. Check remote revision cheaply before downloading full content:
   ```bash
   uv run scripts/connect.py confluence status '<url-or-id>' --kb <dir> --source '<src>' --unit-id '<id>'
   ```
   Skip syncing when `status` is `"unchanged"`.
3. Sync page HTML -> standard template (`Overview` / `Decisions & Rules` / `Related code and screens`), mandatory `origin_url`, labels -> `keywords`, and attached images -> external cache (`<= 4096px`):
   ```bash
   uv run scripts/connect.py confluence sync '<url-or-id>' --kb <dir> --source '<src>'
   ```
   Requires `CONFLUENCE_BASE_URL` and `CONFLUENCE_TOKEN` (+ `CONFLUENCE_EMAIL` for Cloud Basic auth) in shell env only.
4. Optional lightweight summary via Haiku or local Ollama:
   ```bash
   uv run scripts/reader.py summarize --file <source_dir>/<unit_id>.unit.md [--backend ollama]
   ```
5. Index and verify: `uv run scripts/update.py --kb <dir>`. Always cite `confluence:<page_id>` with its `origin_url`.

A `refused <source>:<file>:<line>` line on stdout means that content was left out of the KB: tell the user each such line, whatever the exit code, and do not edit the source to get it through. This applies to `connect.py sync`, `design_unit.py save` and every step above.

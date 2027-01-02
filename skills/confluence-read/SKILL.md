---
name: confluence-read
description: Sync Confluence pages. "confluence page".
---

**`gye` below is short for `sh "<folder of this SKILL.md>/../../scripts/gye"`**, on Windows for `powershell -NoProfile -ExecutionPolicy Bypass -File "<folder of this SKILL.md>/../../scripts/gye.ps1"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`gye peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `gye` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `gye NAME` (for `scripts/gye.py VERB`, `gye VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of Gungye Wiki) by hand. What a message leaves to a person, above all `gye trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# confluence-read

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

Never call Rovo, Atlassian Intelligence or the search tools of an Atlassian MCP server, even when one is connected: they can cost extra. To find pages, run `gye connect confluence list` on the space address, which also gives every version, or ask the user for the page address.

For Atlassian Cloud, run `gye connect login atlassian` and let the user approve read access in the browser. With no `CONFLUENCE_TOKEN`, `list`, `check`, `status` and `sync` use this sign-in. Use the full page or space URL. If the administrator blocks browser access, the user can set `CONFLUENCE_TOKEN` and the other REST variables in their own terminal. Keep tokens out of chat and agent commands.

For an existing tool response, use the tool client's raw export or save feature. Import the complete file directly. Never copy, summarize or retype the response.

```bash
gye connect confluence import-tool '<raw-file>' --url '<page-url>' --source '<src>' --kb '<dir>'
```

A `WARN connect ... not taken` line names what was not read: tell the user.

1. Parse page or space target:
   ```bash
   gye connect confluence parse-url '<confluence-url-or-id>'
   ```
2. Check remote revision cheaply before downloading full content:
   ```bash
   gye connect confluence status '<url-or-id>' --kb <dir> --source '<src>' --unit-id '<id>'
   ```
   Skip syncing when `status` is `"unchanged"`.
3. Sync page HTML -> standard template (`Overview` / `Decisions & Rules` / `Related code and screens`), mandatory `origin_url`, labels -> `keywords`, and attached images -> external cache (`<= 4096px`):
   ```bash
   gye connect confluence sync '<url-or-id>' --kb <dir> --source '<src>'
   ```
   Requires `CONFLUENCE_BASE_URL` and `CONFLUENCE_TOKEN` (+ `CONFLUENCE_EMAIL` for Cloud Basic auth) in shell env only.
4. Optional lightweight summary via Haiku or local Ollama:
   ```bash
   gye reader summarize --file <source_dir>/<unit_id>.unit.md [--backend ollama]
   ```
5. Index and verify: `gye update --kb <dir>`. Always cite `confluence:<page_id>` with its `origin_url`.

A `refused <source>:<file>:<line>` line on stdout means that content was left out of the KB: tell the user each such line, whatever the exit code, and do not edit the source to get it through. This applies to `gye connect sync`, `gye design_unit save` and every step above.

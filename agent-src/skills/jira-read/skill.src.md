---
name: jira-read
description: Sync Jira tickets. "jira ticket".
---

# jira-read

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

Never call Rovo, Atlassian Intelligence or the search tools of an Atlassian MCP server, even when one is connected: they can cost extra. Ask the user for the ticket address.

For Atlassian Cloud, run `uv run scripts/connect.py login atlassian` and let the user approve read access in the browser. With no `JIRA_TOKEN`, `list`, `check`, `status` and `sync` use this sign-in. Use the full ticket URL. If the administrator blocks browser access, the user can set `JIRA_TOKEN` and the other REST variables in their own terminal. Keep tokens out of chat and agent commands.

For an existing tool response, use the tool client's raw export or save feature. Import the complete file directly. Never copy, summarize or retype the response.

```bash
uv run scripts/connect.py jira import-tool '<raw-file>' --url '<ticket-url>' --source '<src>' --kb '<dir>'
```

A `WARN connect ... not taken` line names what was not read: tell the user.

1. Parse Jira browse URL (or key with `JIRA_BASE_URL`):
   ```bash
   uv run scripts/connect.py jira parse-url 'https://<host>/browse/<KEY>'
   ```
2. Check remote `updated` timestamp before downloading full issue:
   ```bash
   uv run scripts/connect.py jira status 'https://<host>/browse/<KEY>' --kb <dir> --source '<src>' --unit-id 'jira-<key>'
   ```
3. Sync ADF description -> standard template (`Background and purpose` / `Requirements and acceptance criteria` / `Related code, documents and screens`), mandatory `origin_url`, labels/components/status -> `keywords`, and image attachments -> external cache:
   ```bash
   uv run scripts/connect.py jira sync 'https://<host>/browse/<KEY>' --kb <dir> --source '<src>'
   ```
4. Manual entry (no API token needed): pass `--connector jira --origin-url 'https://<host>/browse/<KEY>' --ticket-key '<KEY>' --ticket-status '<status>'` to `uv run scripts/design_unit.py save`.
5. Run `uv run scripts/update.py --kb <dir>`, and always cite `jira:<KEY>` with its `origin_url`.

A `refused <source>:<file>:<line>` line on stdout means that content was left out of the KB: tell the user each such line, whatever the exit code, and do not edit the source to get it through. This applies to `connect.py sync`, `design_unit.py save` and every step above.

---
name: jira-read
description: Sync Jira tickets. "jira ticket".
---

# jira-read

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

Never call Rovo, Atlassian Intelligence or the search tools of an Atlassian MCP server, even when one is connected: they can cost extra. Ask the user for the ticket address.

Never ask for a token here, and never type or export one in your shell: it would stay in the transcript and be gone at the next command. When it is missing, ask the user to open a terminal window of their own, run `read -rs JIRA_TOKEN && export JIRA_TOKEN`, set the other variables and run the `sync` command there.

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

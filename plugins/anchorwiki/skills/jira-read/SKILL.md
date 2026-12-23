---
name: jira-read
description: Sync Jira tickets. "지라 티켓 가져와", "jira ticket".
---

**First look whether the working folder has `scripts/answer.py`.** If not, do nothing else and ask nothing else. Tell the person in one sentence, in their language: the plugin does not work alone, it needs a clone of https://github.com/ko-itbuddy/anchorwiki, and the agent has to be started in that folder. Do not search other folders for the scripts and do not clone it yourself.

# jira-read

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

1. Parse Jira browse URL (or key with `JIRA_BASE_URL`):
   ```bash
   uv run scripts/connect.py jira parse-url 'https://<host>/browse/<KEY>'
   ```
2. Check remote `updated` timestamp before downloading full issue:
   ```bash
   uv run scripts/connect.py jira status 'https://<host>/browse/<KEY>' --kb <dir> --source '<src>' --unit-id 'jira-<key>'
   ```
3. Sync ADF description -> standard template (`배경 및 목적` / `요구사항 및 완료 조건` / `연관 코드·문서·화면`), mandatory `origin_url`, labels/components/status -> `keywords`, and image attachments -> external cache:
   ```bash
   uv run scripts/connect.py jira sync 'https://<host>/browse/<KEY>' --kb <dir> --source '<src>'
   ```
4. Manual entry (no API token needed): pass `--connector jira --origin-url 'https://<host>/browse/<KEY>' --ticket-key '<KEY>' --ticket-status '<status>'` to `uv run scripts/design_unit.py save`.
5. Run `uv run scripts/update.py --kb <dir>`, and always cite `jira:<KEY>` with its `origin_url`.

A `refused <source>:<file>:<line>` line on stdout means that content was left out of the KB: tell the user each such line, whatever the exit code, and do not edit the source to get it through. This applies to `connect.py sync`, `design_unit.py save` and every step above.

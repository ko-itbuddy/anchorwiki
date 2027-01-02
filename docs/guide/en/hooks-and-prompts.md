# How Hooks & Skills Work — Practical Prompt Guide

When you install the Gungye Wiki plugin in Claude Code, Codex CLI, Antigravity, or Gemini CLI, **21 skills** and **5 automatic hooks** wire into your agent automatically. This guide explains what runs behind the scenes and how to prompt Gungye Wiki for accurate answers with minimal tokens.

## 1. What Runs Automatically After Installing the Plugin

```mermaid
flowchart LR
  U["Your prompt"] --> H1["SessionStart<br/>(session_start.py)"]
  U --> H2["Prompt hook<br/>(skill_hint.py)"]
  H2 --> A["AI agent<br/>+ matching skill"]
  A --> H3["Tool guard hook<br/>(guard.py / plugin_guard.py)"]
  H3 --> C["gye command<br/>(local SQLite · dumps/*.sql)"]
  C --> P["Before git push<br/>pre-push hook (push_check.py)"]
```

| Hook | When it runs | What it does | Safety & cost |
|---|---|---|---|
| **Startup notice** (`session_start.py`) | `SessionStart` | Shows the attachment banner and drift or news notices. After compaction or clear, resets the session's `shown.tsv` history and says in one line how to search the lessons | No network or subprocesses · fail-open |
| **Activity & elapsed time** (`activity.py`) | After `gye` commands or `kb-*` subagents (`PostToolUse`) | Reports the action, short KB label (`@name`), completion status, and elapsed time (`0.4s`, `1m23s`) via `systemMessage` (Claude/Codex) or inline `user_markdown` (`agy`) | Stores no raw commands, queries, or prompts · fail-open |
| **Skill & lesson hint** (`skill_hint.py`) | On every prompt (`UserPromptSubmit` / `BeforeAgent` / `PreInvocation`) | Suggests at most one skill and includes matching project and shared lessons verbatim. Selects the project scope automatically in a clone and prompts the agent to record corrections | Never blocks · skips pastes over 2,000 chars |
| **Tool guard** (`guard.py` / `plugin_guard.py`) | `PreToolUse` / `BeforeTool` | Shows file-scoped lessons before file reads or edits. Blocks direct writes to `dumps/*.sql` and `kb.db`, agent-side `gye trust`, `git push --no-verify`, and edits to protected settings | Applies `ApartLog` isolation and uses only the standard library in the Windows child process (approve once under `/hooks` in Codex CLI) |
| **Public push check** (`push_check.py`) | Before `git push` in a wiki repo | Blocks pushing a non-`public` wiki to a public remote | Installed by `gye init` / `gye update`; leaves foreign hooks intact |

> **Why hooks matter:** You do not have to paste "never edit SQL dumps directly" or "check lessons first" into every prompt. Hooks handle the guardrails and routing so you can focus on questions and decisions.

## 2. The 21 Installed Skills (Triggered by Everyday Language)

| Area | Skill | Everyday phrases that trigger it |
|---|---|---|
| **Ask & trace** | `ask` | "where is this handled?", "what's the evidence?", "last week's decisions", "if this value is empty" |
| **Build & ingest** | `add-source` | "create a wiki", "add this repo", "split this part out" |
| | `map` | "fill the map", "is everything connected?", "which screen calls this API?" |
| | `impact-report` | "make an impact map and before/after screen report" |
| | `new-pack` | "create a new domain pack" |
| **Connectors** | `figma-read` | "read this figma", "import figma" |
| | `confluence-read` | "read confluence page" |
| | `jira-read` | "sync jira ticket" |
| | `move-originals` | "move these files to S3" |
| **Maintain** | `record` | "record this fact", "note this in the wiki", "link another wiki" |
| | `refresh` | "looks outdated", "bring up to date", "did linked items change?" |
| | `review` | "verify these facts", "review heuristic" |
| | `delete` | "delete this fact", "bring it back", "who deleted this?" |
| | `build-terms` | "search misses this", "group these synonyms" |
| **Memory & flow** | `log` | "what did I do?", "weekly report", "lessons learned for this file" |
| | `collab-space` | "run this in another space", "hand off to another tab" |
| Workflow | `before-change` | Check impact and evidence before editing |
|  | `context-pack` | Hand a task and evidence to another session |
|  | `grounded-pr-review` | Review a pull request against its sources |
|  | `lesson-harvest` | Collect lesson candidates and check skill conflicts |
|  | `wiki-hygiene` | Inspect gaps, drift, and review status |

## 3. Four Prompt Habits That Save Tokens & Stop Hallucinations

1. **Include exact names.** Naming a function, `table.column`, or `POST /api/...` triggers deterministic `1a`/`1b`/`1c` graph traversal instead of noisy keyword scanning.
2. **Ask for lessons and blast radius before editing.** Checking `gye log lessons --files ...` and impact first prevents overnight rework loops.
3. **Scope broad questions with category/exclude filters.** Asking only `code` and `decision` (or excluding `log`) keeps outputs tight.
4. **Demand full-source proof before concluding "unused".** "Not in the wiki" is not "absent from all originals"—ask for `search_originals`.

## 4. Ten Copy-Paste Prompt Templates

### (0) Ask your AI to auto-install, update, or cleanly uninstall
| Action | Command run automatically | Prompt |
|---|---|---|
| **Auto-install & wire** | `install.sh` / `install.ps1` (calls `gye self plugins --yes`) | `Run the one-line installer for this OS (install.sh on macOS/Linux, install.ps1 on Windows) to auto-configure Gungye Wiki plugins, skills, and hooks for Claude Code, Codex, and Antigravity, then run "gye install parsers --yes" and "gye doctor --no-lsp".` |
| **Update all CLIs** | `gye self update` | `Run "gye self update" and "gye doctor --no-lsp" to update Gungye Wiki and every detected AI tool's (Claude Code, Codex, Antigravity) plugins, skills, and hooks.` |
| **Clean uninstall** | `gye self uninstall --dry-run` → `--yes` | `Run "gye self uninstall --dry-run" first to show what will be removed and confirm KBs, @work logs, and GitHub repos stay safe; after I confirm, run "gye self uninstall --yes".` |

### (1) Check impact before changing code
```text
I am about to change check_refund_window (or the orders table). Using the wiki, list every affected screen, API, job, and any unverified/gap path with file:line and commit hashes.
```

### (2) Trace empty/NULL values
```text
What breaks if orders.receiver_name is NULL? Report whether it can occur (including "unknown") with source lines, and suggest a read-only SQL query I can run myself to count affected rows.
```

### (3) Confirm something is truly unused across all originals
```text
Search all registered originals to verify whether legacy_discount_code still appears anywhere. Do not say "none" if any file could not be read—list what was skipped.
```

### (4) Add a repository and build the map
```text
Add this repository to ../team-wiki/kb as a source, draw the map, and list unlinked gaps. If trust is required, print the exact command for me to run in my terminal.
```

### (5) Narrow search scope to save tokens
```text
Look up refund policy only in code and decisions (--category code,decision), excluding work logs (--exclude-category log), and keep the summary brief.
```

### (6) Map everyday words to keywords (with optional Jev / read-only AI CLI opt-in)
```text
Some searches miss obvious synonyms. Run gye words --ask (or gye words --auto when auto_cli is configured in keyword-chooser.toml) to map deterministic matches and automatic classifications/reviews first, then handle only the remaining words through review.
```

### (7) Read lessons on files before editing
```text
Before editing src/pay/webhook.py, show every matching lesson verbatim with its original file and line, and state in one sentence what we will do differently.
```

### (8) Capture a correction as a lesson immediately
```text
No, I already said payment webhooks must validate the idempotency key first. Record that lesson right now attached to src/pay/webhook.py.
```

### (9) Make an impact map and before/after screen report
```text
Use impact-report to show how the refund policy change affects the system and its screens. Render the HTML with mark_diagram.py and mark_screen.py. Cite the evidence for each change and mark any unverified links.
```

> **Next:** See [Optional Jev keyword classifier][reference-선택형-키워드-분류기-jev] (KO) for opt-in keyword mapping setup, and [Ask questions](ask.md) for `--category`, `--quick`, and `--max-bytes`.

[reference-선택형-키워드-분류기-jev]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#선택형-키워드-분류기-jev

# Proposal: a prompt hook that names the skill (not installed)

`skill_hint.py` reads the user's message, looks it up in `agent-src/triggers.toml` and adds one line of context naming at most one skill. It never blocks, stores nothing and calls no model. No CLI configuration refers to it: `scripts/project.py` writes no entry for it.

All four CLIs send the message as `prompt` in the JSON on stdin; only the event name and the output differ. Checked in the public documentation on 2026-12-22.

| CLI | Event | Output | Entry to add |
|---|---|---|---|
| Claude Code [1] | `UserPromptSubmit` | `hookSpecificOutput.additionalContext` | `.claude/settings.json` |
| Codex CLI [2] | `UserPromptSubmit` | `hookSpecificOutput.additionalContext` | `.codex/hooks.json`; the user trusts it once in `/hooks` |
| Gemini CLI [3] | `BeforeAgent` | `hookSpecificOutput.additionalContext` | `.gemini/settings.json` |
| Antigravity [4] | `UserPromptSubmit`, portable plugin hooks only (documented for App 2.39.0 and later) | `additional_context` | `hooks.json` at the plugin root |

Claude Code and Codex CLI, next to the existing `PreToolUse` key (`--agent codex` for Codex):

```json
"UserPromptSubmit": [
  {"hooks": [{"type": "command", "command": "uv run agent-src/hooks/skill_hint.py --agent claude", "timeout": 10}]}
]
```

Gemini CLI, next to `BeforeTool` (its timeout is in milliseconds):

```json
"BeforeAgent": [
  {"hooks": [{"name": "kag-skill-hint", "type": "command", "command": "uv run agent-src/hooks/skill_hint.py --agent gemini", "timeout": 10000}]}
]
```

Antigravity, in a plugin that declares Agent Plugins 1.1.0:

```json
{
  "$schema": "https://agent-plugins.org/schemas/1.1.0/hooks.schema.json",
  "hooks": {"UserPromptSubmit": [{"command": "uv", "args": ["run", "${PLUGIN_ROOT}/hooks/skill_hint.py", "--agent", "agy"]}]}
}
```

The script and `triggers.toml` must then be copied into the plugin folder, keeping `hooks/skill_hint.py` one level below `triggers.toml`. The native `.agents/hooks.json` has no prompt event: `PreInvocation` runs before every model call and its injected text stays in the conversation, so it is not proposed.

## What installing needs

1. The projection adapters in `kagkit/adapters/projection/` write the entries above; the generated files are not edited by hand.
2. One real session per CLI confirms that the hint arrives. The tests cover only the script's input and output.
3. The wrong-hint rate is counted on real messages first. The sentences in `tests/fixtures/trigger_sentences.tsv` are invented.

[1] https://code.claude.com/docs/en/hooks
[2] https://learn.chatgpt.com/docs/hooks
[3] https://geminicli.com/docs/hooks/reference/
[4] https://antigravity.google/docs/build-plugins.md, https://antigravity.google/docs/hooks.md

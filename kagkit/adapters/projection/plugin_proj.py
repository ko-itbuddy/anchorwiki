"""The plugin for Claude Code, Codex CLI, Gemini CLI and Antigravity (`agy`): the repository itself.

Each program copies only the folder of the plugin, and the skills need `scripts/`, `kagkit/` and `packs/`. So the
plugin is the top of the repository, and what the programs look for there is generated here: `skills/`, `agents/`,
`rules/`, `hooks/hooks.json`, `hooks.json` and the manifests. `gemini-extension.json` comes from gemini_proj.py.
"""

from __future__ import annotations

import json

from kagkit import __version__
from kagkit.adapters.projection._frontmatter import (
    diff_trees,
    is_skill_ignored,
    normalize_skill_frontmatter,
    parse_frontmatter,
    parse_skillignore,
)
from kagkit.adapters.projection._hook_command import PLUGIN_GUARD, PLUGIN_HINT, plugin_command, plugin_command_agy, plugin_command_windows

REPO_URL = "https://github.com/ko-itbuddy/anchorwiki"

# A plugin brings the skills but not the programs they call. Only the copies in the plugin say so:
# whoever works in a clone has the programs.
NEEDS_CLONE = (
    "**First look whether the working folder has `scripts/answer.py`.** If not, do nothing else and ask nothing else. "
    "Tell the person in one sentence, in their language: the plugin does not work alone, it needs a clone of "
    f"{REPO_URL}, and the agent has to be started in that folder. "
    "Do not search other folders for the scripts and do not clone it yourself.\n\n"
)


def _with_notice(skill: str) -> str:
    head, sep, body = skill.partition("\n---\n")
    return f"{head}{sep}\n{NEEDS_CLONE}{body.lstrip()}" if sep else NEEDS_CLONE + skill


# The tools that agent-src/hooks/plugin_guard.py judges; all others start nothing. A test compares the two.
GUARDED_TOOLS = (
    "Bash", "Edit", "Grep", "Monitor", "MultiEdit", "NotebookEdit", "NotebookRead", "Read", "Write", "apply_patch", "edit_file", "exec_command",
    "grep_search", "local_shell", "multi_replace_file_content", "read_file", "read_many_files", "replace", "replace_file_content", "run_command",
    "run_shell_command", "shell", "view_file", "write_file", "write_to_file",
)


def _hook_files() -> dict[str, str]:
    """hooks/hooks.json is read by Claude Code, Codex and Gemini CLI, each for the events it knows; hooks.json by Antigravity."""
    tools = "|".join(GUARDED_TOOLS)

    def shared(hook: tuple[str, str]) -> list[dict[str, object]]:
        return [{"type": "command", "command": plugin_command(hook, "claude"), "commandWindows": plugin_command_windows(hook), "timeout": 10}]

    def gemini(name: str, hook: tuple[str, str]) -> list[dict[str, object]]:
        return [{"name": name, "type": "command", "command": plugin_command(hook, "gemini"), "timeout": 10000}]

    both = {
        "hooks": {
            "PreToolUse": [{"matcher": tools, "hooks": shared(PLUGIN_GUARD)}],
            "UserPromptSubmit": [{"hooks": shared(PLUGIN_HINT)}],
            "BeforeTool": [{"matcher": f"^({tools})$", "hooks": gemini("anchorwiki-guard", PLUGIN_GUARD)}],
            "BeforeAgent": [{"hooks": gemini("anchorwiki-skill-hint", PLUGIN_HINT)}],
        }
    }
    agy = {"anchorwiki-guard": {"PreToolUse": [{"matcher": tools, "hooks": [{"type": "command", "command": plugin_command_agy(), "timeout": 10}]}]}}
    return {name: json.dumps(what, indent=2, ensure_ascii=False) + "\n" for name, what in (("hooks/hooks.json", both), ("hooks.json", agy))}


class PluginProjection:
    agent = "plugins"

    def render(self, agent_src: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = _hook_files()
        ignored = parse_skillignore(agent_src.get(".skillignore", ""))

        # Claude Code & Codex CLI plugin manifest + marketplace catalog
        claude_plugin = {
            "name": "anchorwiki",
            "version": __version__,
            "description": "Cross-Git-Repo hexagonal AnchorWiki with static sync, Figma/Confluence/Jira connectors, Haiku/Ollama readers, and orchestrator collab.",
            "author": {"name": "ko-itbuddy"},
            "repository": REPO_URL,
            "license": "SEE LICENSE IN LICENSE",
        }
        out[".claude-plugin/plugin.json"] = json.dumps(claude_plugin, indent=2, ensure_ascii=False) + "\n"

        marketplace = {
            "name": "anchorwiki-marketplace",
            "owner": {"name": "ko-itbuddy"},
            "plugins": [
                {
                    "name": "anchorwiki",
                    "source": "./",
                    "description": "Zero-vector Cross-Git-Repo AnchorWiki (program, skills, agents, hooks).",
                }
            ],
        }
        out[".claude-plugin/marketplace.json"] = json.dumps(marketplace, indent=2, ensure_ascii=False) + "\n"

        # Antigravity looks here first; a plugin.json at the top would also be the one that Codex takes before the others.
        agy_plugin = {
            "$schema": "https://antigravity.google/schemas/v1/plugin.json",
            "name": "anchorwiki",
            "version": __version__,
            "description": "Cross-Git-Repo hexagonal AnchorWiki with static sync, Figma/Confluence/Jira connectors, Haiku/Ollama readers, and multi-space collab.",
            "author": {"name": "ko-itbuddy"},
            "homepage": REPO_URL,
            "repository": REPO_URL,
        }
        out[".antigravity-plugin/plugin.json"] = json.dumps(agy_plugin, indent=2, ensure_ascii=False) + "\n"

        if "instructions.md" in agent_src:
            out["rules/AGENTS.md"] = (
                agent_src["instructions.md"].replace("\r\n", "\n").rstrip() + "\n"
            )

        for rel, content in sorted(agent_src.items()):
            if rel.startswith("skills/") and rel.endswith("/SKILL.md"):
                skill_name = rel.split("/")[1]
                if is_skill_ignored(skill_name, ignored):
                    continue
                out[rel] = _with_notice(normalize_skill_frontmatter(content))
            elif rel.startswith("agents/") and rel.endswith(".md"):
                meta, body = parse_frontmatter(content)
                name = meta.get("name", rel.rsplit("/", 1)[-1][:-3])
                desc = meta.get("description", "")
                out[f"agents/{name}.md"] = (
                    f"---\nname: {name}\ndescription: {desc}\n---\n\n{body}\n"
                )

        return out

    def diff(self, rendered: dict[str, str], existing: dict[str, str]) -> list[str]:
        return diff_trees(rendered, existing)

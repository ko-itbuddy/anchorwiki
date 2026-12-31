"""The plugin for Claude Code, Codex CLI, Gemini CLI and Antigravity (`agy`): the repository itself.

Each program copies only the folder of the plugin, and the skills need `scripts/`, `gungye_wiki/` and `packs/`. So the
plugin is the top of the repository, and what the programs look for there is generated here: `skills/`, `agents/`,
`rules/`, `hooks/hooks.json`, `hooks.json` and the manifests. `claude-agents/` is for Claude Code alone: its reader names a light model. `gemini-extension.json` comes from gemini_proj.py.
"""

from __future__ import annotations

import json
import re

from gungye_wiki import __version__
from gungye_wiki.adapters.projection._frontmatter import (
    READERS,
    diff_trees,
    is_skill_ignored,
    model_key,
    normalize_skill_frontmatter,
    only_reads,
    parse_frontmatter,
    parse_models_toml_text,
    parse_skillignore,
)
from gungye_wiki.adapters.projection._hook_command import PLUGIN_ACTIVITY, PLUGIN_GUARD, PLUGIN_HINT, PLUGIN_SESSION, plugin_command, plugin_command_agy, plugin_command_windows

REPO_URL = "https://github.com/ko-itbuddy/gungye-wiki"

# The skills are written for a clone, `uv run scripts/answer.py --kb <dir>`. In a plugin the working folder is the user's
# own and has no `scripts/`, so there every command becomes `gye answer --kb <dir>`, and the first lines say what `gye` is.
# No program offers one variable for the plugin's folder that all four fill in: a skill knows its own folder, and an
# agent only the variable of Claude Code.
_USE = """`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`gye peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `gye` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `gye NAME` (for `scripts/gye.py VERB`, `gye VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of Gungye Wiki) by hand. What a message leaves to a person, above all `gye trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself."""

SKILL_START = f"""**`gye` below is short for `sh "<folder of this SKILL.md>/../../scripts/gye"`**, on Windows for `& "<folder of this SKILL.md>\\..\\..\\scripts\\gye.cmd"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
{_USE}

"""
AGENT_START = f"""**`gye` below is short for `sh "${{CLAUDE_PLUGIN_ROOT}}/scripts/gye"`**. When a name in `${{...}}` still stands there, use the whole path that you were given for `gye`; without one, ask for it and stop.
{_USE}

"""
RULES_START = """`gye` below is the program `scripts/gye` in the folder of this plugin, one folder above this file. Each skill of the plugin says how to start it.
"""

# What holds in a clone only: (its text in agent-src, what the plugin says instead). Each has to be there, or the
# change that took it away is told of.
CLONE_ONLY = {
    "skills/ask/skill.src.md": (("   To try it: `examples/shop/kb`, `examples/town-library/kb`.\n", ""),),
    "skills/map/skill.src.md": (("the command needs `--extra map`", "`gye install parsers` shows what it would fetch; add `--yes` once the user agrees"),),
    # Without --dest a pack lands in the folder of the plugin, which the next update of the plugin takes away.
    "skills/new-pack/skill.src.md": (
        ("scripts/pack.py new <name>`", "scripts/pack.py new <name> --dest <folder of the user>/<name>`"),
        ("scripts/pack.py lint packs/<name>`", "scripts/pack.py lint <folder of the user>/<name>`"),
    ),
    "instructions.md": (
        ("# gungye-wiki\n\nZero-API-key, zero-vector KAG knowledge base.\n", "# Gungye Wiki\n\n" + RULES_START),
        (" (`examples/shop/kb`, `examples/town-library/kb`)", ""),
        ("Use `scripts/record.py`, `review.py`, `promote.py`, `build.py`, `migrate.py`.", "Use `gye record`, `gye review`, `gye promote`, `gye build`, `gye migrate`."),
        ("7. Edit only `agent-src/`, then run `uv run scripts/project.py` (check with `--check`).\n", ""),
        ("8. Stay in this folder. After `cd` elsewhere the guard blocks all tool calls. For a KB elsewhere use `--kb <dir>` and full paths.\n", ""),
        ("9. To change Gungye Wiki, trials too: take a task, branch from and PR into its `release/X.Y.Z`; skill `contribute`.\n", ""),
    ),
}


def for_plugin(rel: str, text: str) -> str:
    """The text of a skill, an agent or the rules, with commands that work in any folder."""
    text = text.replace("\r\n", "\n")
    for old, new in CLONE_ONLY.get(rel, ()):
        if text.count(old) != 1:
            raise ValueError(f"agent-src/{rel} no longer holds once what the plugin replaces: {old.strip()[:80]!r}. Change CLONE_ONLY in plugin_proj.py with it")
        text = text.replace(old, new)
    text = re.sub(r"uv run (?:--extra \w+ )*scripts/gye\.py", "gye", text)
    text = re.sub(r"uv run (?:--extra \w+ )*scripts/(\w+)\.py", r"gye \1", text)
    return re.sub(r"`(?:scripts/)?([a-z_]+)\.py\b", r"`gye \1", text)


def _skill(rel: str, text: str) -> str:
    head, _, body = normalize_skill_frontmatter(for_plugin(rel, text)).partition("\n---\n")
    return f"{head}\n---\n\n{SKILL_START}{body.lstrip()}"


def agent_head(rel: str, meta: dict[str, str], models: dict[str, str]) -> str:
    """The first lines of an agent for Claude Code, in a clone and in the plugin. An agent on the model "main" names none and reads CLAUDE.md, as the main one does."""
    name = meta.get("name", rel.rsplit("/", 1)[-1][:-3])
    if meta.get("may_run") == "false":
        tools = "Read, Grep, Glob" if meta.get("may_search") == "true" else "Read"
    else:
        tools = "Read, Grep, Glob, Bash" if meta.get("may_write", "false") in ("false", "gateway") else "Read, Grep, Glob, Bash, Edit, Write"
    model = models[model_key(name, meta)]
    model_line = "" if model == "main" else f"model: {model}\n"
    omit_line = "omitClaudeMd: true\n" if model_line and name in (*READERS, "kb-reviewer") else ""
    return f"---\nname: {name}\ndescription: {meta.get('description', '')}\ntools: {tools}\n{model_line}{omit_line}---\n\n"


# The tools judged by agent-src/hooks/plugin_guard.py.
_PLUGIN_GUARDED_TOOLS = (
    "Artifact", "Bash", "Edit", "Grep", "LSP", "Monitor", "MultiEdit", "NotebookEdit", "NotebookRead", "PowerShell", "Read", "SendUserFile",
    "Write", "apply_patch", "delete_file", "edit_file", "exec_command", "grep_search", "local_shell", "manage_task", "multi_replace_file_content",
    "notebook_edit", "notebook_execution", "read_file", "read_many_files", "replace", "replace_file_content", "run_command", "run_shell_command",
    "search_file_content", "sed_file", "send_command_input", "shell", "view_file", "write_file", "write_to_file",
)

# The clone also checks glob paths and records start times for KB agents.
GUARDED_TOOLS = (*_PLUGIN_GUARDED_TOOLS, "Glob", "glob", "Agent", "Task", "spawn_agent", "invoke_subagent", "invoke_agent")


def _hook_files() -> dict[str, str]:
    """hooks/hooks.json is read by Claude Code, Codex and Gemini CLI, each for the events it knows; hooks.json by Antigravity."""
    tools = "|".join(_PLUGIN_GUARDED_TOOLS)

    def shared(hook: tuple[str, str]) -> list[dict[str, object]]:
        return [{"type": "command", "command": plugin_command(hook, "claude"), "commandWindows": plugin_command_windows(hook), "timeout": 10}]

    def gemini(name: str, hook: tuple[str, str], *, windows_noop: bool = False) -> list[dict[str, object]]:
        entry: dict[str, object] = {"name": name, "type": "command", "command": plugin_command(hook, "gemini"), "timeout": 10000}
        if windows_noop:
            entry["commandWindows"] = "exit /b 0"
        return [entry]

    activity_tools = "Bash|PowerShell|exec_command|shell|local_shell|run_command|Agent|Task|spawn_agent|invoke_subagent"
    both = {
        "hooks": {
            "SessionStart": [{"hooks": [*shared(PLUGIN_SESSION), *gemini("gungye-wiki-session-start", PLUGIN_SESSION, windows_noop=True)]}],
            "PreToolUse": [{"matcher": tools, "hooks": shared(PLUGIN_GUARD)}],
            "PostToolUse": [{"matcher": activity_tools, "hooks": shared(PLUGIN_ACTIVITY)}],
            "UserPromptSubmit": [{"hooks": shared(PLUGIN_HINT)}],
            "BeforeTool": [{"matcher": f"^({tools})$", "hooks": gemini("gungye-wiki-guard", PLUGIN_GUARD)}],
            "BeforeAgent": [{"hooks": gemini("gungye-wiki-skill-hint", PLUGIN_HINT)}],
        }
    }
    agy = {
        "gungye-wiki-guard": {"PreToolUse": [{"matcher": tools, "hooks": [{"type": "command", "command": plugin_command_agy(PLUGIN_GUARD), "timeout": 10}]}]},
        "gungye-wiki-activity": {"PostToolUse": [{"matcher": "run_command|invoke_subagent", "hooks": [{"type": "command", "command": plugin_command_agy(PLUGIN_ACTIVITY), "timeout": 10}]}]},
        "gungye-wiki-skill-hint": {"PreInvocation": [{"type": "command", "command": plugin_command_agy(PLUGIN_HINT), "timeout": 10}]},
        "gungye-wiki-session-start": {"SessionStart": [{"type": "command", "command": plugin_command_agy(PLUGIN_SESSION), "timeout": 10}]},
    }
    return {name: json.dumps(what, indent=2, ensure_ascii=False) + "\n" for name, what in (("hooks/hooks.json", both), ("hooks.json", agy))}


class PluginProjection:
    agent = "plugins"

    def render(self, agent_src: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = _hook_files()
        ignored = parse_skillignore(agent_src.get(".skillignore", ""))

        # Claude Code & Codex CLI plugin manifest + marketplace catalog
        claude_plugin = {
            "name": "gungye-wiki",
            "version": __version__,
            "description": "Cross-Git-Repo hexagonal Gungye Wiki with static sync, Figma/Confluence/Jira connectors, Haiku/Ollama readers, and orchestrator collab.",
            "author": {"name": "ko-itbuddy"},
            "repository": REPO_URL,
            "license": "SEE LICENSE IN LICENSE",
            "agents": [f"./claude-{rel}" for rel in sorted(agent_src) if rel.startswith("agents/") and rel.endswith(".md")],
        }
        out[".claude-plugin/plugin.json"] = json.dumps(claude_plugin, indent=2, ensure_ascii=False) + "\n"

        marketplace = {
            "name": "gungye-wiki-marketplace",
            "owner": {"name": "ko-itbuddy"},
            "plugins": [
                {
                    "name": "gungye-wiki",
                    "source": "./",
                    "description": "Zero-vector Cross-Git-Repo Gungye Wiki (program, skills, agents, hooks).",
                }
            ],
        }
        out[".claude-plugin/marketplace.json"] = json.dumps(marketplace, indent=2, ensure_ascii=False) + "\n"

        # Antigravity looks here first; a plugin.json at the top would also be the one that Codex takes before the others.
        agy_plugin = {
            "$schema": "https://antigravity.google/schemas/v1/plugin.json",
            "name": "gungye-wiki",
            "version": __version__,
            "description": "Cross-Git-Repo hexagonal Gungye Wiki with static sync, Figma/Confluence/Jira connectors, Haiku/Ollama readers, and multi-space collab.",
            "author": {"name": "ko-itbuddy"},
            "homepage": REPO_URL,
            "repository": REPO_URL,
        }
        out[".antigravity-plugin/plugin.json"] = json.dumps(agy_plugin, indent=2, ensure_ascii=False) + "\n"

        if "instructions.md" in agent_src:
            out["rules/AGENTS.md"] = for_plugin("instructions.md", agent_src["instructions.md"]).rstrip() + "\n"

        for rel, content in sorted(agent_src.items()):
            if rel.startswith("skills/") and rel.endswith("/skill.src.md"):
                skill_name = rel.split("/")[1]
                if is_skill_ignored(skill_name, ignored):
                    continue
                out[f"skills/{skill_name}/SKILL.md"] = _skill(rel, content)
            elif rel.startswith("agents/") and rel.endswith(".md"):
                meta, body = parse_frontmatter(for_plugin(rel, content))
                name = meta.get("name", rel.rsplit("/", 1)[-1][:-3])
                desc = meta.get("description", "")
                start = "" if meta.get("may_run") == "false" else AGENT_START
                out[f"agents/{name}.md"] = (
                    f"---\nname: {name}\ndescription: {desc}\n{only_reads(meta)}---\n\n{start}{body}\n"
                )
                sections = parse_models_toml_text(agent_src.get("models.toml", ""))
                models = {**sections["claude"], **sections.get("claude_plugin", {})}
                out[f"claude-{rel}"] = f"{agent_head(rel, meta, models)}{start}{body}\n"

        return out

    def diff(self, rendered: dict[str, str], existing: dict[str, str]) -> list[str]:
        return diff_trees(rendered, existing)

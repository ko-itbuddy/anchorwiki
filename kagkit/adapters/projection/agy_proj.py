"""Google Antigravity (`agy`) projection adapter (`.agents/rules/kag.md`, `.agents/agents/*`, `.agents/models.json`, `.agents/hooks.json`)."""

from __future__ import annotations

import json

from kagkit.adapters.projection._frontmatter import (
    diff_trees,
    is_skill_ignored,
    model_key,
    normalize_skill_frontmatter,
    parse_frontmatter,
    parse_models_toml_text,
    parse_skillignore,
)
from kagkit.adapters.projection._hook_command import agy_clone_command


def _agy_hooks() -> dict[str, object]:
    """Antigravity hooks.json uses named top-level hook groups and runs with CWD = `.agents/`."""
    return {
        "kag-guard": {
            "PreToolUse": [
                {
                    "matcher": ".*",
                    "hooks": [
                        {
                            "type": "command",
                            "command": "uv run --project .. python -I ../agent-src/hooks/guard.py --agent agy",
                        }
                    ],
                }
            ]
        },
        "kag-activity": {
            "PostToolUse": [
                {
                    "matcher": "run_command|invoke_subagent",
                    "hooks": [
                        {
                            "type": "command",
                            "command": agy_clone_command("activity.py"),
                            "timeout": 10,
                        }
                    ],
                }
            ]
        },
        "kag-skill-hint": {
            "PreInvocation": [
                {
                    "type": "command",
                    "command": agy_clone_command("skill_hint.py"),
                    "timeout": 10,
                }
            ]
        },
        "kag-session-start": {
            "SessionStart": [
                {
                    "type": "command",
                    "command": agy_clone_command("session_start.py"),
                    "timeout": 10,
                }
            ]
        },
    }


class AgyProjection:
    agent = "agy"

    def render(self, agent_src: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        models = parse_models_toml_text(agent_src.get("models.toml", ""))["agy"]
        ignored = parse_skillignore(agent_src.get(".skillignore", ""))

        if "instructions.md" in agent_src:
            out[".agents/rules/kag.md"] = (
                "---\n"
                "trigger: always_on\n"
                "description: kag-harness-universal core operating rules\n"
                "---\n\n"
                + agent_src["instructions.md"].replace("\r\n", "\n").rstrip()
                + "\n"
            )

        out[".agents/models.json"] = (
            json.dumps(
                {
                    "lead_model": models["lead_model"],
                    "default_model": models["default_model"],
                    "reader_model": models["reader_model"],
                    "fast_model": models["fast_model"],
                    "strong_model": models["strong_model"],
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n"
        )

        for rel, content in sorted(agent_src.items()):
            if rel.startswith(("skills/", "contributor/")) and rel.endswith("/SKILL.md"):
                skill_name = rel.split("/")[1]
                if is_skill_ignored(skill_name, ignored):
                    continue
                out[f".agents/skills/{skill_name}/SKILL.md"] = normalize_skill_frontmatter(content)
            elif rel.startswith("agents/") and rel.endswith(".md"):
                meta, body = parse_frontmatter(content)
                name = meta.get("name", rel.rsplit("/", 1)[-1][:-3])
                desc = meta.get("description", "")
                may_write = meta.get("may_write", "false")
                tools = ("read_file, grep_search" if meta.get("may_search") == "true" else "read_file") if meta.get("may_run") == "false" else (
                    "read_file, run_command"
                    if may_write in ("false", "gateway")
                    else "read_file, edit_file, write_file, run_command"
                )
                model = models[model_key(name, meta)]
                out[f".agents/agents/{name}.md"] = (
                    f"---\n"
                    f"name: {name}\n"
                    f"description: {desc}\n"
                    f"tools: {tools}\n"
                    f"model: {model}\n"
                    f"---\n\n"
                    f"{body}\n"
                )

        out[".agents/hooks.json"] = json.dumps(_agy_hooks(), indent=2, ensure_ascii=False) + "\n"
        return out

    def diff(self, rendered: dict[str, str], existing: dict[str, str]) -> list[str]:
        return diff_trees(rendered, existing)

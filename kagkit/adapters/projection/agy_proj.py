"""Google Antigravity (`agy`) projection adapter (`.agents/rules/kag.md`, `.agents/agents/*`, `.agents/hooks.json`)."""

from __future__ import annotations

import json

from kagkit.adapters.projection._frontmatter import (
    diff_trees,
    normalize_skill_frontmatter,
    parse_frontmatter,
)


class AgyProjection:
    agent = "agy"

    def render(self, agent_src: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        if "instructions.md" in agent_src:
            out[".agents/rules/kag.md"] = (
                "---\n"
                "trigger: always_on\n"
                "description: kag-harness-universal core operating rules\n"
                "---\n\n"
                + agent_src["instructions.md"].replace("\r\n", "\n").rstrip()
                + "\n"
            )

        for rel, content in sorted(agent_src.items()):
            if rel.startswith("skills/") and rel.endswith("/SKILL.md"):
                out[f".agents/{rel}"] = normalize_skill_frontmatter(content)
            elif rel.startswith("agents/") and rel.endswith(".md"):
                meta, body = parse_frontmatter(content)
                name = meta.get("name", rel.rsplit("/", 1)[-1][:-3])
                desc = meta.get("description", "")
                may_write = meta.get("may_write", "false")
                tier = meta.get("model_tier", "fast")
                tools = (
                    "read_file, run_command"
                    if may_write in ("false", "gateway")
                    else "read_file, edit_file, write_file, run_command"
                )
                model = "pro" if tier == "strong" else "flash"
                out[f".agents/agents/{name}.md"] = (
                    f"---\n"
                    f"name: {name}\n"
                    f"description: {desc}\n"
                    f"tools: {tools}\n"
                    f"model: {model}\n"
                    f"---\n\n"
                    f"{body}\n"
                )

        # Antigravity hooks.json uses named top-level hook groups and runs with CWD = `.agents/`.
        hooks = {
            "kag-guard": {
                "PreToolUse": [
                    {
                        "matcher": ".*",
                        "hooks": [
                            {
                                "type": "command",
                                "command": "uv run --project .. ../agent-src/hooks/guard.py --agent agy",
                            }
                        ],
                    }
                ]
            }
        }
        out[".agents/hooks.json"] = json.dumps(hooks, indent=2, ensure_ascii=False) + "\n"
        return out

    def diff(self, rendered: dict[str, str], existing: dict[str, str]) -> list[str]:
        return diff_trees(rendered, existing)

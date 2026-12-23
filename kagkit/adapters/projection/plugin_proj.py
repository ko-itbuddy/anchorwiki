"""Installable plugin bundle projection for Claude Code, Codex CLI, and Antigravity (`agy`)."""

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


class PluginProjection:
    agent = "plugins"

    def render(self, agent_src: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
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
        out["plugins/anchorwiki/.claude-plugin/plugin.json"] = (
            json.dumps(claude_plugin, indent=2, ensure_ascii=False) + "\n"
        )

        marketplace = {
            "name": "anchorwiki-marketplace",
            "owner": {"name": "ko-itbuddy"},
            "plugins": [
                {
                    "name": "anchorwiki",
                    "source": "./plugins/anchorwiki",
                    "description": "Zero-vector Cross-Git-Repo AnchorWiki (skills, rules, agents).",
                }
            ],
        }
        out[".claude-plugin/marketplace.json"] = json.dumps(marketplace, indent=2, ensure_ascii=False) + "\n"

        # Antigravity native plugin bundle (`plugins/anchorwiki/`)
        agy_plugin = {
            "name": "anchorwiki",
            "version": __version__,
            "description": "Cross-Git-Repo hexagonal AnchorWiki with static sync, Figma/Confluence/Jira connectors, Haiku/Ollama readers, and multi-space collab.",
            "author": {"name": "ko-itbuddy"},
            "homepage": REPO_URL,
            "repository": REPO_URL,
        }
        out["plugins/anchorwiki/plugin.json"] = json.dumps(agy_plugin, indent=2, ensure_ascii=False) + "\n"

        if "instructions.md" in agent_src:
            out["plugins/anchorwiki/rules/AGENTS.md"] = (
                agent_src["instructions.md"].replace("\r\n", "\n").rstrip() + "\n"
            )

        for rel, content in sorted(agent_src.items()):
            if rel.startswith("skills/") and rel.endswith("/SKILL.md"):
                skill_name = rel.split("/")[1]
                if is_skill_ignored(skill_name, ignored):
                    continue
                out[f"plugins/anchorwiki/{rel}"] = _with_notice(normalize_skill_frontmatter(content))
            elif rel.startswith("agents/") and rel.endswith(".md"):
                meta, body = parse_frontmatter(content)
                name = meta.get("name", rel.rsplit("/", 1)[-1][:-3])
                desc = meta.get("description", "")
                out[f"plugins/anchorwiki/agents/{name}.md"] = (
                    f"---\nname: {name}\ndescription: {desc}\n---\n\n{body}\n"
                )

        return out

    def diff(self, rendered: dict[str, str], existing: dict[str, str]) -> list[str]:
        return diff_trees(rendered, existing)

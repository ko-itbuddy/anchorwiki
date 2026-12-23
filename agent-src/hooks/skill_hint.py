"""Prompt hook for Claude Code, Codex CLI and Gemini CLI: name the skill that fits the user's words.

Reads the hook JSON on stdin, looks the prompt up in `agent-src/triggers.toml` and prints one
line of context naming at most one skill. It never blocks: any failure ends in exit 0 and no output.
`scripts/project.py` registers it for each of them, in the clone and in the plugin (`--plugin`).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from fnmatch import fnmatch
from pathlib import Path

AGENT_SRC = Path(__file__).resolve().parents[1]
MAX_PROMPT = 2000  # longer messages are briefs or pasted text, not ordinary talk
EVENTS = {"claude": "UserPromptSubmit", "codex": "UserPromptSubmit", "gemini": "BeforeAgent"}


def load_table(root: Path = AGENT_SRC) -> dict[str, dict[str, list[str]]]:
    return tomllib.loads((root / "triggers.toml").read_text(encoding="utf-8"))


def disabled_skills(root: Path = AGENT_SRC) -> list[str]:
    path = root.parent / ".skillignore"
    if not path.is_file():
        return []
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def _occurs(word: str, text: str) -> bool:
    if not word.isascii():
        return word in text
    stem = word.removesuffix("*")
    end = "" if word.endswith("*") else r"(?![a-z0-9_])"
    return re.search(rf"(?<![a-z0-9_]){re.escape(stem)}{end}", text) is not None


def pick_skill(prompt: str, table: dict[str, dict[str, list[str]]], disabled: list[str] | None = None) -> str | None:
    text = prompt.strip().lower()
    if not text or text.startswith("/") or len(text) > MAX_PROMPT:
        return None
    best, best_words = None, 0
    for skill, row in table.items():
        if any(fnmatch(skill, pattern) for pattern in disabled or []):
            continue
        for entry in row["match"]:
            words = entry.lower().split()
            if len(words) > best_words and all(_occurs(word, text) for word in words):
                best, best_words = skill, len(words)
    return best


def in_a_clone(folder: str) -> bool:
    """There the hook of the clone names the skill already."""
    here = Path(folder)
    return any((place / "agent-src" / "hooks" / "skill_hint.py").is_file() for place in (here, *here.parents))


def render(agent: str, skill: str, plugin: bool = False) -> str:
    whose = " of the plugin anchorwiki" if plugin else ""
    hint = f"AnchorWiki: if this message is about the knowledge base or its sources, use the `{skill}` skill{whose}."
    output = {"hookEventName": EVENTS[agent], "additionalContext": hint}
    return json.dumps({"hookSpecificOutput": output}, ensure_ascii=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Name the skill that fits a prompt.")
    parser.add_argument("--agent", choices=list(EVENTS), default="claude")
    parser.add_argument("--plugin", action="store_true", help="started by the plugin, for a session in any folder")
    parser.add_argument("--folder", default="", help="where that session is, when the message does not say it")
    args = parser.parse_args(argv)
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if args.plugin and in_a_clone(str(data.get("cwd") or args.folder or Path.cwd())):
            return 0
        skill = pick_skill(str(data.get("prompt", "")), load_table(), disabled_skills())
        if skill:
            sys.stdout.buffer.write((render(args.agent, skill, args.plugin) + "\n").encode("utf-8"))
    except Exception:  # noqa: BLE001 - a hint must never stop the user's message
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

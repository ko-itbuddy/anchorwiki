"""Shared frontmatter parser and diff helper for projection adapters."""

from __future__ import annotations

import tomllib
from typing import Any

from gungye_wiki.adapters.yaml_text import read_head


class CloneProjection:
    """Only a local projection can include the repository's maintainer skills."""

    def __init__(self, *, include_maintainer: bool = False) -> None:
        self.include_maintainer = include_maintainer

    def local_skills(self, agent_src: dict[str, str], folder: str) -> dict[str, str]:
        ignored = parse_skillignore(agent_src.get(".skillignore", ""))
        skills = {}
        for rel, content in agent_src.items():
            if not rel.endswith("/skill.src.md"):
                continue
            kind, name, _ = rel.split("/")
            if kind == "maintainer" and self.include_maintainer:
                text = content.replace("\r\n", "\n")
            elif kind in ("skills", "contributor") and not is_skill_ignored(name, ignored):
                text = normalize_skill_frontmatter(content)
            else:
                continue
            skills[f"{folder}/skills/{name}/SKILL.md"] = text
        return skills


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """The names and values of the YAML head of a Markdown file, and its body."""
    norm = text.replace("\r\n", "\n")
    if not norm.startswith("---\n"):
        return {}, norm.strip()
    end = norm.find("\n---\n", 4)
    if end == -1:
        return {}, norm.strip()
    return read_head(norm[4:end]), norm[end + 5 :].strip()


READERS = ("kb-reader", "kb-part-reader", "kb-finder")


def model_key(name: str, meta: dict[str, str]) -> str:
    """Which model of `models.toml` runs an agent: the readers theirs, the others by their tier."""
    if name in READERS:
        return "reader_model"
    return "strong_model" if meta.get("model_tier", "fast") == "strong" else "fast_model"


def only_reads(meta: dict[str, str]) -> str:
    """The `tools` of an agent that may run nothing, for Gemini CLI: without them it has every tool of the session."""
    if meta.get("may_run") != "false":
        return ""
    return "tools:\n  - read_file\n" + ("  - grep_search\n" if meta.get("may_search") == "true" else "")


def diff_trees(rendered: dict[str, str], existing: dict[str, str]) -> list[str]:
    diffs: list[str] = []
    for path in sorted(rendered):
        if path not in existing:
            diffs.append(f"missing projected file: {path}")
        elif existing[path].replace("\r\n", "\n") != rendered[path].replace("\r\n", "\n"):
            diffs.append(f"drift in projected file: {path}")
    return diffs


def toml_escape_multiline(text: str) -> str:
    safe = text.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
    return f'"""\n{safe}\n"""'


def normalize_skill_frontmatter(text: str) -> str:
    meta, body = parse_frontmatter(text)
    if not meta:
        return text.replace("\r\n", "\n")
    name = meta.get("name", "")
    desc = meta.get("description", "")
    desc_safe = " ".join(desc.split())
    lines = ["---"]
    if name:
        lines.append(f"name: {name}")
    if desc_safe:
        lines.append(f"description: {desc_safe}")
    lines.append("---")
    lines.append("")
    lines.append(body)
    lines.append("")
    return "\n".join(lines)


class _Named(dict[str, Any]):
    """A table of `agent-src/models.toml`; asking for what it does not name says so."""

    def __init__(self, values: dict[str, Any], where: str) -> None:
        super().__init__(values)
        self._where = where

    def __missing__(self, key: str) -> Any:
        raise ValueError(f"agent-src/models.toml names no `{key}`{self._where}")


def parse_models_toml_text(text: str) -> dict[str, dict[str, str]]:
    """The sections of `agent-src/models.toml`: which model runs what, for each tool."""
    if not text.strip():
        raise ValueError("agent-src/models.toml is missing or empty; it says which model each tool runs")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"agent-src/models.toml: {error}") from None
    sections = {
        name: _Named({key: str(value) for key, value in values.items()}, f" in [{name}]")
        for name, values in data.items() if isinstance(values, dict)
    }
    return _Named(sections, " section")


def parse_skillignore(text: str) -> set[str]:
    """Return disabled skill names/globs from `.skillignore`."""
    out: set[str] = set()
    for raw in text.replace("\r\n", "\n").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        out.add(line)
    return out


def is_skill_ignored(skill_name: str, ignored: set[str]) -> bool:
    for pat in ignored:
        if pat == skill_name:
            return True
        if pat.endswith("*") and skill_name.startswith(pat[:-1]):
            return True
    return False

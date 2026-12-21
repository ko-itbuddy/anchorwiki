"""Shared frontmatter parser and diff helper for projection adapters."""

from __future__ import annotations

import re


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Parse simple YAML key: value frontmatter and body."""
    norm = text.replace("\r\n", "\n")
    if not norm.startswith("---\n"):
        return {}, norm.strip()
    end = norm.find("\n---\n", 4)
    if end == -1:
        return {}, norm.strip()
    header = norm[4:end]
    body = norm[end + 5 :].strip()
    meta: dict[str, str] = {}
    for line in header.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"').strip("'")
    return meta, body


def diff_trees(rendered: dict[str, str], existing: dict[str, str]) -> list[str]:
    diffs: list[str] = []
    for path in sorted(rendered):
        if path not in existing:
            diffs.append(f"missing projected file: {path}")
        elif existing[path].replace("\r\n", "\n") != rendered[path].replace("\r\n", "\n"):
            diffs.append(f"drift in projected file: {path}")
    return diffs


def toml_escape_multiline(text: str) -> str:
    safe = text.replace('"""', '\\"\\"\\"')
    return f'"""\n{safe}\n"""'


def normalize_skill_frontmatter(text: str) -> str:
    meta, body = parse_frontmatter(text)
    if not meta:
        return text.replace("\r\n", "\n")
    name = meta.get("name", "")
    desc = meta.get("description", "")
    desc_safe = re.sub(r"\s+", " ", desc).strip()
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

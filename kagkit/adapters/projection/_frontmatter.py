"""Shared frontmatter parser and diff helper for projection adapters."""

from __future__ import annotations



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


def parse_models_toml_text(text: str) -> dict[str, dict[str, str]]:
    """Pure line-based parser for simple `[section]\\nkey = \"val\"` in `agent-src/models.toml`."""
    defaults: dict[str, dict[str, str]] = {
        "claude": {"default_model": "sonnet", "reader_model": "haiku", "fast_model": "haiku", "strong_model": "sonnet"},
        "codex": {
            "default_model": "gpt-5.4",
            "lead_effort": "medium",
            "reader_model": "gpt-5.1-codex-mini",
            "fast_model": "gpt-5.1-codex-mini",
            "strong_model": "gpt-5.4",
        },
        "agy": {
            "lead_model": "Orchestrator (Neon)",
            "default_model": "flash",
            "reader_model": "flash_lite",
            "fast_model": "flash",
            "strong_model": "pro",
        },
        "gemini": {
            "default_model": "gemini-2.5-pro",
            "reader_model": "gemini-2.5-flash-lite",
            "fast_model": "gemini-2.5-flash",
            "strong_model": "gemini-2.5-pro",
        },
    }
    section = ""
    for raw in text.replace("\r\n", "\n").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            defaults.setdefault(section, {})
            continue
        if "=" in line and section:
            k, v = line.split("=", 1)
            defaults[section][k.strip()] = v.strip().strip('"').strip("'")
    return defaults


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

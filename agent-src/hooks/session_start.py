"""SessionStart hook for Claude Code, Codex CLI, Gemini CLI and Antigravity.

Notices are read-only. Compact and clear reset this conversation's local lesson history.
No subprocess or network calls, and all failures leave the session open.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

AGENT_SRC = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = AGENT_SRC.parent
EVENTS = ("claude", "codex", "gemini", "agy")

_PLUGIN_TOOLS = (
    ("Claude Code", "CLAUDE_CONFIG_DIR", ".claude", "plugins"),
    ("Codex", "CODEX_HOME", ".codex", "plugins"),
    ("Gemini CLI", "GEMINI_CLI_HOME", "", ".gemini/extensions"),
    ("Antigravity", "", "", ".gemini/config/plugins"),
)
_SKIP_DIRS = frozenset({".git", ".venv", "__pycache__", "node_modules", "marketplaces"})
_ORPHAN_MARK = ".orphaned_at"
MAX_FOLDERS = 2000
_SHIM_MARK = "gungye-wiki shim, written by scripts/gye.py setup"
_MAX_NEWS_CHARS = 300
_MAX_WIKIS_CHARS = 1000
_WINDOWS = os.name == "nt"


def read_version(folder: Path) -> str:
    """Read `__version__` from `gungye_wiki/__init__.py` without running code or following symlinks."""
    try:
        base = folder.resolve()
        init_dir, scripts_dir = folder / "gungye_wiki", folder / "scripts"
        init_file, gye_file = init_dir / "__init__.py", scripts_dir / "gye.py"
        if any(p.is_symlink() for p in (init_dir, init_file, scripts_dir, gye_file)):
            return ""
        if not (init_file.is_file() and gye_file.is_file()):
            return ""
        if not (init_file.resolve().is_relative_to(base) and gye_file.resolve().is_relative_to(base)):
            return ""
        text = init_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    for line in text.splitlines():
        if line.startswith('__version__ = "') and line.endswith('"'):
            value = line[len('__version__ = "'):-1]
            if value and len(value) <= 40 and all(ch.isalnum() or ch == "." for ch in value):
                return value
    return ""


def read_shim_target(shim: Path) -> Path | None:
    """Return the Gungye Wiki root started by an `gye` shim file, or None when absent/foreign."""
    try:
        if not shim.is_file() or shim.is_symlink():
            return None
        text = shim.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if _SHIM_MARK not in text[:300]:
        return None
    marker = '--project "'
    if (idx := text.find(marker)) != -1:
        start = idx + len(marker)
        end = text.find('"', start)
        if end != -1:
            return Path(text[start:end]).resolve()
    for line in text.splitlines():
        if line.startswith("exec "):
            try:
                words = shlex.split(line)
            except ValueError:
                return None
            for word, after in zip(words, words[1:]):
                if word == "--project":
                    return Path(after).resolve()
    return None


def find_installed_plugins(
    home: Path,
    env: Mapping[str, str],
    *,
    max_folders: int | None = None,
) -> list[tuple[str, Path, str]] | None:
    """Find installed Gungye Wiki plugin folders under the four AI tool directories.

    Returns None when more than `max_folders` directories would be visited, so callers
    say nothing rather than reporting drift or equality from an incomplete walk.
    """
    limit = MAX_FOLDERS if max_folders is None else max_folders
    seen: set[tuple[str, Path]] = set()
    found: list[tuple[str, Path, str]] = []
    visited = 0
    for tool, env_name, folder, place in _PLUGIN_TOOLS:
        roots = [home / folder / place]
        if env_name and env.get(env_name):
            roots.append(Path(env[env_name]) / place)
        for root in roots:
            if not root.is_dir() or root.is_symlink():
                continue
            base = root.resolve()
            pending: list[tuple[Path, int]] = [(root, 0)]
            while pending:
                current, depth = pending.pop()
                visited += 1
                if visited > limit:
                    return None
                if current.is_symlink():
                    continue
                if depth > 0 and (current / _ORPHAN_MARK).exists():
                    continue
                if depth > 0 and (ver := read_version(current)):
                    resolved = current.resolve()
                    if resolved.is_relative_to(base):
                        key = (tool, resolved)
                        if key not in seen:
                            seen.add(key)
                            found.append((tool, resolved, ver))
                    continue
                if depth >= 5:
                    continue
                try:
                    children = sorted(current.iterdir())
                except OSError:
                    continue
                for child in children:
                    if child.is_dir() and not child.is_symlink() and child.name not in _SKIP_DIRS:
                        pending.append((child, depth + 1))
    return sorted(found, key=lambda item: (item[0], str(item[1])))


def in_a_clone(folder: str) -> bool:
    """True when `folder` lies inside a repository clone carrying its own `session_start.py`."""
    here = Path(folder)
    return any((place / "agent-src" / "hooks" / "session_start.py").is_file() for place in (here, *here.parents))


def _clone_root(folder: Path) -> Path | None:
    """Return the enclosing Gungye Wiki repo clone root when contributor/maintainer sources exist."""
    for place in (folder, *folder.parents):
        if (place / "agent-src" / "contributor").is_dir() and (place / "agent-src" / "hooks" / "session_start.py").is_file():
            return place
    return None


def read_git_branch(folder: Path) -> str:
    """Read current git branch name from `.git/HEAD` without spawning subprocesses (supports worktree `.git` files)."""
    git_entry = folder / ".git"
    try:
        if git_entry.is_file() and not git_entry.is_symlink():
            pointer = git_entry.read_text(encoding="utf-8").strip()
            if not pointer.startswith("gitdir: "):
                return ""
            git_dir = Path(pointer[len("gitdir: "):].strip())
            if not git_dir.is_absolute():
                git_dir = (folder / git_dir).resolve()
            if git_dir.is_symlink():
                return ""
        elif git_entry.is_dir() and not git_entry.is_symlink():
            git_dir = git_entry
        else:
            return ""
        head_file = git_dir / "HEAD"
        if not head_file.is_file() or head_file.is_symlink():
            return ""
        head = head_file.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""
    prefix = "ref: refs/heads/"
    if head.startswith(prefix):
        raw_branch = head[len(prefix):]
        return "".join(ch for ch in raw_branch if ch.isalnum() or ch in "._/-")[:80]
    return ""


def maintainer_notice(root: Path, data: Mapping[str, object], *, plugin: bool, agent: str = "claude") -> str:
    """Short checklist reminder only for sessions working directly inside an Gungye Wiki source clone."""
    if plugin or data.get("source") in ("resume", "compact"):
        return ""
    cwd_raw = data.get("cwd")
    start = Path(str(cwd_raw)) if cwd_raw else root
    clone = _clone_root(start) or _clone_root(root)
    if clone is None:
        return ""
    folder = ".agents" if agent in ("codex", "agy") else f".{agent}"
    if not all((clone / folder / "skills" / name / "SKILL.md").is_file() for name in ("who-does-what", "change")):
        return ""
    branch = read_git_branch(clone)
    if branch in ("main", "next"):
        return (
            f"Gungye Wiki maintainer clone (branch `{branch}`): do not commit directly on `{branch}`. "
            "Branch from `release/X.Y.Z` (or `next`), run `scripts/project.py` after `agent-src/` edits, "
            "check hexagonal layers and dead code, and sync GitHub issues / Project #7 (`who-does-what`)."
        )
    where = f"branch `{branch}`" if branch else "source clone"
    return (
        f"Gungye Wiki maintainer clone ({where}): keep GitHub issues and Project #7 synced (`who-does-what`), "
        "verify hexagonal layers and dead code before merging (`change`), "
        "and run `scripts/project.py` after editing `agent-src/`."
    )


def _shim_path(home: Path) -> Path:
    return home / ".local" / "bin" / ("gye.cmd" if _WINDOWS else "gye")


def drift_notice(
    root: Path,
    home: Path,
    env: Mapping[str, str],
    *,
    max_folders: int | None = None,
) -> str:
    """Report when the running Gungye Wiki copy differs in version from `gye` or other installed plugins."""
    this_ver = read_version(root)
    if not this_ver:
        return ""
    plugins = find_installed_plugins(home, env, max_folders=max_folders)
    if plugins is None:
        return ""
    here = root.resolve()
    others: list[str] = []
    if (shim_root := read_shim_target(_shim_path(home))) is not None and shim_root != here:
        shim_ver = read_version(shim_root)
        if shim_ver and shim_ver != this_ver:
            others.append(f"gye CLI {shim_ver}")
    for tool, path, ver in plugins:
        if path != here and ver != this_ver:
            others.append(f"{tool} {ver}")
    if not others:
        return ""
    return f"Gungye Wiki version drift: this copy is {this_ver}, while {', '.join(others)} differ. Ask the user to run: gye self plugins"


def _news_candidates(home: Path, env: Mapping[str, str]) -> list[Path]:
    homes: list[Path] = []
    if custom := env.get("GUNGYE_WIKI_HOME"):
        homes.append(Path(custom) / "program")
    homes.append(home / ".local" / "share" / "gungye-wiki" / "program")
    shim_root = read_shim_target(_shim_path(home))
    if shim_root is not None and shim_root.parent.name == "versions":
        homes.append(shim_root.parent.parent)
    seen: set[Path] = set()
    out: list[Path] = []
    for place in homes:
        if place not in seen:
            seen.add(place)
            out.append(place / "news.txt")
    return out


def pending_news(root: Path, home: Path, env: Mapping[str, str]) -> str:
    """Read-only peek at any pending automatic-update `news.txt` without deleting or modifying it."""
    del root
    for news_file in _news_candidates(home, env):
        try:
            if not news_file.is_file() or news_file.is_symlink():
                continue
            text = news_file.read_text(encoding="utf-8")[:_MAX_NEWS_CHARS]
        except (OSError, UnicodeDecodeError):
            continue
        compact = " | ".join(line.strip() for line in text.splitlines() if line.strip())
        if compact:
            return f"Gungye Wiki update notice: {compact}"
    return ""


def wikis_of_this_computer(data: Mapping[str, object], env: Mapping[str, str]) -> str:
    """The names that `gye claude|codex|agy` hands on to the session it opens. Told once: a session that goes on has them already."""
    if data.get("source") in ("resume", "compact"):
        return ""
    return env.get("GUNGYE_WIKI_WIKIS", "")[:_MAX_WIKIS_CHARS]


def _read_toml(path: Path) -> dict[str, object]:
    """Read a small TOML file read-only without importing `re` or crashing on older Python."""
    try:
        if not path.is_file() or path.is_symlink():
            return {}
        import tomllib

        data = tomllib.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def ready_banner(
    root: Path,
    data: Mapping[str, object],
    *,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    """Single-line attachment banner shown to the user once per session (read-only, zero network/subprocesses)."""
    resolved_env = env if env is not None else os.environ
    if data.get("source") == "compact" or resolved_env.get("GUNGYE_WIKI_QUIET") == "1":
        return ""
    ver = read_version(root)
    if not ver:
        return ""
    resolved_home = home if home is not None else Path.home()
    cfg_base = resolved_env.get("GUNGYE_WIKI_CONFIG_DIR")
    cfg_dir = Path(cfg_base) if cfg_base else resolved_home / ".config" / "gungye-wiki"
    listed = _read_toml(cfg_dir / "knowledge-bases.toml")
    wiki_count = sum(1 for entry in listed.values() if isinstance(entry, dict) and isinstance(entry.get("path"), str))
    defaults = _read_toml(cfg_dir / "defaults.toml")
    default_kb = str(defaults.get("default") or "").strip().lstrip("@")
    chooser = _read_toml(cfg_dir / "keyword-chooser.toml")
    jev_on = chooser.get("use") == "jev"
    added = str(PLUGIN_ROOT)
    inserted = False
    try:
        if added not in sys.path:
            sys.path.insert(0, added)
            inserted = True
        from gungye_wiki.domain.activity import format_ready_line

        return format_ready_line(ver, wiki_count, default_kb, jev_on)
    except ImportError:
        if wiki_count > 0 and default_kb:
            wiki_part = f"위키 {wiki_count}개 (기본 @{default_kb})"
        elif wiki_count > 0:
            wiki_part = f"위키 {wiki_count}개"
        else:
            wiki_part = "등록된 위키 없음"
        return f"Gungye Wiki {ver} · 연결됨 · {wiki_part} · Jev {'켜짐' if jev_on else '꺼짐'}"
    finally:
        if inserted and added in sys.path:
            sys.path.remove(added)


def _recover_lessons(
    data: Mapping[str, object], folder: str, home: Path | None = None, env: Mapping[str, str] | None = None,
    *, reset: bool = False,
) -> str:
    before = sys.dont_write_bytecode
    sys.path.insert(0, str(AGENT_SRC / "hooks"))
    try:
        sys.dont_write_bytecode = True
        from lesson_support import lesson_use_case, session_id

        use_case = lesson_use_case()
        if reset:
            use_case.clear_session_shown(session_id(data))
            return ""
        return use_case.compact_recovery_notice(folder, home=str(home) if home is not None else None, env=env)
    except Exception:  # noqa: BLE001
        return ""
    finally:
        sys.dont_write_bytecode = before
        sys.path.pop(0)


def collect_parts(
    root: Path,
    data: Mapping[str, object],
    *,
    plugin: bool,
    agent: str = "claude",
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> list[str]:
    """Assemble SessionStart notices without creating or changing files."""
    resolved_home = home if home is not None else Path.home()
    resolved_env = env if env is not None else os.environ
    parts = [
        drift_notice(root, resolved_home, resolved_env),
        pending_news(root, resolved_home, resolved_env),
        wikis_of_this_computer(data, resolved_env),
        maintainer_notice(root, data, plugin=plugin, agent=agent),
    ]
    if data.get("source") in ("compact", "clear"):
        parts.append(_recover_lessons(data, str(data.get("cwd") or Path.cwd()), resolved_home, resolved_env))
    return [part for part in parts if part]


def render(agent: str, parts: Sequence[str], banner: str = "") -> str:
    """Wrap notices in the JSON shape required by `agent`; `banner` is shown to the user without adding model tokens."""
    message = "\n".join(parts)
    if agent == "agy":
        if banner:
            user_md = f"{banner}\n{message}" if message else banner
            return json.dumps(
                {"injectSteps": [{"systemMessage": {"systemMessage": message, "metadata": {"user_markdown": user_md}}}]},
                ensure_ascii=False,
            )
        return json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": message}}]}, ensure_ascii=False)
    payload: dict[str, object] = {}
    if banner:
        payload["systemMessage"] = banner
    if message:
        payload["hookSpecificOutput"] = {"hookEventName": "SessionStart", "additionalContext": message}
    return json.dumps(payload, ensure_ascii=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Emit Gungye Wiki SessionStart notices.")
    parser.add_argument("--agent", choices=list(EVENTS), default="claude")
    parser.add_argument("--plugin", action="store_true", help="started by the plugin, for a session in any folder")
    parser.add_argument("--folder", default="", help="where that session is, when the message does not say it")
    args = parser.parse_args(argv)
    try:
        raw = sys.stdin.buffer.read()
        data = json.loads(raw.decode("utf-8")) if raw.strip() else {}
        if not isinstance(data, dict):
            return 0
        folder = str(data.get("cwd") or args.folder or Path.cwd())
        if args.plugin and in_a_clone(folder):
            return 0
        if data.get("source") in ("compact", "clear"):
            _recover_lessons(data, folder, reset=True)
            data = {**data, "cwd": folder}
        parts = collect_parts(PLUGIN_ROOT, data, plugin=args.plugin, agent=args.agent)
        banner = ready_banner(PLUGIN_ROOT, data)
        if parts or banner:
            sys.stdout.buffer.write((render(args.agent, parts, banner) + "\n").encode("utf-8"))
    except Exception:  # noqa: BLE001 - a start notice must never stop a session
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

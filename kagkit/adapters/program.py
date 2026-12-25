"""Which AnchorWiki this is: several copies of different versions can lie on one computer."""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

from kagkit import __version__
from kagkit.domain.shell_words import quoted

# Where the programs keep what they installed: the variable that moves their folder, that folder in the home folder
# (GEMINI_CLI_HOME stands for the home folder itself), and the place in it.
_PLUGINS = (
    ("CLAUDE_CONFIG_DIR", ".claude", "plugins"), ("CODEX_HOME", ".codex", "plugins"),
    ("GEMINI_CLI_HOME", "", ".gemini/extensions"), ("", "", ".gemini/config/plugins"),
)
_PLUGIN_TOOLS = (
    ("Claude Code", "CLAUDE_CONFIG_DIR", ".claude", "plugins"),
    ("Codex", "CODEX_HOME", ".codex", "plugins"),
    ("Gemini CLI", "GEMINI_CLI_HOME", "", ".gemini/extensions"),
    ("Antigravity", "", "", ".gemini/config/plugins"),
)
_SKIP_PLUGIN_DIRS = frozenset({".git", ".venv", "__pycache__", "node_modules", "marketplaces"})
_CLONE_SCRIPT = re.compile(r"\buv run (?:--extra (?:map|ddl) )*scripts/([a-z][a-z_]*)\.py\b")
_PLACE_HINT = re.compile(r"(?<![/\w])answer\.py --place\b")

SHIM_MARK = "anchorwiki shim, written by scripts/anc.py setup"
SHIM_IS_SAFE = "looks for uv in full folders of PATH only"  # a start file without this line may start a `uv` of the open folder


def kind_of(root: Path) -> str:
    root = root.resolve()
    places = [Path.home() / folder / place for _, folder, place in _PLUGINS]
    places += [Path(os.environ[name]) / place for name, _, place in _PLUGINS if os.environ.get(name)]
    if any(root.is_relative_to(place.resolve()) for place in places):
        return "plugin"
    return "clone" if (root / ".git").exists() else "copy"


def starter(root: Path) -> str:
    """What starts the program from any folder. Never `uv run` without `--project`: it starts the Python of a `.venv`
    that lies in the folder of whoever pastes the line, and that one may be a stranger's."""
    windows = os.name == "nt"
    return f"{'&' if windows else 'sh'} {quoted(str(root / 'scripts' / ('anc.cmd' if windows else 'anc')), windows)}"


def as_commands_for(root: Path, text: str) -> str:
    """Rewrites clone-only `uv run scripts/<name>.py` and `answer.py --place` hints to `anc <name>` outside a clone."""
    if kind_of(root) == "clone":
        return text
    return _PLACE_HINT.sub("anc answer --place", _CLONE_SCRIPT.sub(r"anc \1", text))


def installed_plugins() -> list[tuple[str, Path, str]]:
    """Installed AnchorWiki plugin folders on this computer: `(tool, resolved_dir, version)`."""
    seen: set[tuple[str, Path]] = set()
    found: list[tuple[str, Path, str]] = []
    for tool, env_name, folder, place in _PLUGIN_TOOLS:
        roots = [Path.home() / folder / place]
        if env_name and os.environ.get(env_name):
            roots.append(Path(os.environ[env_name]) / place)
        for root in roots:
            if not root.is_dir():
                continue
            pending: list[tuple[Path, int]] = [(root, 0)]
            while pending:
                current, depth = pending.pop()
                if current.is_symlink():
                    continue
                if depth > 0 and (ver := version_in(current)):
                    resolved = current.resolve()
                    if not resolved.is_relative_to(root.resolve()):
                        continue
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
                    if child.is_dir() and not child.is_symlink() and child.name not in _SKIP_PLUGIN_DIRS:
                        pending.append((child, depth + 1))
    return sorted(found, key=lambda item: (item[0], str(item[1])))


def program_line(root: Path) -> str:
    kind = kind_of(root)
    return f"AnchorWiki {__version__} ({f'copy at {root.resolve()}' if kind == 'copy' else kind})"


def version_in(root: Path) -> str:
    """The version of the AnchorWiki in a folder, read and not run; "" when there is none."""
    try:
        base = root.resolve()
        init_dir, scripts_dir = root / "kagkit", root / "scripts"
        init_file, anc_file = init_dir / "__init__.py", scripts_dir / "anc.py"
        if any(p.is_symlink() for p in (init_dir, init_file, scripts_dir, anc_file)):
            return ""
        if not (init_file.is_file() and anc_file.is_file()):
            return ""
        if not (init_file.resolve().is_relative_to(base) and anc_file.resolve().is_relative_to(base)):
            return ""
        text = init_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    found = re.search(r'^__version__ = "([0-9A-Za-z.]{1,40})"$', text, re.MULTILINE)
    return found[1] if found else ""


def shim_is_safe(path: Path) -> bool:
    try:
        return SHIM_IS_SAFE in path.read_text(encoding="utf-8")[:300]
    except (OSError, UnicodeDecodeError):
        return False


def shim_target(path: Path) -> str | None:
    """The folder that a file written by `anc setup` starts; "" when it names none, None when it is no file of ours."""
    try:
        text = "" if path.is_symlink() else path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if SHIM_MARK not in text[:300]:
        return None
    if windows := re.search(r'--project "([^"]+)"', text):
        return windows[1]
    try:
        words = next((shlex.split(line) for line in text.splitlines() if line.startswith("exec ")), [])
    except ValueError:
        return ""
    return next((after for word, after in zip(words, words[1:]) if word == "--project"), "")

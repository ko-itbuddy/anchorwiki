"""Which AnchorWiki this is: several copies of different versions can lie on one computer."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from kagkit import __version__

# Where the programs keep what they installed, below the home folder.
_PLUGINS = ((".claude", "plugins"), (".codex", "plugins"), (".gemini", "extensions"), (".gemini", "config", "plugins"))


SHIM_MARK = "anchorwiki shim, written by scripts/anc.py setup"
_NEEDS = "AnchorWiki needs Python 3.11 or newer, or uv (https://docs.astral.sh/uv/)."


def kind_of(root: Path) -> str:
    root = root.resolve()
    home = Path.home().resolve()
    if any(root.is_relative_to(home.joinpath(*place)) for place in _PLUGINS):
        return "plugin"
    return "clone" if (root / ".git").exists() else "copy"


def program_line(root: Path) -> str:
    kind = kind_of(root)
    return f"AnchorWiki {__version__} ({f'copy at {root.resolve()}' if kind == 'copy' else kind})"


def python_too_old(version: tuple[int, ...]) -> str:
    """What to say to an older Python, "" for one that will do."""
    return "" if version >= (3, 11) else f"{_NEEDS} Found: Python {'.'.join(map(str, version[:3]))}."


def version_in(root: Path) -> str:
    """The version of the AnchorWiki in a folder, read and not run; "" when there is none."""
    try:
        text = (root / "kagkit" / "__init__.py").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    found = re.search(r'^__version__ = "([0-9A-Za-z.]{1,40})"$', text, re.MULTILINE)
    return found[1] if found and (root / "scripts" / "anc.py").is_file() else ""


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

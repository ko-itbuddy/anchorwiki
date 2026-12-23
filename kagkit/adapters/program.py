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


SHIM_MARK = "anchorwiki shim, written by scripts/anc.py setup"
SHIM_IS_SAFE = "looks for uv in full folders of PATH only"  # not in the files that 0.2.x wrote
_NEEDS = "AnchorWiki needs Python 3.11 or newer, or uv (https://docs.astral.sh/uv/)."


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

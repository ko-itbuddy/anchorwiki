"""The rules that a tool finds in ~/gungye-wiki: written by the program and kept at its version until the user changes them."""

from __future__ import annotations

import hashlib
from pathlib import Path

from gungye_wiki import __version__
from gungye_wiki.adapters.peers import replace_file
from gungye_wiki.adapters.system.any_link import is_link

NAMES = ("CLAUDE.md", "AGENTS.md")  # Claude Code reads the first, Codex and Antigravity the second
_MARK = "<!-- Gungye Wiki "


def keep_rules(folder: Path, rules: str) -> list[Path]:
    """Puts the rules into each of the files that is not there or still is as the program wrote it.
    Returns those that are the user's own, which stay as they are."""
    body = f"\n{rules.rstrip()}\n"
    new = f"{_MARK}{__version__} {_sum(body)} written by the program: change the text and the file is yours, it is written no more -->\n{body}"
    theirs = []
    for file in (folder / name for name in NAMES):
        if is_link(file) or file.exists() and not _as_written(file):
            theirs.append(file)
        elif not file.exists() or file.read_text(encoding="utf-8") != new:
            replace_file(file, new, mode=0o644)
    return theirs


def _as_written(file: Path) -> bool:
    try:
        head, _, body = file.read_text(encoding="utf-8").partition("\n")
    except (OSError, UnicodeDecodeError):
        return False
    return head.startswith(_MARK) and head[len(_MARK):].split()[1:2] == [_sum(body)]


def _sum(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()

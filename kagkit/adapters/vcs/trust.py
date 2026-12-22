"""What the user of this machine accepted about a folder that may come from someone else.

One line `<sha256> <folder>` for each acceptance, in a file of the user's own, never in a KB or a
source. The hash covers the folder and what was found there. So a folder put in its place later,
or another setting in the same folder, is asked about again.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Iterable
from pathlib import Path


def settings_dir() -> Path:
    base = os.environ.get("KAG_CONFIG_DIR")
    return Path(base) if base else Path.home() / ".config" / "anchorwiki"


def trust_file() -> Path:
    return settings_dir() / "trusted-folders.txt"


def shown(text: object, limit: int = 120) -> str:
    """Foreign text for a message: one line, nothing a terminal acts on."""
    return "".join(c if c.isprintable() else "\N{REPLACEMENT CHARACTER}" for c in str(text))[:limit]


def _line(folder: Path, facts: Iterable[str]) -> str:
    said = json.dumps([str(folder), *sorted(set(facts))])
    return f"{hashlib.sha256(said.encode('utf-8', 'surrogatepass')).hexdigest()} {folder}"


def _nameable(folder: Path) -> bool:
    return str(folder).isprintable() and str(folder) == str(folder).strip()


def _only_mine(path: Path) -> bool:
    if not hasattr(os, "getuid"):
        return True
    info = path.stat()
    return info.st_uid == os.getuid() and not stat.S_IMODE(info.st_mode) & 0o022


def is_trusted(folder: Path, facts: Iterable[str]) -> bool:
    file = trust_file()
    try:
        if not (_nameable(folder) and _only_mine(file) and _only_mine(file.parent)):
            return False  # others can write to the list, so it does not say what the user accepted
        lines = file.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    return _line(folder, facts) in (line.strip() for line in lines)


def how_to_trust(folder: Path, facts: Iterable[str]) -> str:
    """The exact line to add. A name that cannot be shown truly is never offered."""
    if not _nameable(folder):
        return "The name of this folder has characters that cannot be shown, so it cannot be accepted: rename it first"
    return f"To accept it, add this line to {trust_file()} yourself:\n  {_line(folder, facts)}"


def remember(folder: Path, facts: Iterable[str]) -> None:
    """Only for what the user has just named in a command of their own (`add_source.py`)."""
    if is_trusted(folder, facts) or not _nameable(folder):
        return
    file = trust_file()
    file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with os.fdopen(os.open(file, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a", encoding="utf-8") as out:
        out.write(_line(folder, facts) + "\n")


def _own_area(kb_dir: Path) -> list[Path]:
    """The repository of the KB and the folder that holds the KB: what one gets together with it."""
    repo = next((d for d in (kb_dir, *kb_dir.parents) if (d / ".git").exists()), kb_dir)
    home = Path.home().resolve()
    # A KB right in the home folder does not open all of it.
    return [d for d in (kb_dir, repo, kb_dir.parent) if d == kb_dir or not home.is_relative_to(d)]


def outside_fact(kb_dir: Path) -> list[str]:
    return [f"read for {kb_dir}"]


def may_read(kb_dir: Path, place: Path) -> bool:
    """Whether a KB may name this place of the machine as a source or a pack."""
    kb_dir, place = kb_dir.resolve(), place.resolve()
    return any(place.is_relative_to(d) for d in _own_area(kb_dir)) or is_trusted(place, outside_fact(kb_dir))

"""The mark in the folder that a wiki was moved out of: where it lies now, so that nobody goes on with the old folder unseen.

It lies in `.state`, which belongs to one computer and is left out of git: the place is true on this computer alone. The other files of
the folder stay as they are. A folder that is marked can be asked; a write is refused (`state_lock`)."""

from __future__ import annotations

import os
from pathlib import Path

from gungye_wiki.adapters.system.any_link import is_link

MARK = ".state/moved-to"


class MovedAway(ValueError):
    """A write into a folder that the wiki was moved out of."""


def mark_of(kb_dir: Path) -> Path:
    return kb_dir / MARK


def moved_to(kb_dir: Path) -> Path | None:
    """Where the wiki lies now. None without a mark, and where the mark names this folder: the wiki was put back here by hand."""
    mark = mark_of(kb_dir)
    if is_link(mark) or is_link(mark.parent):
        return None
    try:
        said = mark.read_text(encoding="utf-8").strip()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise MovedAway(f"{mark} cannot be read, and it says where this wiki was moved to: {exc}") from exc
    new = Path(said)
    if not new.is_absolute():
        raise MovedAway(f"{mark} names no folder; it says where this wiki was moved to")
    return None if new == kb_dir.resolve() else new


def put_mark(kb_dir: Path, new: Path) -> Path:
    """The caller has made sure that git leaves `.state` out."""
    mark = mark_of(kb_dir)
    if is_link(mark.parent) or is_link(mark):
        raise ValueError(f"{mark.parent} is a link or holds one")
    mark.parent.mkdir(exist_ok=True)
    half = mark.with_name(f"{mark.name}.{os.getpid()}.tmp")
    try:
        half.write_text(f"{new}\n", encoding="utf-8", newline="\n")
        os.replace(half, mark)
    finally:
        half.unlink(missing_ok=True)
    return mark


def take_mark(kb_dir: Path) -> bool:
    """Whether there was one."""
    mark = mark_of(kb_dir)
    if is_link(mark.parent):
        raise ValueError(f"{mark.parent} is a link")
    try:
        mark.unlink()
    except FileNotFoundError:
        return False
    return True


def refuse_moved(kb_dir: Path) -> None:
    if new := moved_to(kb_dir):
        raise MovedAway(f"this wiki was moved to {new}, and {kb_dir} is its old folder; nothing was changed")

"""Where a submodule lies, told from the files alone: no git is started here."""

from __future__ import annotations

from pathlib import Path

_GITLINK = "160000 "  # the mode under which a tree keeps the commit of another repository


def placed_in(folder: Path) -> tuple[Path, Path] | None:
    """(outer checkout, submodule checkout) when `folder` lies in a submodule, whose git folder the outer
    repository keeps in its own `modules`."""
    try:
        top = _checkout(folder.resolve())
        outer = _checkout(top.parent) if top else None
        if top is None or outer is None:
            return None
        own, around = _git_folder(top), _git_folder(outer)
    except (OSError, UnicodeDecodeError):
        return None
    if own is None or around is None or not own.is_relative_to(around / "modules"):
        return None
    return outer, top


def _checkout(folder: Path) -> Path | None:
    return next((place for place in (folder, *folder.parents) if (place / ".git").exists()), None)


def _git_folder(top: Path) -> Path | None:
    entry = top / ".git"
    if entry.is_dir():
        return entry.resolve()
    first, _, named = entry.read_text(encoding="utf-8").rstrip("\r\n").partition(" ")
    return (top / named).resolve() if first == "gitdir:" else None


def pins(listing: str) -> dict[str, str]:
    """Path -> pinned commit, of the submodules that `git ls-tree -z` lists."""
    entries = (entry.partition("\t") for entry in listing.split("\0") if entry.startswith(_GITLINK))
    return {path: told.split(" ")[2] for told, _, path in entries}

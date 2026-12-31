"""Whether a wiki may rest on a folder of this computer: what is cleared away could not be opened later."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from gungye_wiki.adapters.system.passing_places import COPY, KEPT_BY_A_TOOL, TEMPORARY, is_temporary, lies_within, passing_place
from gungye_wiki.adapters.vcs.push_hook import checkout_of
from gungye_wiki.adapters.vcs.trust import shown

_WHAT = {
    TEMPORARY: "a folder for temporary files",
    COPY: "a working copy that {tool} made",
    KEPT_BY_A_TOOL: "a folder where {tool} keeps conversations and what belongs to them",
}


@dataclass(frozen=True)
class NotLasting:
    why: str  # one line, with what to use instead
    main: Path | None  # the same folder in the main clone, where the folder lies in a git worktree and that one stays


def _in_main_clone(folder: Path) -> Path | None:
    """Found without git. None for a folder that is in no worktree, or whose main clone goes away too."""
    top, shared = checkout_of(folder if folder.is_dir() else folder.parent) or (folder, folder)
    if shared.name != ".git" or shared.parent == top or not folder.is_relative_to(top):
        return None
    there = shared.parent / folder.relative_to(top)
    return there if there.exists() and passing_place(there) is None else None


def not_lasting(folder: Path, wiki: Path) -> NotLasting | None:
    """None where the folder may be registered. A wiki that goes away together with the folder loses nothing by it, and a wiki among
    temporary files, for tests and practice, may rest on them and on a working copy."""
    folder = folder.resolve()
    place = passing_place(folder)
    if place is None or lies_within(wiki, place.root) or place.kind != KEPT_BY_A_TOOL and is_temporary(wiki):
        return None
    main = _in_main_clone(folder)
    instead = f"register the folder of the main clone, {shown(main, 1000)}" if main else "register a folder that stays, such as a clone below your home folder"
    why = f"{shown(folder, 1000)} lies in {_WHAT[place.kind].format(tool=place.tool)}, which is cleared away, so what rests on it could not be opened later; {instead}"
    return NotLasting(why, main)

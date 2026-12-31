"""Names in a commit that this computer cannot hold as files, so that nobody takes them for deleted or reads another file for them.

Windows forbids some names. A disk that takes large and small letters, or the two spellings of an accent or of Korean, for the same
keeps only one of two such names.
"""

from __future__ import annotations

import os
import sys
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path, PureWindowsPath

from gungye_wiki.adapters.system.kind import windows_or_here
from gungye_wiki.domain.not_seen import NAME_NOT_HELD

_NOT_HELD: dict[Path, frozenset[str]] = {}  # a folder with the files of a commit -> the names that are missing there


def forbids_names(windows: bool | None = None) -> bool:
    """Whether this system refuses some names that git holds: those of `windows_forbids`."""
    return windows_or_here(windows)


def windows_forbids(name: str) -> bool:
    """`name` as git writes it, with `/` between folders."""
    return any(
        part.endswith((" ", ".")) or any(sign in '<>:"|?*\\' or sign < " " for sign in part) or PureWindowsPath(part).is_reserved()
        for part in name.split("/")
    )


def one_name(part: str) -> str:
    """A part of a path as this computer tells one name from another: macOS and Windows take no account of capitals."""
    part = unicodedata.normalize("NFC", part)
    return part.casefold() if sys.platform in ("darwin", "win32") else part


def folds(tree: Path) -> bool:
    """Whether this disk takes large and small letters for the same."""
    return (tree / ".GIT").exists()  # git made `.git`


def not_kept(tree: Path, names: Iterable[str], committed: Callable[[str], str]) -> set[str]:
    """Those of the names of a commit that share their place on this disk with another one and lost it. `committed` gives a text."""
    alike: dict[str, list[str]] = defaultdict(list)
    for name in names:
        alike[unicodedata.normalize("NFC", name).casefold()].append(name)
    lost: set[str] = set()
    for group in alike.values():
        if len(group) > 1:
            lost |= {name for name in group if not _holds(tree / name, committed(name))}
    return lost


def _holds(file: Path, text: str) -> bool:
    if file.name not in os.listdir(file.parent):
        return False
    return file.read_bytes().decode("utf-8", "replace").replace("\r\n", "\n") == text


def note(tree: Path, names: Iterable[str]) -> None:
    if found := frozenset(names):
        _NOT_HELD[tree.resolve()] = found


def forget(tree: Path) -> None:
    _NOT_HELD.pop(tree.resolve(), None)


def missing_below(folder: Path) -> list[str]:
    """The names below this folder, as seen from it."""
    found = []
    for tree, names in list(_NOT_HELD.items()):
        if folder.is_relative_to(tree):
            start = "".join(f"{part}/" for part in folder.relative_to(tree).parts)
            found += [name.removeprefix(start) for name in names if name.startswith(start)]
    return found


def refuse(path: Path) -> None:
    """OSError for a file that is not there although its commit holds it: what opens under its name is another one."""
    for tree, names in list(_NOT_HELD.items()):
        if path.is_relative_to(tree) and path.relative_to(tree).as_posix() in names:
            raise OSError(NAME_NOT_HELD)

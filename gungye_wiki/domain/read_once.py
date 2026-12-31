"""One thing is in a wiki once: whether two sources read the same files.

A place is (space, parts): the space "" is the folders of this computer, another one is a repository, under its address or under
the git folder that its clone and worktrees share. A folder or file has one place in each space that names it."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from gungye_wiki.domain.path_pattern import path_matches

Places = tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class Reading:
    """What one source reads."""

    name: str
    kind: str
    location: str
    places: Places
    globs: tuple[str, ...]  # the files that its kind takes; none: all
    files: tuple[str, ...] | None  # those it takes, below its folder; None: they cannot be listed now
    one_file: bool = False  # the source is a file, and its places are those of the file
    one_name: Callable[[str], str] = str  # how a part of a path is written in `places`


@dataclass(frozen=True)
class Shared:
    """`files`: how many of the newer source the older one reads too; 0 when neither has one now."""

    older: str
    newer: str
    files: int
    example: str


def takes(path: str, globs: Sequence[str]) -> bool:
    return not globs or any(path_matches(path, glob) for glob in globs)


def same_files(one: Reading, other: Reading) -> bool:
    """Whether their kinds can take a file in common: code and documents of one folder stand beside each other."""
    return not one.globs or not other.globs or bool(set(one.globs) & set(other.globs))


def nests(one: Places, other: Places) -> bool:
    """Whether one of the two is the other or lies in it."""
    return any(a[: len(b)] == b[: len(a)] for space, a in one for there, b in other if space == there)


def same_place(one: Places, other: Places) -> bool:
    return any(place in other for place in one)


def _of_files(reading: Reading) -> dict[tuple[str, tuple[str, ...]], str]:
    """place of a file -> its name in the source."""
    out: dict[tuple[str, tuple[str, ...]], str] = {}
    for name in reading.files or ():
        below = () if reading.one_file else tuple(map(reading.one_name, name.split("/")))
        out |= {(space, (*parts, *below)): name for space, parts in reading.places}
    return out


def shared(older: Reading, newer: Reading) -> Shared | None:
    """None: no file is read by both, and they are not the same folder read the same way."""
    if not nests(older.places, newer.places):
        return None
    there = _of_files(older)
    both = sorted({name for place, name in _of_files(newer).items() if place in there})
    if both:
        return Shared(older.name, newer.name, len(both), both[0])
    same_way = older.globs == newer.globs
    unknown = older.files is None or newer.files is None
    return Shared(older.name, newer.name, 0, "") if same_way and (same_place(older.places, newer.places) or unknown) else None


def doubles(readings: Sequence[Reading]) -> list[Shared]:
    """Each pair of sources that reads something twice, in the order of the names."""
    ordered = sorted(readings, key=lambda reading: reading.name)
    return [found for i, newer in enumerate(ordered) for older in ordered[:i] if (found := shared(older, newer))]

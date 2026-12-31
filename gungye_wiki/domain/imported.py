"""Items and relations that another tool wrote down, as a file brings them, and where the lines they rest on stand today.

A row that came this way says so in the anchor of its evidence, in `revision` behind the branch (domain/read_from.py): the
mark holds when the lines move, no review hangs on it, and every program that reads the format leaves it alone."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.domain.qualified_name import last, last_with_types, types_of, without_types
from gungye_wiki.domain.read_from import branch_in, taken_over_in, with_branch

_MARK = "imported from "
Span = tuple[int, int]  # first and last line


def marked(anchor: Mapping[str, Any], tool: str) -> dict[str, Any]:
    return with_branch(anchor, branch_in(anchor), _MARK + tool)


def unmarked(anchor: Mapping[str, Any]) -> dict[str, Any]:
    """Nobody but the import says that a row was imported."""
    return with_branch(anchor, branch_in(anchor), "") if taken_over_in(anchor).startswith(_MARK) else dict(anchor)


def imported_from(evidence: Iterable[Mapping[str, Any]]) -> str:
    """The tool that a row with this evidence was taken over from; "" for every other row."""
    notes = (taken_over_in(json.loads(item["anchor_json"])) for item in evidence)
    return next((note.removeprefix(_MARK) for note in notes if note.startswith(_MARK)), "")


@dataclass(frozen=True)
class Place:
    """Lines of code as the other tool saw them. Without a file: it named none."""

    repository: str = ""
    file: str = ""
    line: int = 0
    passage: str = ""


@dataclass(frozen=True)
class Review:
    by: str = ""
    on: str = ""
    verdict: str = ""
    reason: str = ""
    saw: str = ""  # the lines that were looked at

    def missing(self) -> list[str]:
        return [name for name in ("by", "on", "verdict", "reason", "saw") if not getattr(self, name).strip()]


@dataclass(frozen=True)
class Item:
    ref: str  # how the relations of the file call it
    kind: str
    name: str
    at: Place
    lines: tuple[int, int]  # its own place in the file
    signature: tuple[str, ...] | None = None
    title: str = ""
    summary: str = ""
    values: Mapping[str, Any] = field(default_factory=dict)
    review: Review | None = None


@dataclass(frozen=True)
class Relation:
    start: str
    kind: str
    end: str
    at: Place
    lines: tuple[int, int]
    review: Review | None = None


@dataclass(frozen=True)
class Names:
    """What the other tool calls it -> what it is called here. A name that is not in it stays as it is."""

    kinds: Mapping[str, str] = field(default_factory=dict)
    relations: Mapping[str, str] = field(default_factory=dict)
    repositories: Mapping[str, str] = field(default_factory=dict)
    values: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ImportFile:
    tool: str
    names: Names
    items: tuple[Item, ...]
    relations: tuple[Relation, ...]


class NotTaken(Exception):
    """Why an item or a relation is not taken over."""


def lines_of(text: str) -> list[str]:
    return text.replace("\r\n", "\n").split("\n")


def passage_lines(passage: str) -> list[str]:
    return lines_of(passage.replace("\r\n", "\n").rstrip("\n"))


def find_lines(lines: Sequence[str], at: Place, owner: str = "", spans: Collection[Span] = ()) -> int:
    """The line on which the passage begins now: where it was, else where alone it stands in the file. `spans`: the lines of the
    function or class `owner` that it is said to show. Lines that neither lie in one nor hold its beginning show something else."""
    wanted = passage_lines(at.passage)
    size = len(wanted)
    found = [first for first in range(1, len(lines) - size + 2) if lines[first - 1] == wanted[0] and list(lines[first - 1:first - 1 + size]) == wanted]
    if not found:
        raise NotTaken(f"its lines are no longer in {at.file}")
    if spans:
        elsewhere, found = found, [
            n for n in found if any(n <= first < n + size or first <= n and n + size - 1 <= last for first, last in spans)]
        if not found:
            raise NotTaken(f"its lines, which begin at line {at.line if at.line in elsewhere else elsewhere[0]}, are no part of {owner}: that is at "
                           + " and at ".join(f"{first} to {last}" for first, last in spans))
    if at.line in found:
        return at.line
    if len(found) > 1:
        raise NotTaken(f"its lines stand {len(found)} times in {at.file}" + (f", none of them at line {at.line}" if at.line else ""))
    return found[0]


def told_apart(item: Item, known: Iterable[str]) -> str:
    """The one name of a file that the item means. `known`: the definitions of its kind in that file; none: no parser reads it."""
    given = types_of(item.name) if item.signature is None else f"({','.join(item.signature)})"
    known = sorted(known)
    if not known:
        if last(item.name) not in item.at.passage:
            raise NotTaken(f"its lines do not name {last(item.name)}")
        return without_types(item.name) + (given or "")
    plain = without_types(item.name)
    fits = [name for name in known if without_types(name) == plain]
    exact = [name for name in fits if types_of(name) == given]
    if given is not None and exact:
        return exact[0]
    if len(fits) == 1 and (given is None or types_of(fits[0]) is None):
        return fits[0]
    if fits:
        raise NotTaken(f"{item.at.file} has {', '.join(last_with_types(name) for name in fits)}; " + (
            "without a signature it cannot be told which" if given is None else "its signature names none of them"))
    near = [name for name in known if last(name) == last(plain)]
    raise NotTaken(f"{item.at.file} defines no {plain}" + (f"; it has {', '.join(near)}" if near else ""))

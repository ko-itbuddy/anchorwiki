"""Port for the history of a KB's own dumps."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator, Protocol


@dataclass(frozen=True)
class DumpLine:
    table: str
    text: str  # the commit of an anchor is left empty: it says nothing about the content
    or_earlier: bool = False  # the line may be older: its file, or its id, begins with this commit


@dataclass(frozen=True)
class DumpChange:
    """What one commit changed in the dumps, compared with its first parent."""

    commit: str
    parents: tuple[str, ...]  # the latest earlier commits that changed the dumps
    at: str  # date of the commit, ISO 8601
    added: list[DumpLine] = field(default_factory=list)
    removed: list[DumpLine] = field(default_factory=list)
    not_needed_later: frozenset[str] = frozenset()  # parents that no later change names


class RecordHistory(Protocol):
    def head(self) -> tuple[str, bool]:
        """The latest commit, and whether the whole history before it can be read.

        RuntimeError when the KB has no history.
        """
        ...

    def continues(self, commit: str) -> bool:
        """Does everything after this commit build on the dumps as they were in it?"""
        ...

    def ever_held(self, table: str, value: str = "") -> bool:
        """Did a commit up to the latest one add or remove a row of this table, or one with this text value?"""
        ...

    def now(self, wanted: dict[str, set[str]]) -> Iterator[DumpLine]:
        """The lines of the dumps as they are now, committed or not, in the form of `changes`."""
        ...

    def changes(self, since: str = "", wanted: dict[str, set[str]] | None = None) -> Iterator[DumpChange]:
        """Every change after the commit `since`, or ever, parents first; the last one leads to the latest commit.

        `wanted` (table -> values of the first column) leaves out the lines of other rows.
        """
        ...

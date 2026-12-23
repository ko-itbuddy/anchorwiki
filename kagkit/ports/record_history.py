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
    def started(self) -> bool:
        """False only when it is sure that there is none: no repository, or one without a commit.

        RuntimeError or OSError when git cannot say.
        """
        ...

    def head(self) -> tuple[str, bool]:
        """The latest commit, and whether the whole history before it can be read.

        RuntimeError when the KB has no history.
        """
        ...

    def uncommitted(self) -> bool:
        """Do the dumps differ from the latest commit? False without a repository."""
        ...

    def now(self) -> Iterator[DumpLine]:
        """The lines of the dumps as they are now, committed or not, in the form of `changes`."""
        ...

    def authors(self, table: str) -> dict[str, str]:
        """Line of this dump file -> who committed it, as git names them. Empty when git cannot say."""
        ...

    def changes(self) -> Iterator[DumpChange]:
        """Every change ever, parents first; the last one leads to the latest commit."""
        ...

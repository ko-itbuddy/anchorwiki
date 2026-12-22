"""Port for the history of a KB's own dumps."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Protocol


@dataclass(frozen=True)
class AddedLine:
    at: str  # author date of the commit, ISO 8601
    or_earlier: bool  # the line may be older: its file, or its id, begins with this commit
    table: str
    text: str


class RecordHistory(Protocol):
    def head(self) -> tuple[str, bool]:
        """The latest commit, and whether the whole history before it can be read.

        RuntimeError when the KB has no history.
        """
        ...

    def continues(self, commit: str) -> bool:
        """Is this commit still part of the history?"""
        ...

    def ever_held(self, table: str, value: str = "") -> bool:
        """Did a commit up to the latest one add or remove a row of this table, or one with this text value?"""
        ...

    def added_lines(self, since: str = "", wanted: dict[str, set[str]] | None = None) -> Iterator[AddedLine]:
        """Every line added after the commit `since`, or ever, parents first. A line that differs from
        an earlier one in nothing but the commit of its anchor is left out.

        `wanted` (table -> values of the first column) leaves out most lines of other rows.
        """
        ...

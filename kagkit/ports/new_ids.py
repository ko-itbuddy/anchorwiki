"""Where the id of a new row comes from."""

from __future__ import annotations

from typing import Protocol, Sequence


class NewIds(Protocol):
    def new(self) -> int:
        """For a row that a person or a model records: later than each one given before."""
        ...

    def from_key(self, table: str, key: Sequence[str | int]) -> int:
        """For a row that a program draws: two branches that draw the same row give it the same id."""
        ...

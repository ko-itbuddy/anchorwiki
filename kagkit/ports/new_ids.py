"""Where the id of a new row comes from."""

from __future__ import annotations

from typing import Protocol, Sequence


class NewIds(Protocol):
    def new(self) -> int:
        """For a row that nothing names, as a review: later than each one given before."""
        ...

    def from_key(self, table: str, key: Sequence[str | int]) -> int:
        """For a row that its table and key name: two branches that write the same row give it the same id."""
        ...

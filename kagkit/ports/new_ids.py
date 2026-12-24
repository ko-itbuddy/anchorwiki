"""Where the id of a new row comes from."""

from __future__ import annotations

from typing import Protocol


class NewIds(Protocol):
    def next(self) -> int:
        """An id that no row of this knowledge base has, later than each one given before."""
        ...

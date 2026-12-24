"""Where the id of a new row comes from."""

from __future__ import annotations

from typing import Protocol


class NewIds(Protocol):
    def next(self) -> str:
        """An id that no row has, in any knowledge base; later in order than each one given before."""
        ...

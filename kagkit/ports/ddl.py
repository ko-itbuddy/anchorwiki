"""Port of the definition-file readers: text of one file in, one change per statement out."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from kagkit.domain.db_schema import Statement


@dataclass(frozen=True)
class FileDdl:
    statements: tuple[Statement, ...]
    create_tables_in_text: int  # counted as words, independently of the reader


class DdlReader(Protocol):
    name: str  # reader and parser version, recorded next to the facts

    def read(self, source: str, file: str, text: str) -> FileDdl:
        """Never raises for bad SQL: what cannot be read carries a gap."""
        ...

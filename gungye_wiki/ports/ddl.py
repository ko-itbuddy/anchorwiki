"""Port of the definition-file readers: text of one file in, one change per statement out."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from gungye_wiki.domain.db_schema import Statement


@dataclass(frozen=True)
class FileDdl:
    statements: tuple[Statement, ...]
    create_tables_in_text: int  # counted apart from the reader, to notice one that reads too little


class DdlReader(Protocol):
    name: str  # reader and parser version, recorded next to the facts

    def dialects(self, file: str, text: str) -> frozenset[str]:
        """Dialects (`mysql`, `postgres`) whose own words the file uses; empty when it could be either."""
        ...

    def read(self, source: str, file: str, text: str, dialect: str = "") -> FileDdl:
        """Never raises for bad SQL: what cannot be read carries a gap. An empty dialect: not known."""
        ...


class CheckQuery(Protocol):
    def __call__(self, schema: str, table: str, column: str, dialect: str) -> str:
        """The text of a query that counts the rows in which the column is empty, for a person to run. `schema`, `dialect`: "" when not known."""
        ...

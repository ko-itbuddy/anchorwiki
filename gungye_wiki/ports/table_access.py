"""Port of the readers that find which tables the code of one source uses."""

from __future__ import annotations

from typing import Protocol

from gungye_wiki.domain.table_access import TableUse


class TableReader(Protocol):
    name: str
    version: str  # changes when the same files would give different facts

    def language(self, rel_path: str) -> str | None:
        """Language name when this reader wants the file, else None."""
        ...

    def count_sites(self, files: dict[str, str]) -> int:
        """What a plain text search finds, to notice a reader that finds nothing."""
        ...

    def read(self, files: dict[str, str]) -> TableUse:
        """`files` maps a path in the source to its text. What is not certain comes back as
        `unsure`; a reader never picks a table because its name looks right."""
        ...

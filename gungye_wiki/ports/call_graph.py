"""Port of the calls inside one source: one reader per language."""

from __future__ import annotations

from typing import Protocol

from gungye_wiki.domain.code_facts import FileFacts


class CallReader(Protocol):
    """Reads definitions and calls; `files` maps a path in the source to its text.

    The `calls` references of an answer hold a target only when it is certain; otherwise
    `target` is None and `reason` says why. `implements` leads from a method to the interface
    method it stands for.
    """

    name: str
    version: str  # changes when the same files would give different facts
    server: str  # language of the server it asks (`ServerUse.language`)

    def language(self, rel_path: str) -> str | None:
        """Language name when this reader wants the file, else None."""
        ...

    def read(self, source: str, files: dict[str, str], beside: frozenset[str] = frozenset()) -> list[FileFacts]:
        """`beside`: those of the files that only may be called. Of them the definitions are told, not their calls."""
        ...

    def imports_below(self, files: dict[str, str], folders: tuple[str, ...]) -> list[tuple[str, int, str]]:
        """(file, line, folder) of each import that names something below one of these folders; from the text alone."""
        ...

    def declared(self, files: dict[str, str]) -> list[FileFacts]:
        """The definitions alone, as `read` names them: from the text, without a server."""
        ...

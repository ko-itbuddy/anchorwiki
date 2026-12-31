"""Port for the declared bodies of routes and requests."""

from __future__ import annotations

from typing import Protocol

from gungye_wiki.domain.bodies import Body
from gungye_wiki.domain.route_map import Call, Route


class BodyReader(Protocol):
    """Reads only what it is asked for. `files` maps relative path to text, of one source."""

    name: str
    version: str  # changes when the same files would give different bodies

    def language(self, rel_path: str) -> str | None:
        """Language name when this reader wants the file, else None."""
        ...

    def read(self, repo: str, files: dict[str, str], wanted: tuple[Route | Call, ...]) -> dict[Route | Call, tuple[Body, ...]]:
        """The bodies of each of `wanted`; a side without an entry has no body. Nothing wanted: no file is looked at."""
        ...

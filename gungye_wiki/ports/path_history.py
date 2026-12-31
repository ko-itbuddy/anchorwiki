"""Where files went that a source no longer has, as the history of its repository tells it."""

from __future__ import annotations

from typing import Collection, Protocol

from gungye_wiki.domain.model import Source


class PathHistory(Protocol):
    def went(self, src: Source, paths: Collection[str]) -> dict[str, str | None]:
        """Path -> its new path in the source; None: a commit deleted it. A path that no commit took away is not named."""
        ...

    def folders_went(self, src: Source, paths: Collection[str]) -> dict[str, int]:
        """Folder -> how many of these files moved there with the same path below it, for a source whose folder is gone."""
        ...

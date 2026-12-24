"""What a cited text said before it changed, for a source that keeps its history."""

from __future__ import annotations

from typing import Protocol

from kagkit.domain.model import Anchor, Locator, Source


class EarlierText(Protocol):
    """Optional for an evidence adapter."""

    def text_then(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str] | None:
        """The cited text as it was and the day it was last there (ISO date, "" when unknown).

        None: it cannot be read any more. The text of now is never given in its place.
        """
        ...

"""The registered originals as a search reads them: every file of a source at one state."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Protocol, Sequence

NOT_TEXT = "holds no text"  # the one reason that does not hide words: the file cannot hold them as text


@dataclass(frozen=True)
class ReadFile:
    path: str
    text: str | None  # None: not read
    why: str = ""  # with a text: what of the file was not read
    beside: str = ""  # words of a document that stand on no line of `text`: headers, notes, comments


@dataclass(frozen=True)
class Listing:
    commit: str
    paths: tuple[str, ...]
    parts_not_read: tuple[tuple[str, str], ...] = ()  # (folder, why): held by the source, but no file of it is listed


class Originals(Protocol):
    def listed(self, name: str) -> Listing: ...
    def texts(self, name: str, commit: str, paths: Sequence[str]) -> Iterator[ReadFile]: ...
    def lines(self, name: str, commit: str, path: str) -> list[str]:
        """One file, read by itself and not the way `texts` reads: what a search must also find."""
        ...

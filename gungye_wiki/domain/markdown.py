"""What the grammar of Markdown says about the lines of a document. The parser itself is an adapter."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import dataclass


@dataclass(frozen=True)
class Heading:
    level: int
    title: str  # as it is written, with its marks, on one line
    last: int  # one underlined with === or --- has more lines than one


@dataclass(frozen=True)
class Outline:
    """Lines count from 1 and are those of `text.split("\\n")`. A heading inside a quote or a list is text of it."""

    headings: Mapping[int, Heading]  # first line -> heading
    items: Mapping[int, int]  # first line of an item of a list -> its last line
    fenced: Set[int]  # lines of fenced code, its fences too
    # Filled only when `inline` is asked for: reading inside the lines takes longer.
    links: Sequence[tuple[int, str]] = ()  # (line, destination) of each link, then of each link definition
    spans: Sequence[tuple[int, str]] = ()  # (line where it begins, content) of code in backticks
    said: Sequence[str] = ()  # each line without what is in a block of code or in a comment of HTML


_reader: list[Callable[[str, bool], Outline]] = []


def read_with(reader: Callable[[str, bool], Outline]) -> None:
    _reader[:] = [reader]


def outline_of(text: str, inline: bool = False) -> Outline:
    if not _reader:
        raise RuntimeError("no reader of Markdown was given: import gungye_wiki.adapters")
    return _reader[0](text, inline)


def headings_by_line(text: str) -> dict[int, Heading]:
    """Each line that starts with # as a heading, also in code. Only places recorded under such a heading ask for it."""
    found = {}
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        title = line.lstrip("#")
        if 0 < (level := len(line) - len(title)) < 7 and title[:1].isspace() and title.strip():
            found[number] = Heading(level, title.strip(), number)
    return found

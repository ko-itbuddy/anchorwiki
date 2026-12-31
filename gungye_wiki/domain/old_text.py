"""Which words of a passage that left its source are looked for, to tell whether a file still holds it."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

SHORTEST, LONGEST = 8, 40  # letters: a shorter piece stands in many texts, a longer one may be cut in two by the pages of a database
PER_PASSAGE, IN_ALL = 3, 500
_ENDS = str.maketrans(dict.fromkeys("\"'\\\t\r\v\f", "\n"))  # what SQL and JSON write in another way than the text


@dataclass(frozen=True)
class Words:
    """`pieces` are never shown. `unsaid`: passages of which nothing can be looked for, too short or standing in a text of today as well.
    `beyond`: passages over the limit."""

    pieces: tuple[str, ...] = ()
    unsaid: int = 0
    beyond: int = 0


def _pieces(text: str) -> list[str]:
    return [piece for line in text.translate(_ENDS).split("\n") if len(piece := line.strip()[:LONGEST].strip()) >= SHORTEST]


def words_of(gone: Iterable[str], today: Iterable[str]) -> Words:
    now = "\n".join(text.translate(_ENDS) for text in today)
    found: dict[str, None] = {}
    unsaid = beyond = 0
    for text in dict.fromkeys(gone):
        if len(found) >= IN_ALL:
            beyond += 1
            continue
        own = [piece for piece in sorted(set(_pieces(text)), key=lambda p: (-len(p), p)) if piece not in now][:PER_PASSAGE]
        unsaid += not own
        found.update(dict.fromkeys(own))
    return Words(tuple(found), unsaid, beyond)

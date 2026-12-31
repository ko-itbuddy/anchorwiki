"""Many passages, cut into parts that somebody reads one by one, and the proof that none was left out.

Each passage carries a mark. Whoever reads a part gives back every mark in it, with a plus where the passage fits the
question. A mark that is missing is a passage that did not arrive, also when a tool cut the middle of a long output. The
marks say that a text was there to read. They do not say that it was judged well.

Nothing is stored: the parts are worked out again for each call, and the id of a reading holds the question and all texts.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

PASSAGES, CHARACTERS = 20, 16_000  # of one part; a longer passage is a part of its own
_LETTERS, _DIGITS = "abcdefghjkmnpqrstuvwxyz", "23456789"  # none that looks like another


@dataclass(frozen=True)
class Item:
    """What somebody has to judge: a passage of an original, or a fact that was written down."""

    key: str  # `chunk:<id>` or `node:<id>`
    text: str
    row: Mapping[str, Any]
    about: str = ""  # of a fact: its type and state, in our words

    @property
    def is_fact(self) -> bool:
        return self.key.startswith("node:")


@dataclass(frozen=True)
class Passage:
    mark: str
    item: Item


@dataclass(frozen=True)
class Reading:
    id: str
    question: str
    parts: tuple[tuple[Passage, ...], ...]

    @property
    def passages(self) -> int:
        return sum(map(len, self.parts))


def split(question: str, items: Sequence[Item]) -> Reading:
    said = json.dumps([question, PASSAGES, CHARACTERS, *([i.key, i.about, i.text] for i in items)], ensure_ascii=False)
    name = hashlib.sha256(said.encode("utf-8", "surrogatepass")).hexdigest()[:10]
    parts: list[list[Passage]] = []
    size = 0
    for item in items:
        length = len(item.text)
        if not parts or len(parts[-1]) >= PASSAGES or size + length > CHARACTERS:
            parts.append([])
            size = 0
        parts[-1].append(Passage(_mark(name, item.key, {p.mark for p in parts[-1]}), item))
        size += length
    return Reading(name, question, tuple(map(tuple, parts)))


def _mark(name: str, key: str, taken: set[str]) -> str:
    n = 0
    while True:
        h = hashlib.sha256(f"{name}\0{key}\0{n}".encode("utf-8", "surrogatepass")).digest()
        mark = _LETTERS[h[0] % len(_LETTERS)] + _DIGITS[h[1] % len(_DIGITS)] + _LETTERS[h[2] % len(_LETTERS)]
        if mark not in taken:
            return mark
        n += 1


@dataclass
class Read:
    """What came back of a reading."""

    parts: int
    passages: int
    parts_read: int = 0
    passages_read: int = 0
    not_read: list[int] = field(default_factory=list)  # parts of which a passage is missing
    said: list[str] = field(default_factory=list)  # one line for each thing that is wrong
    found: list[Item] = field(default_factory=list)  # those that fit

    @property
    def whole(self) -> bool:
        return not self.said


def judge(reading: Reading, replies: Sequence[str]) -> Read:
    """`replies` are lines such as `3: k2f p9a+ m4c`. Raises ValueError for one that names no part of the reading."""
    given: dict[int, list[str]] = {}
    for reply in replies:
        if not (m := re.fullmatch(r"\s*(\d{1,6})\s*:(.*)", reply, re.S)) or not 1 <= int(m[1]) <= len(reading.parts):
            raise ValueError(f"--read takes the number of a part from 1 to {len(reading.parts)}, a colon and the marks, such as '1: k2f p9a+'")
        given.setdefault(int(m[1]), []).extend(re.sub(r"[\[\]`*,]+", lambda s: " " * ("," in s[0]), m[2]).split())  # a small model copies the brackets too
    read = Read(len(reading.parts), reading.passages)
    for n, part in enumerate(reading.parts, 1):
        marks = {p.mark: p for p in part}
        fits = {word[:-1] for word in given.get(n, ()) if word.endswith("+")}
        seen = {word.removesuffix("+") for word in given.get(n, ())}
        read.passages_read += len(seen & set(marks))
        if missing := len(set(marks) - seen):
            read.not_read.append(n)
            read.said.append(f"part {n}: not read" if missing == len(part) else f"part {n}: {missing} of {len(part)} passages not read")
        else:
            read.parts_read += 1
        if strange := sorted(seen - set(marks)):
            read.said.append(f"part {n}: no mark of it: {', '.join(strange[:5])}")
        read.found += [p.item for p in part if p.mark in fits]
    return read

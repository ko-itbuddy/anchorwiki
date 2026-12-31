"""The words with which a question asks for a kind of relation. They stand in the packs, beside the relation they mean."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, fields, replace
from typing import Any


@dataclass(frozen=True)
class Asked:
    ko: tuple[str, ...] = ()  # how a Korean word begins
    en: tuple[str, ...] = ()  # English words and phrases, as they stand
    done: tuple[str, ...] = ()  # English participles, which ask as "is deleted" and "deleted by" and not as "the deleted rows"
    unless: tuple[str, ...] = ()  # phrases in which the words ask for nothing: "show me"
    not_first: tuple[str, ...] = ()  # English words that are an order, not a question, when they begin it
    shared: tuple[str, ...] = ()  # of the words above, those that another relation of a pack claims too, on purpose
    at_src: Asked | None = None  # words that ask for the relation only from the thing that acts: what a decision "touches"
    at_dst: Asked | None = None  # and only from the thing at the other end

    def claimed(self) -> set[str]:
        """The words that no other relation of the same pack may have, those of one end with the end."""
        own = {w.lower() for w in (*self.ko, *self.en, *self.done, *self.not_first)} - {w.lower() for w in self.shared}
        return own | {f"{w} ({end})" for end in ENDS if (words := getattr(self, end)) for w in words.claimed()}

    def of_ends(self, src: bool, dst: bool) -> Asked:
        """Without the words of an end that the thing asked about cannot stand at."""
        return replace(self, at_src=self.at_src if src else None, at_dst=self.at_dst if dst else None)


ENDS = ("at_src", "at_dst")
_LISTS = tuple(f.name for f in fields(Asked) if f.name not in ENDS)


def read_asked(raw: Any) -> Asked:
    """`asked = { ko = [...], en = [...], at_src = { ko = [...] } }` of a relation. Raises ValueError."""
    def right(key: str, words: Any) -> bool:
        if key in ENDS:
            return isinstance(words, Mapping) and not set(words) & {*ENDS}
        return key in _LISTS and isinstance(words, list) and all(isinstance(w, str) and w.strip() for w in words)

    if not isinstance(raw, Mapping) or not all(right(key, words) for key, words in raw.items()):
        raise ValueError(f"asked has to be a table of lists of words, with no other keys than {', '.join(_LISTS)}; {' and '.join(ENDS)} hold such a table for one end")
    said: dict[str, Any] = {key: read_asked(words) if key in ENDS else tuple(words) for key, words in raw.items()}
    return Asked(**said)


def merged(*several: Asked) -> Asked:
    made: dict[str, Any] = {key: tuple(dict.fromkeys(w for one in several for w in getattr(one, key))) for key in _LISTS}
    for end in ENDS:
        if words := [getattr(one, end) for one in several if getattr(one, end)]:
            made[end] = merged(*words)
    return Asked(**made)


def _either(words: tuple[str, ...]) -> str:
    return "|".join(map(re.escape, words))


def find(asked: Asked, question: str) -> re.Match[str] | None:
    """The first place where the question asks for the relation of these words."""
    for phrase in asked.unless:
        question = re.sub(re.escape(phrase), lambda m: "_" * len(m[0]), question, flags=re.I)
    parts = []
    if asked.ko:  # of a change, `삭제된` before a name tells which rows are meant and asks for nothing
        parts.append(rf"(?<![가-힣])(?:{_either(asked.ko)})" + (r"(?!된|됐|되었|진\s)" if asked.done else ""))
    if asked.en:
        parts.append(rf"\b(?:{_either(asked.en)})\b")
    if asked.done:
        done = _either(asked.done)
        parts.append(rf"\b(?:is|are|was|were|gets?|be|been)\s+(?:\S+\s+){{0,3}}?(?:{done})\b|\b(?:{done})\s+(?:by|from|in|into)\b")
    if asked.not_first:
        parts.append(rf"(?<!^)\b(?:{_either(asked.not_first)})\b")
    return re.search("|".join(parts), question, re.I) if parts else None

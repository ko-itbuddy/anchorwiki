"""The words with which a question asks for a kind of relation. They stand in the packs, beside the relation they mean."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, fields
from typing import Any


@dataclass(frozen=True)
class Asked:
    ko: tuple[str, ...] = ()  # how a Korean word begins
    en: tuple[str, ...] = ()  # English words and phrases, as they stand
    done: tuple[str, ...] = ()  # English participles, which ask as "is deleted" and "deleted by" and not as "the deleted rows"
    unless: tuple[str, ...] = ()  # phrases in which the words ask for nothing: "show me"
    not_first: tuple[str, ...] = ()  # English words that are an order, not a question, when they begin it
    shared: tuple[str, ...] = ()  # of the words above, those that another relation of a pack claims too, on purpose

    def claimed(self) -> set[str]:
        """The words that no other relation of the same pack may have."""
        return {w.lower() for w in (*self.ko, *self.en, *self.done, *self.not_first)} - {w.lower() for w in self.shared}


def read_asked(raw: Any) -> Asked:
    """`asked = { ko = [...], en = [...] }` of a relation. Raises ValueError."""
    known = [f.name for f in fields(Asked)]
    if not isinstance(raw, Mapping) or set(raw) - set(known) or not all(
            isinstance(words, list) and all(isinstance(w, str) and w.strip() for w in words) for words in raw.values()):
        raise ValueError(f"asked has to be a table of lists of words, with no other keys than {', '.join(known)}")
    return Asked(**{key: tuple(words) for key, words in raw.items()})


def merged(*several: Asked) -> Asked:
    return Asked(**{f.name: tuple(dict.fromkeys(w for one in several for w in getattr(one, f.name))) for f in fields(Asked)})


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

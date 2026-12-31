"""Whether a question asks what becomes of a value that is empty, and whether it can come to be empty at all."""

from __future__ import annotations

from collections.abc import Iterable

from gungye_wiki.domain.asked_words import Asked, find

_EMPTY = Asked(
    ko=("비면", "비어", "비었", "비는", "비게", "비워", "비우", "빌 수", "빌수", "빈 값", "빈값", "빈 채", "널이", "널 ", "널인", "null"),
    en=("null", "nulls", "empty", "blank"),
    unless=("nullable", "nullify", "not null", "비어 있지 않", "비어있지 않"),
)
_CAN = Asked(
    ko=("생길 수", "생길수", "생기", "빌 수", "빌수", "있을 수", "있을수", "될 수", "될수", "들어갈 수", "들어올 수", "저장될 수", "가능", "왜", "어째서", "어쩌다"),
    en=("can", "could", "may", "might", "possible", "possibly", "ever", "why", "how come"),
)


def asks_if_empty(question: str, names: Iterable[str] = ()) -> bool:
    """`names`: what the question calls by name; a column `empty_boxes` says nothing about an empty value."""
    return bool(find(_EMPTY, _bare(question, names)))


def asks_can_be_empty(question: str, names: Iterable[str] = ()) -> bool:
    bare = _bare(question, names)
    return bool(find(_EMPTY, bare) and find(_CAN, bare))


def _bare(question: str, names: Iterable[str]) -> str:
    bare = question.lower()
    for name in sorted({n.lower() for n in names if n}, key=lambda n: (-len(n), n)):
        bare = bare.replace(name, "_ ")
    return bare


__all__ = ["asks_can_be_empty", "asks_if_empty"]

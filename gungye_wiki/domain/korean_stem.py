"""Conservative normalization of Korean search terms."""

from __future__ import annotations

from itertools import groupby

_ENDINGS = (
    "했습니다", "했어요", "했다", "했던", "했는지", "했나요", "하기로", "하는지",
    "하려면", "합니다", "한다", "하다", "되었다", "됐어요", "됐다", "된",
    "되는지", "됩니다", "된다",
)
_FILLER = frozenset(("어떻게", "방법", "방법을", "방법이", "방법은", "방법은요"))


def _hangul(char: str) -> bool:
    return "가" <= char <= "힣"


def _parts(text: str) -> list[str]:
    return ["".join(chars) for _, chars in groupby(text, key=_hangul)]


def _stem(word: str) -> str:
    return next((word[:-len(end)] for end in _ENDINGS if len(word) >= len(end) + 2 and word.endswith(end)), word)


def _followed_by(parts: list[str], index: int, word: str, *, prefix: bool = False) -> bool:
    if index + 2 >= len(parts) or not parts[index + 1].isspace():
        return False
    following = parts[index + 2]
    return following.startswith(word) if prefix else following == word


def predicate_matches(text: str) -> dict[str, str]:
    """The question words that change under predicate stemming, in question order."""
    return {word: stem for word in _parts(text) if _hangul(word[0]) and (stem := _stem(word)) != word}


def _predicates(text: str, *, fillers: bool = False) -> str:
    parts = _parts(text)
    result: list[str] = []
    index = 0
    while index < len(parts):
        word = parts[index]
        stem = _stem(word) if _hangul(word[0]) else word
        if fillers and word in _FILLER:
            result.append(" ")
        else:
            result.append(stem)
        if (stem != word and word.endswith("했던") or fillers and word == "했던") and _followed_by(parts, index, "거"):
            index += 2
        index += 1
    return "".join(result)


def predicate_stems(text: str) -> str:
    return _predicates(text)


def _negations(text: str) -> tuple[str, set[str]]:
    parts = _parts(text)
    result: list[str] = []
    terms: set[str] = set()
    index = 0
    while index < len(parts):
        word = parts[index]
        if len(word) >= 4 and word.endswith(("하지", "되지")) and _hangul(word[0]) and _followed_by(parts, index, "않", prefix=True):
            stem = word[:-2]
            result.append(f"안 {stem}")
            terms.add(stem)
            index += 3
            continue
        if word == "안" and index + 2 < len(parts) and parts[index + 1].isspace() and len(parts[index + 2]) >= 2:
            terms.add(_stem(parts[index + 2]))
        result.append(word)
        index += 1
    return "".join(result), terms


def search_text(question: str) -> str:
    """Keep polarity in the text for relation search and remove empty question words."""
    return _predicates(_negations(question)[0], fillers=True).strip() or question


def negated_terms(text: str) -> set[str]:
    """Concepts under Korean short or long negation."""
    return _negations(text)[1]


def asks_for_method(question: str) -> bool:
    if "어떻게" in question or "방법" in question:
        return True
    parts = ["".join(chars) for _, chars in groupby(question.casefold(), key=lambda ch: ch.isalnum() or ch == "_")]
    return any(word == "how" and _followed_by(parts, index, "to") for index, word in enumerate(parts))

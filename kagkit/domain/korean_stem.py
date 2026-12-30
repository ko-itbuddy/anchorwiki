"""Conservative normalization of Korean search terms."""

from __future__ import annotations

import re

_FILLER = re.compile(r"(?<![가-힣])(?:했던\s*거|어떻게|방법(?:을|이|은|은요)?)(?![가-힣])")
_NEGATIVE = re.compile(r"(?<![가-힣])([가-힣]{2,}?)(?:하|되)지\s+않[가-힣]*|(?<![가-힣])안\s+([가-힣]{2,})")
_PREDICATE = re.compile(
    r"(?<![가-힣])([가-힣]{2,}?)(?:했습니다|했어요|했다|했던(?:\s+거)?|했는지|했나요|"
    r"하기로|하는지|하려면|합니다|한다|하다|되었다|됐어요|됐다|된|되는지|됩니다|된다)(?![가-힣])"
)


def predicate_stems(text: str) -> str:
    return _PREDICATE.sub(r"\1", text)


def search_text(question: str) -> str:
    """Keep polarity in the text for relation search and remove empty question words."""
    normalized = _NEGATIVE.sub(lambda match: f"안 {match[1]}" if match[1] else match[0], question)
    return _FILLER.sub(" ", predicate_stems(normalized)).strip() or question


def negated_terms(text: str) -> set[str]:
    """Concepts under Korean short or long negation."""
    return {predicate_stems(first or second) for first, second in _NEGATIVE.findall(text)}


def asks_for_method(question: str) -> bool:
    return bool(re.search(r"\bhow\s+to\b|어떻게|방법", question, re.I))

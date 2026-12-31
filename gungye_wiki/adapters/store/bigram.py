"""Korean text as overlapping two-syllable tokens for an FTS5 `unicode61` index.

`unicode61` keeps `자동환불처리` as one token, so `환불` never finds it. A run of syllables is
indexed as `자동 동환 환불 불처 처리 리`: a query run becomes a phrase of the same pieces, which
matches exactly where the run is a substring. The single last syllable keeps two neighbouring
words apart (`가나 나다` does not contain `가나다`) and serves one-syllable queries.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Sequence

_RUN_RE = re.compile(r"[가-힣]+")
_WORD_RE = re.compile(r"[A-Za-z0-9가-힣_]+")
_PART_RE = re.compile(r"[가-힣]+|[A-Za-z0-9_]+")


def _pieces(run: str) -> list[str]:
    return [run[i : i + 2] for i in range(len(run))]


def index_text(text: str) -> str:
    return _RUN_RE.sub(lambda m: f" {' '.join(_pieces(m.group()))} ", unicodedata.normalize("NFC", text))


def _phrase(*words: str, longer_from: int = 1) -> str:
    parts = [part for word in words for part in _PART_RE.findall(word)]
    tokens: list[str] = []
    for part in parts:
        tokens += _pieces(part) if _RUN_RE.match(part) else [part]
    if len(parts[-1]) > 1 and _RUN_RE.match(parts[-1]):
        return f'"{" ".join(tokens[:-1])}"'  # the word may go on after its last syllable
    return f'"{" ".join(tokens)}"' + "*" * (not parts[-1].isascii() or len(parts[-1]) >= longer_from)


def side_by_side(parts: Sequence[str]) -> str:
    """Finds these parts one right behind the other, whatever sign or none stands between them."""
    return f"{_phrase(*parts)} OR {_phrase(''.join(parts))}"


def match_expr(query_terms: Sequence[str], longer_from: int = 1) -> str:
    """A safe FTS5 MATCH expression: any of the terms, each as a substring (Korean) or prefix.

    A term in Latin letters that is shorter than `longer_from` finds that word alone."""
    words = (
        word for term in query_terms for word in _WORD_RE.findall(unicodedata.normalize("NFC", term).lower())
    )
    return " OR ".join(_phrase(word, longer_from=longer_from) for word in dict.fromkeys(words))


def alone(syllable: str, endings: Collection[str]) -> re.Pattern[str]:
    """Finds in an NFC text the syllable as a word of its own, bare or with one of `endings`.

    A one-syllable word is a part of too many others: `비` of `배송비`, `문` of `전문`.
    """
    return re.compile(f"(?<![가-힣]){syllable}(?:{'|'.join(map(re.escape, sorted(endings)))})?(?![가-힣])")


def letters_of(text: str) -> set[str]:
    """What finds a piece of text inside a longer one: its pairs of letters, or the only letter that it has."""
    return {text[at:at + 2] for at in range(len(text) - 1)} or {*text}

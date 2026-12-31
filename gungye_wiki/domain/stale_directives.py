"""Find lines that still direct readers to follow a replaced decision."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from gungye_wiki.domain.not_seen import closed_place

_HISTORY = ("history", "archive", "changelog", "release-notes", "release_notes", "release notes", "releasenotes", "releases")
_CLAUSES = (";", ". ", "—", "–", " - ", ", but ")
_KOREAN_CONNECTORS = frozenset(("그러나", "하지만", "대신", "대신에"))
_NEGATED = frozenset((
    "not", "never", "avoid", "deprecated", "previously", "formerly", "forbidden",
    "prohibited", "disallow", "disallowed", "ban", "banned", "cannot",
))
_CONTRACTIONS = ("don t", "mustn t", "shouldn t", "won t", "can t")
_IMPERATIVE = frozenset(("use", "keep", "prefer", "run", "choose", "set", "enable", "disable", "write", "store", "send", "read", "deploy"))
_REQUIRED = frozenset(("must", "shall", "always", "required"))
_KOREAN_VERBS = ("사용", "설정", "선택", "유지", "실행", "저장")
_KOREAN_ENDINGS = ("합니다", "한다", "할것", "하세요", "해야")
_KOREAN_NEGATED = (
    "하지마", "하지않", "금지", "더이상", "폐기", "예전에는", "과거에는",
    "안됨", "안된다", "쓰지마", "쓰지않",
)


@dataclass(frozen=True, order=True)
class StaleDirective:
    source: str
    file: str
    line: int
    old: str
    replacement: str

    def describe(self) -> str:
        return f"{self.source}:{self.file}:{self.line} → {self.replacement}"


def eligible_file(path: str) -> bool:
    lower = path.lower()
    if not lower.endswith(".md") or closed_place({"path": path}, {}):
        return False
    return not any(
        part == name or part.startswith(tuple(name + suffix for suffix in "._-"))
        for part in lower.split("/") for name in _HISTORY
    )


def _plain(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return " ".join("".join(ch if ch.isalnum() or ch == "_" else " " for ch in normalized).split())


def _strip_markup(line: str) -> str:
    words = iter(line.split())
    for word in words:
        if word in "-*+" or (word.startswith(">") and not word.strip(">")):
            continue
        if word.startswith("#") and len(word) <= 6 and not word.strip("#"):
            continue
        if word[-1] in ".)" and word[:-1].isdecimal():
            continue
        return " ".join((word, *words))
    return ""


def _clause_words(line: str) -> Iterator[list[str]]:
    for separator in _CLAUSES:
        line = line.replace(separator, ";")
    for segment in line.split(";"):
        words: list[str] = []
        for word in _plain(segment).split():
            if word in _KOREAN_CONNECTORS:
                if words:
                    yield words
                    words = []
            else:
                words.append(word)
        if words:
            yield words


def _live_clauses(line: str) -> Iterator[str]:
    for words in _clause_words(line):
        joined, terms = "".join(words), set(words)
        padded = f" {' '.join(words)} "
        if terms & _NEGATED or " no longer " in padded or any(f" {phrase} " in padded for phrase in _CONTRACTIONS):
            continue
        if any(phrase in joined for phrase in _KOREAN_NEGATED):
            continue
        first = words[1:2] if words[0] == "please" else words[:1]
        if (_IMPERATIVE.intersection(first) or terms & _REQUIRED
                or any(verb + end in joined for verb in _KOREAN_VERBS for end in _KOREAN_ENDINGS)):
            yield padded


def _particles_for(last: str) -> tuple[str, ...]:
    if "가" <= last <= "힣":
        jong = (ord(last) - 0xAC00) % 28
        if jong == 0:
            return ("", "를", "는", "가", "로", "에서", "에", "만")
        if jong == 8:
            return ("", "을", "은", "이", "로", "에서", "에", "만")
        return ("", "을", "은", "이", "으로", "에서", "에", "만")
    return ("", "을", "를", "은", "는", "이", "가", "으로", "로", "에서", "에", "만")


def _subject_forms(label: str) -> tuple[str, ...]:
    return tuple(f" {label}{particle} " for particle in _particles_for(label[-1]))


def scan(
    source: str, file: str, text: str, replaced: Iterable[tuple[str, str, str]],
) -> list[StaleDirective]:
    """The triples are old ID, old label and current replacement ID."""
    if not eligible_file(file):
        return []
    subjects = [
        (old, _subject_forms(words), new)
        for old, label, new in replaced if len(words := _plain(label)) >= 4
    ]
    found: list[StaleDirective] = []
    fence = ""
    for number, raw in enumerate(text.splitlines(), 1):
        line = _strip_markup(raw.casefold())
        if line.startswith(("```", "~~~")):
            if not fence:
                fence = line[:3]
            elif line.startswith(fence):
                fence = ""
            continue
        if fence:
            continue
        seen: set[tuple[str, str]] = set()
        for clause in _live_clauses(line):
            for old, labels, new in subjects:
                if (old, new) not in seen and any(label in clause for label in labels):
                    seen.add((old, new))
                    found.append(StaleDirective(source, file, number, old, new))
    return found

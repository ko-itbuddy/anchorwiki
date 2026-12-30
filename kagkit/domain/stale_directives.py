"""Find lines that still direct readers to follow a replaced decision."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

from kagkit.domain.not_seen import closed_place

_HISTORY = re.compile(r"(?:^|/)(?:history|archive|changelog|release[-_ ]?notes|releases)(?:[./_-]|$)", re.I)
_NEGATED = re.compile(
    r"\b(?:not|never|no longer|avoid|deprecated|previously|formerly|don't|do not|mustn't)\b"
    r"|(?:하지\s*마|하지\s*않|금지|더\s*이상|폐기|예전에는|과거에는)",
    re.I,
)
_DIRECTIVE = re.compile(
    r"^(?:please\s+)?(?:use|keep|prefer|run|choose|set|enable|disable|write|store|send|read|deploy)\b"
    r"|\b(?:must|shall|always|required)\b|(?:사용|설정|선택|유지|실행|저장)(?:합니다|한다|할\s*것|하세요|해야)",
    re.I,
)
_MARKUP = re.compile(r"^(?:\s*(?:>+|[-*+]|\d+[.)]|\#{1,6})\s+)+")
_WORDS = re.compile(r"[^\w]+", re.UNICODE)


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
    return path.lower().endswith(".md") and not _HISTORY.search(path) and not closed_place({"path": path}, {})


def _plain(text: str) -> str:
    return _WORDS.sub(" ", unicodedata.normalize("NFKC", text).casefold()).strip()


def scan(
    source: str, file: str, text: str, replaced: Iterable[tuple[str, str, str]],
) -> list[StaleDirective]:
    """The triples are old ID, old label and current replacement ID."""
    if not eligible_file(file):
        return []
    subjects = [(old, f" {_plain(label)} ", new) for old, label, new in replaced if len(_plain(label)) >= 4]
    found: set[StaleDirective] = set()
    fence = ""
    for number, raw in enumerate(text.splitlines(), 1):
        line = _MARKUP.sub("", raw).strip()
        if line.startswith(("```", "~~~")):
            if not fence:
                fence = line[:3]
            elif line.startswith(fence):
                fence = ""
            continue
        if fence or _NEGATED.search(line) or not _DIRECTIVE.search(line):
            continue
        words = f" {_plain(line)} "
        found.update(StaleDirective(source, file, number, old, new) for old, label, new in subjects if label in words)
    return sorted(found)

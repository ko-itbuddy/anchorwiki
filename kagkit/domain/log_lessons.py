"""The lessons in the days of a log: which holds in place of which, which say nearly the same, and where many stand together."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass
from typing import Any

from kagkit.domain.git_address import on_a_drive
from kagkit.domain.signs import is_number

Fact = Mapping[str, Any]
CLUSTER_MIN = 3


@dataclass(frozen=True)
class Lessons:
    """All lessons that an answer gives as they stand in the log now; refuted ones and changed lines are not among them."""

    facts: Mapping[str, Fact]
    attrs: Mapping[str, Mapping[str, Any]]
    proposed: Mapping[str, str]  # a lesson that no person confirmed yet -> the one that it wants to correct
    badge: str = "미확인"

    def holds_for(self, one: str) -> str:
        """The lesson that holds in place of this one, which may be itself."""
        seen = {one}
        while True:
            newer = str(self.attrs[one].get("corrected_by") or self.proposed.get(one) or "")
            if newer not in self.facts or newer in seen:
                return one
            seen.add(newer)
            one = newer


def files_of(attrs: Mapping[str, Any]) -> list[str]:
    return [name for part in str(attrs.get("files") or "").split(",") if (name := part.strip())]


_TURNED = re.compile(r"않|말[고아라]|마라|마세요|금지|(?:^|\s)(?:안|못)(?=\s)|\b(?:not|no|never|without|cannot)\b|n't\b")
_ALIKE = 0.75


@dataclass(frozen=True)
class Compared:
    """A text as it is compared with others."""

    signs: tuple[tuple[str, ...], ...]  # its numbers, and every "not"
    pairs: frozenset[str]  # of letters that stand together

    @classmethod
    def of(cls, text: str) -> Compared:
        text = unicodedata.normalize("NFC", text).casefold()
        return cls(
            tuple(tuple(sorted(sign.findall(text))) for sign in (re.compile(r"\d+"), _TURNED)),
            frozenset(word[at:at + 2] for word in re.findall(r"\w+", text) for at in range(max(len(word) - 1, 1))))


def nearly_alike(one: Compared, other: Compared) -> bool:
    together = len(one.pairs) + len(other.pairs)
    if one.signs != other.signs or 2 * min(len(one.pairs), len(other.pairs)) < _ALIKE * together:
        return False
    return 2 * len(one.pairs & other.pairs) >= _ALIKE * together > 0


def nearly_the_same(one: str, other: str) -> bool:
    """Whether two lessons say the same but for small words. Another number or a "not" more is another lesson, however alike the rest is."""
    return nearly_alike(Compared.of(one), Compared.of(other))


_INSIDE = (".internal", ".local", ".corp", ".lan", ".intranet", ".home.arpa")  # how names of servers end that only one network knows


def names_a_place(text: str) -> bool:
    """Whether a text names a folder of a computer or a server. The path of a file inside its repository is none."""
    for given in text.replace("->", " ").split():
        word = given.strip("\"'`()[]{}<>,;")
        if "://" in word or "@" in word.strip("@") or on_a_drive(word) or word.startswith("\\\\"):
            return True
        for part in word.replace("=", ":").split(":"):
            if len(part) > 1 and part.startswith(("/", "~/", "../")) or _is_a_number_of_a_server(part):
                return True
            if any(f"{end}/" in f"{part.casefold()}/" for end in _INSIDE):
                return True
    return False


def _is_a_number_of_a_server(word: str) -> bool:
    parts = word.split("/")[0].split(".")
    return len(parts) == 4 and all(is_number(part) and int(part) < 256 for part in parts)


def _words(text: object) -> str:
    return " ".join(str(text or "").split())


def clusters(
    lessons: Lessons, *, project: str = "", min_count: int = CLUSTER_MIN, excluded: Set[str] = frozenset(),
) -> list[tuple[str, int, tuple[str, ...]]]:
    """Files and projects with at least `min_count` active lessons (graduation candidates)."""
    buckets: dict[str, list[str]] = {}
    seen_holding: set[str] = set()
    for one, attrs in lessons.attrs.items():
        if one in excluded or one not in lessons.facts or project and attrs.get("project") != project:
            continue
        holding = lessons.holds_for(one)
        if holding != one or holding in seen_holding:
            continue
        seen_holding.add(holding)
        if proj := _words(attrs.get("project")):
            buckets.setdefault(f"project:{proj}", []).append(holding)
        for path in dict.fromkeys(files_of(attrs)):
            buckets.setdefault(f"file:{path}", []).append(holding)
    found = [(key, len(ids), tuple(sorted(ids))) for key, ids in buckets.items() if len(ids) >= min_count]
    return sorted(found, key=lambda item: (-item[1], item[0]))


def render_clusters(found: Sequence[tuple[str, int, Sequence[str]]]) -> list[str]:
    if not found:
        return ["no lesson clusters (need >=3 active lessons per file or project)"]
    lines = []
    for key, count, ids in found:
        shown_ids = ", ".join(ids[:5])
        more = f", +{len(ids) - 5}" if len(ids) > 5 else ""
        lines.append(f"- {key}: {count} lessons ({shown_ids}{more}) -> candidate to graduate into a rule or skill")
    return lines


_REPO_SCOPED = re.compile(r"(?<![\w/])(?:[\w.-]+/)+[\w.-]+|\b(?:pack|repo(?:sitory)?)[ :=]+`?[\w]+(?:-[\w]+)+")
_STOP = frozenset(("do", "does", "you", "should", "must", "the", "a", "an", "to", "is", "and", "of", "in"))


def instruction_words(text: str) -> frozenset[str]:
    return frozenset(re.findall(r"[\w-]+", _TURNED.sub(" ", text.casefold()))) - _STOP


def instruction_difference(left: str, right: str) -> str:
    """A lexical signal for proposals that a reviewer still has to check."""
    one, other = instruction_words(left), instruction_words(right)
    if not one or not other:
        return ""
    common = len(one & other)
    similar = common >= 3 and (one <= other or other <= one or 4 * common >= 3 * max(len(one), len(other)))
    if (one == other or similar) and bool(_TURNED.search(left.casefold())) != bool(_TURNED.search(right.casefold())):
        return "contradiction"
    if one == other or nearly_the_same(left, right):
        return "redundancy"
    for text, previous in ((left, other), (right, one)):
        change = re.split(r"\binstead of\b|\brather than\b|대신", text, maxsplit=1, flags=re.IGNORECASE)
        if len(change) == 2 and previous == instruction_words(change[0] if "대신" in text else change[1]):
            return "contradiction"
    if similar:
        return "different"
    return ""


def project_words(text: str) -> bool:
    return bool(_REPO_SCOPED.search(text))

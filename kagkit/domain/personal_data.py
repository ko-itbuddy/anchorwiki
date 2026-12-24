"""Personal data that a text may hold: e-mail addresses, Korean mobile and resident registration numbers, and what the
patterns of kb.toml describe. Names of people and postal addresses are not found.

A find says its kind and its line and never its value. Values are compared in memory as hashes, which are neither stored
nor printed.
"""

from __future__ import annotations

import hashlib
import re
from bisect import bisect_left
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date

EMAIL, KR_MOBILE, KR_RESIDENT = "email", "kr_mobile", "kr_resident_number"
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_EXAMPLE_DOMAINS = ("example.com", "example.org", "example.net")
_EXAMPLE_ENDS = ("test", "invalid", "example", "localhost")
_PICTURE_ENDS = ("png", "jpg", "jpeg", "gif", "webp", "svg", "avif")  # logo@2x.png, a stored screen@v2-<hash>.png

# A number stands alone: letters here are those of identifiers, so that a particle may follow it ("...1234로").
_BEFORE, _AFTER = r"(?<![A-Za-z0-9])(?<![0-9][.-])", r"(?![A-Za-z0-9])(?![.-][0-9])"
_MOBILE = re.compile(_BEFORE + r"(?P<start>\+82[-. ]?1[016789]|01[016789])(?P<a>[-. ]?)(?P<middle>[0-9]{3,4})(?P<b>[-. ]?)[0-9]{4}" + _AFTER)
_RESIDENT = re.compile(_BEFORE + r"(?P<year>[0-9]{2})(?P<month>[0-9]{2})(?P<day>[0-9]{2})-?(?P<seventh>[1-8])[0-9]{6}" + _AFTER)

@dataclass(frozen=True)
class Found:
    kind: str  # email, kr_mobile, kr_resident_number, or the name of a pattern of kb.toml
    line: int


def _is_address(text: str, match: re.Match[str]) -> bool:
    local, domain = match.group().lower().split("@")
    labels = domain.split(".")
    if any(label.startswith("-") or label.endswith("-") for label in labels) or not (labels[-1].isalpha() and len(labels[-1]) > 1):
        return False
    if labels[-1] in _EXAMPLE_ENDS or any(domain == d or domain.endswith(f".{d}") for d in _EXAMPLE_DOMAINS):
        return False
    if labels[-1] in _PICTURE_ENDS:
        return False
    # git@host:team/repo and ssh://git@host name a repository, not a person.
    in_address = text.endswith("://", 0, match.start()) or re.match(r":[^\s]", text[match.end():match.end() + 2])
    return not (local == "git" and in_address)


def _is_mobile(match: re.Match[str]) -> bool:
    """A number that begins with 010 has four digits in its middle; without both separators only that form is taken."""
    old = not match["start"].endswith("10")
    return old or len(match["middle"]) == 4 or bool(match["a"] and match["b"])


def _is_resident(match: re.Match[str]) -> bool:
    century = 1900 if match["seventh"] in "1256" else 2000
    try:
        date(century + int(match["year"]), int(match["month"]), int(match["day"]))
    except ValueError:
        return False
    return True


def _digits(value: str) -> str:
    digits = re.sub(r"[^0-9]", "", value)
    return f"0{digits[2:]}" if value.startswith("+82") else digits


def _matches(text: str, own: tuple[tuple[str, str], ...]) -> Iterator[tuple[int, str, str]]:
    """(where it starts, kind, the value in one form)."""
    if "@" in text:
        for match in _EMAIL.finditer(text):
            if _is_address(text, match):
                yield match.start(), EMAIL, match.group().lower()
    for match in _MOBILE.finditer(text):
        if _is_mobile(match):
            yield match.start(), KR_MOBILE, _digits(match.group())
    for match in _RESIDENT.finditer(text):
        if _is_resident(match):
            yield match.start(), KR_RESIDENT, _digits(match.group())
    for name, pattern in own:
        for match in re.finditer(pattern, text):
            if match.group():
                yield match.start(), name, match.group()


def find_personal(text: str, own: tuple[tuple[str, str], ...] = ()) -> list[Found]:
    ends = [at for at, ch in enumerate(text) if ch == "\n"]
    return [Found(kind, bisect_left(ends, start) + 1) for start, kind, _ in sorted(_matches(text, own))]


def values_by_kind(text: str, own: tuple[tuple[str, str], ...] = ()) -> set[tuple[str, str]]:
    """(kind, hash) of every different value."""
    return {(kind, hashlib.sha256(f"{kind}\0{value}".encode()).hexdigest()) for _, kind, value in _matches(text, own)}


def values_of(text: str, own: tuple[tuple[str, str], ...] = ()) -> set[str]:
    return {hashed for _, hashed in values_by_kind(text, own)}

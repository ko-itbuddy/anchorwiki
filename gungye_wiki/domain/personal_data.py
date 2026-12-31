"""Personal data that a text may hold: e-mail addresses, Korean mobile and resident registration numbers, and what the
patterns of kb.toml describe. Names of people and postal addresses are not found.

A find says its kind and its line and never its value. Values are compared in memory as hashes, which are neither stored
nor printed.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from heapq import merge
from itertools import chain

from gungye_wiki.domain._rust_accel import Scanner

EMAIL, KR_MOBILE, KR_RESIDENT = "email", "kr_mobile", "kr_resident_number"
LONGEST_PATTERN = 200
MAX_PATTERNS = 32
_LOOKS = {EMAIL: "an e-mail address", KR_MOBILE: "a mobile number", KR_RESIDENT: "a resident registration number"}

_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_EXAMPLE_DOMAINS = ("example.com", "example.org", "example.net")
_EXAMPLE_ENDS = ("test", "invalid", "example", "localhost")
_PICTURE_ENDS = ("png", "jpg", "jpeg", "gif", "webp", "svg", "avif")  # logo@2x.png, a stored screen@v2-<hash>.png

# A number stands alone: letters here are those of identifiers, so that a particle may follow it ("...1234로").
_BEFORE, _AFTER = r"(?<![A-Za-z0-9])(?<![0-9][.-])", r"(?![A-Za-z0-9])(?![.-][0-9])"
_MOBILE = re.compile(_BEFORE + r"(?P<start>\+82[-. ]?1[016789]|01[016789])(?P<a>[-. ]?)(?P<middle>[0-9]{3,4})(?P<b>[-. ]?)[0-9]{4}" + _AFTER)
_RESIDENT, _NUMERIC_PATTERN = (
    re.compile(pattern) for pattern in (
        _BEFORE + r"(?P<year>[0-9]{2})(?P<month>[0-9]{2})(?P<day>[0-9]{2})-?(?P<seventh>[1-8])[0-9]{6}" + _AFTER,
        r"[0-9]{3}",
    )
)
_NUMERIC_CANDIDATE = Scanner(_NUMERIC_PATTERN)

# The parts of a locator that name the document, and the start of a web piece that its text holds in full.
_NAMES_DOCUMENT = ("doc_id", "path", "file", "doi", "url")
_NOT_CONTENT = (*_NAMES_DOCUMENT, "fragment")


@dataclass(frozen=True)
class Found:
    kind: str  # email, kr_mobile, kr_resident_number, or the name of a pattern of kb.toml
    line: int


@dataclass(frozen=True)
class Settings:
    """The table [personal_data] of kb.toml.

    For N input characters and M matches, find_personal runs in O(N + M)
    with built-in patterns. With K user-supplied patterns it runs in
    O(K*N + M log K), with K <= MAX_PATTERNS, if each pattern runs in
    linear time. Each pattern is limited to LONGEST_PATTERN characters.
    """

    patterns: tuple[tuple[str, str], ...] = ()  # (name, regular expression)
    allowed: frozenset[tuple[str, str]] = frozenset()  # (source, document) that may hold personal data


def has_custom_patterns(table: object) -> bool:
    """Whether validating or scanning these settings may execute a user-supplied expression."""
    return isinstance(table, dict) and bool(table.get("patterns"))


def read_settings(table: object) -> Settings:
    """A setting that cannot be used is a ValueError that names it and quotes nothing of a pattern."""
    if not isinstance(table, dict):
        raise ValueError("[personal_data] is a table")
    patterns, allowed = table.get("patterns", {}), table.get("allowed", [])
    if not isinstance(patterns, dict):
        raise ValueError('[personal_data] patterns takes the form { <name> = "<regular expression>" }')
    if len(patterns) > MAX_PATTERNS:
        raise ValueError(f"[personal_data] patterns has more than {MAX_PATTERNS} entries")
    for name, pattern in patterns.items():
        if why := _unusable(pattern):
            raise ValueError(f"[personal_data] pattern {name!r} {why}")
    if not isinstance(allowed, list) or not all(isinstance(entry, dict) for entry in allowed):
        raise ValueError("write each allowed document as a table [[personal_data.allowed]]")
    documents = set()
    for entry in allowed:
        source, document, reason = entry.get("source"), entry.get("document"), entry.get("reason")
        if not (isinstance(source, str) and source and isinstance(document, str) and document):
            raise ValueError("each [[personal_data.allowed]] names a source and a document")
        if not (isinstance(reason, str) and reason.strip()):
            raise ValueError(f"[[personal_data.allowed]] for source {source!r}, document {document!r} has no reason")
        documents.add((source, document))
    return Settings(tuple(patterns.items()), frozenset(documents))


def _unusable(pattern: object) -> str:
    if not isinstance(pattern, str):
        return "is not a text"
    if len(pattern) > LONGEST_PATTERN:
        return f"is longer than {LONGEST_PATTERN} characters"
    try:
        compiled = re.compile(pattern)
    except (re.error, OverflowError, RecursionError):
        return "does not compile"
    return "matches the empty string" if compiled.match("") else ""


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


Match = tuple[int, int, str, str]  # start, end, kind, normalized value


def _verified_matches(
    matches: Iterator[re.Match[str]], kind: str,
    accepts: Callable[[re.Match[str]], bool], normalize: Callable[[str], str],
) -> Iterator[Match]:
    for match in matches:
        if accepts(match):
            yield match.start(), match.end(), kind, normalize(match.group())


def _match_streams(text: str, own: tuple[tuple[str, str], ...]) -> Iterator[Iterator[Match]]:
    if "@" in text:
        yield _verified_matches(_EMAIL.finditer(text), EMAIL, lambda match: _is_address(text, match), str.lower)
    if _NUMERIC_CANDIDATE.has_match(text):
        yield _verified_matches(_MOBILE.finditer(text), KR_MOBILE, _is_mobile, _digits)
        yield _verified_matches(_RESIDENT.finditer(text), KR_RESIDENT, _is_resident, _digits)
    yield from (_configured_matches(text, name, pattern) for name, pattern in own)


def _matches(text: str, own: tuple[tuple[str, str], ...]) -> Iterator[Match]:
    return chain.from_iterable(_match_streams(text, own))


def _configured_matches(text: str, name: str, pattern: str) -> Iterator[Match]:
    for match in re.finditer(pattern, text):
        if value := match.group():
            yield match.start(), match.end(), name, value


def has_configured_match(text: str, own: tuple[tuple[str, str], ...]) -> bool:
    return any(next(_configured_matches(text, name, pattern), None) is not None for name, pattern in own)


def find_personal(text: str, own: tuple[tuple[str, str], ...] = ()) -> list[Found]:
    found = []
    pos, line = 0, 1
    for start, _, kind, _ in merge(*_match_streams(text, own)):
        line += text.count("\n", pos, start)
        pos = start
        found.append(Found(kind, line))
    return found


def values_by_kind(text: str, own: tuple[tuple[str, str], ...] = ()) -> set[tuple[str, str]]:
    """(kind, hash) of every different value."""
    return {(kind, hashlib.sha256(f"{kind}\0{value}".encode()).hexdigest()) for _, _, kind, value in _matches(text, own)}


def mask_personal(text: str, own: tuple[tuple[str, str], ...] = (), mask: str = "[REDACTED]") -> str:
    """Replace every personal-data match in `text` with `mask`, merging overlapping spans."""
    spans = sorted((start, end) for start, end, _, _ in _matches(text, own))
    if not spans:
        return text
    merged: list[tuple[int, int]] = [spans[0]]
    for start, end in spans[1:]:
        prev_start, prev_end = merged[-1]
        if start < prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    pieces: list[str] = []
    cursor = 0
    for start, end in merged:
        pieces.append(text[cursor:start])
        pieces.append(mask)
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def values_of(text: str, own: tuple[tuple[str, str], ...] = ()) -> set[str]:
    return {hashed for _, hashed in values_by_kind(text, own)}


def document_of(locator: Mapping[str, object]) -> str:
    """The document that a stored piece is cut from, as an allowed entry names it."""
    return next((str(locator[key]) for key in _NAMES_DOCUMENT if locator.get(key)), "")


def piece_texts(text: str, locator: Mapping[str, object]) -> list[str]:
    """What a stored piece holds of its document: its text, and the headings and fields of its locator."""
    return [text, *(value for key, value in locator.items() if key not in _NOT_CONTENT and isinstance(value, str))]


def looks_like(kind: str) -> str:
    return f"looks like {_LOOKS[kind]}" if kind in _LOOKS else f"matches the pattern {kind!r} of kb.toml"


def personal_notice(found: Sequence[tuple[str, str, int, str]], most: int = 5, patterns: tuple[tuple[str, str], ...] = ()) -> str:
    """Report only the location and kind of each find."""
    if not found:
        return ""
    places = []
    for _source, document, line, kind in found[:most]:
        doc_clean = " ".join(str(document).splitlines())
        if doc_clean and find_personal(doc_clean, patterns):
            doc_clean = ""
        places.append(f"{doc_clean} line {line}: {looks_like(kind)}" if doc_clean else f"line {line}: {looks_like(kind)}")
    joined = "; ".join(places)
    if (more := len(found) - most) > 0:
        joined += f"; {more} more"
    return f"not shown: {joined}"

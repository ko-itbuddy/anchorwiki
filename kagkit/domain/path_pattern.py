"""Which files a pattern of a pack means: `*`, `**`, `?`, `[ab]`, `[!a-z]` and `{ts,tsx}`.

`glob.translate` does this from Python 3.13 on, without `{}`. `fnmatch` lets `*` go into folders below.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache

_ANY, _IN_FOLDER, _ONE = "**", "*", "?"


@dataclass(frozen=True)
class _Set:
    signs: str
    ranges: tuple[tuple[str, str], ...]
    without: bool

    def has(self, sign: str) -> bool:
        inside = sign in self.signs or any(first <= sign <= last for first, last in self.ranges)
        return sign != "/" and inside is not self.without


@dataclass(frozen=True)
class _OneOf:
    ways: tuple[tuple[_Token, ...], ...]


@dataclass(frozen=True)
class _Text:
    text: str


_Token = str | _Set | _OneOf | _Text


def path_matches(path: str, pattern: str) -> bool:
    """A pattern without `/` is compared with the name of the file, any other one with the whole path."""
    path, pattern = path.replace("\\", "/"), pattern.replace("\\", "/")
    target = path if "/" in pattern else path.rpartition("/")[2]
    return len(target) in _ends(_tokens(pattern), target, {0})


def fault_in(pattern: str) -> str:
    """What makes a pattern match other files than its author means, else ""."""
    pattern = pattern.replace("\\", "/")
    if not pattern:
        return "it is empty"
    if pattern.count("{") != pattern.count("}"):
        return "`{` and `}` do not belong together"
    at = 0
    while (at := pattern.find("[", at)) >= 0:
        end = _end_of_set(pattern, at)
        if end < 0:
            return "`[` has no `]`"
        at = end + 1
    for piece in pattern.split("{")[1:]:
        inside = piece.partition("}")[0]
        if "," not in inside and ".." in inside:
            return f"write each value of `{{{inside}}}` with a comma between them"
    return ""


def _ends(tokens: Sequence[_Token], text: str, starts: set[int]) -> set[int]:
    """Where in the text the tokens can end when they begin at one of `starts`."""
    for token in tokens:
        if not starts:
            break
        if isinstance(token, _Text):
            starts = {at + len(token.text) for at in starts if text.startswith(token.text, at)}
        elif isinstance(token, _OneOf):
            starts = {end for way in token.ways for end in _ends(way, text, starts)}
        elif token == _ANY:
            starts = set(range(min(starts), len(text) + 1))
        elif token == _IN_FOLDER:
            starts = {end for at in starts for end in range(at, _folder_end(text, at) + 1)}
        else:
            starts = {at + 1 for at in starts if at < len(text) and (token.has(text[at]) if isinstance(token, _Set) else text[at] != "/")}
    return starts


def _folder_end(text: str, at: int) -> int:
    end = text.find("/", at)
    return len(text) if end < 0 else end


@cache
def _tokens(pattern: str) -> tuple[_Token, ...]:
    found: list[_Token] = []
    at = 0
    while at < len(pattern):
        sign, end = pattern[at], at + 1
        if pattern.startswith("**", at):
            found.append(_ANY)
            end = at + 3 if pattern.startswith("/", at + 2) else at + 2
        elif sign in (_IN_FOLDER, _ONE):
            found.append(sign)
        elif sign == "[" and (close := _end_of_set(pattern, at)) >= 0:
            end = close + 1
            # A folder may really be called `[id]`, as in the routes of Next.js.
            found.append(_OneOf(((_set_of(pattern[at + 1:close]),), (_Text(pattern[at:end]),))))
        elif sign == "{" and len(parts := _parts_of(pattern, at)) > 1:
            end = at + 1 + sum(len(part) + 1 for part in parts)
            found.append(_OneOf(tuple(_tokens(part) for part in parts)))
        elif found and isinstance(found[-1], _Text):
            found[-1] = _Text(found[-1].text + sign)
        else:
            found.append(_Text(sign))
        at = end
    return tuple(found)


def _end_of_set(pattern: str, at: int) -> int:
    """The `]` that closes the set beginning at `at`; one that comes first is a sign of the set. -1 = none."""
    first = at + 2 if pattern[at + 1:at + 2] in ("!", "^") else at + 1
    return pattern.find("]", first + 1)


def _set_of(inside: str) -> _Set:
    without = inside[0] in "!^"
    rest = inside[1:] if without else inside
    signs, ranges, at = "", [], 0
    while at < len(rest):
        if rest[at + 1:at + 2] == "-" and at + 2 < len(rest):
            ranges.append((rest[at], rest[at + 2]))
            at += 3
        else:
            signs += rest[at]
            at += 1
    return _Set(signs, tuple(ranges), without)


def _parts_of(pattern: str, at: int) -> list[str]:
    """The texts between the commas of the `{...}` that begins at `at`; [] when it is not closed."""
    parts: list[str] = []
    depth, start = 0, at + 1
    for i in range(at, len(pattern)):
        if pattern[i] == "{":
            depth += 1
        elif pattern[i] == "}":
            depth -= 1
            if not depth:
                return [*parts, pattern[start:i]]
        elif pattern[i] == "," and depth == 1:
            parts.append(pattern[start:i])
            start = i + 1
    return []

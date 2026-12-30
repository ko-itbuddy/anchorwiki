"""Optional, pure text operations supplied by the native extension."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Iterator
from re import UNICODE, Pattern
from typing import Any

try:
    import kagkit_rs  # type: ignore[import-not-found]
except ImportError:
    kagkit_rs = None


class Scanner:
    def __init__(self, compiled: Pattern[str]) -> None:
        self.python = compiled
        self.native: Any = None
        pattern = compiled.pattern
        if kagkit_rs is not None and compiled.flags == UNICODE and pattern.isascii():
            try:
                self.native = kagkit_rs.Scanner(pattern)
            except ValueError:
                pass

    def spans(self, text: str) -> Iterator[tuple[int, int]]:
        if kagkit_rs is not None and self.native is not None and text.isascii():
            yield from self.native.spans(text)
        else:
            yield from (match.span() for match in self.python.finditer(text))

    def has_match(self, text: str) -> bool:
        if kagkit_rs is not None and self.native is not None and text.isascii():
            return bool(self.native.has_match(text))
        return self.python.search(text) is not None


def sha256_text(text: str) -> str:
    if kagkit_rs is not None:
        try:
            return str(kagkit_rs.sha256_text(text))
        except UnicodeEncodeError:
            pass
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def dump_lines(text: str) -> list[str]:
    if kagkit_rs is not None:
        try:
            return list(kagkit_rs.dump_lines(text))
        except UnicodeEncodeError:
            pass
    lines = text.split("\n")
    if not lines[-1]:
        lines.pop()
    return lines


def plain_values(text: str) -> list[Any] | None:
    if kagkit_rs is not None and text.isascii() and (parsed := kagkit_rs.plain_values(text)) is not None:
        values: list[Any] = json.loads(parsed)
        return values
    return None


def identifier_parts(text: str) -> list[str] | None:
    # Python also treats the ASCII information separators as whitespace.
    if kagkit_rs is None or not text.isascii() or any(ch in text for ch in "\v\x1c\x1d\x1e\x1f"):
        return None
    return list(kagkit_rs.split_identifier(text))


def normalize_nfc(text: str) -> str:
    # The runtime and the extension can implement different Unicode versions.
    return text if text.isascii() else unicodedata.normalize("NFC", text)


def text_tokens(text: str) -> list[str] | None:
    if kagkit_rs is not None:
        try:
            return list(kagkit_rs.tokenize_text(text))
        except UnicodeEncodeError:
            pass
    return None


def bash_commands(text: str) -> tuple[list[str], list[str]] | None:
    if kagkit_rs is None:
        return None
    try:
        parsed = kagkit_rs.bash_commands(text)
    except UnicodeEncodeError:
        return None
    if parsed is None:
        raise ValueError("invalid shell syntax")
    commands, redirects = parsed
    return list(commands), list(redirects)

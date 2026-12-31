"""Read local code references and fenced blocks in documentation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Reference:
    path: str
    line: int
    document_line: int


def _reference(token: str, line: int, files: Mapping[str, int]) -> Reference | None:
    token = token.rstrip(".").strip("`<>()[]{}\"'*,;")
    if "](" in token:
        token = token.rpartition("](")[2]
    path, colon, number = token.rpartition(":")
    if not colon or not number.isascii() or not number.isdecimal() or len(number) > 9:
        return None
    path = path.removeprefix("./")
    if not path or "\\" in path or ":" in path or path.startswith("/") or ".." in path.split("/"):
        return None
    at = int(number)
    stem, dot, extension = path.rsplit("/", 1)[-1].rpartition(".")
    if stem and dot and extension and 0 < at <= files.get(path, 0):
        return Reference(path, at, line)
    return None


def inspect(text: str, files: Mapping[str, int], *, max_refs: int = 128) -> tuple[list[Reference], int | None]:
    found: list[Reference] = []
    fence: tuple[str, int, int] | None = None
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip(" ")
        if stripped and len(line) - len(stripped) <= 3 and stripped[0] in "`~":
            char = stripped[0]
            size = len(stripped) - len(stripped.lstrip(char))
            rest = stripped[size:]
            if size >= 3:
                if fence is None and (char != "`" or char not in rest):
                    fence = char, size, number
                    continue
                if fence and char == fence[0] and size >= fence[1] and not rest.strip():
                    fence = None
                    continue
        if fence is None and files and len(found) < max_refs:
            for token in line.split():
                if reference := _reference(token, number, files):
                    found.append(reference)
                    if len(found) == max_refs:
                        break
    return found, fence[2] if fence else None

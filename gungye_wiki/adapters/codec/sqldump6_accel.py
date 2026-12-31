"""Optional native helpers for the sqldump-6 codec."""

from __future__ import annotations

import json
from typing import Any

try:
    import gungye_wiki_rs  # type: ignore[import-not-found]
except ImportError:
    gungye_wiki_rs = None


def dump_lines(text: str) -> list[str]:
    if gungye_wiki_rs is not None:
        try:
            return list(gungye_wiki_rs.dump_lines(text))
        except UnicodeEncodeError:
            pass
    lines = text.split("\n")
    if not lines[-1]:
        lines.pop()
    return lines


def plain_values(text: str) -> list[Any] | None:
    if gungye_wiki_rs is not None and text.isascii() and (parsed := gungye_wiki_rs.plain_values(text)) is not None:
        values: list[Any] = json.loads(parsed)
        return values
    return None

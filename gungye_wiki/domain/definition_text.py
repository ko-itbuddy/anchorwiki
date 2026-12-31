"""The summary of a function or class that a tool writes: what it is, where it is, and what the comment above it says.

`function save in src/a.ts /** Stores the cart */`: the comment signs say whose words these are. No word is added to
them, because every word of a summary is searched.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

MOST_ALIKE = 8  # the same words above more definitions of one source tell none of them apart
_OPEN, _CLOSE = " /** ", " */"
_READ_BY = " (read by "


def plain_summary(kind: str, qualname: str, path: str) -> str:
    return f"{kind} {qualname} in {path}"


def route_summary(name: str, path: str, environment: str = "", read_by: str = "") -> str:
    """`read_by`: a program that is not ours. What its reading is worth is said where the row is shown, not searched."""
    return f"{name} in {path}" + (f" ({environment})" if environment else "") + (f"{_READ_BY}{read_by})" if read_by else "")


def program_behind(row: Mapping[str, Any]) -> str:
    """The program that is not ours and read this route, "" for every other row."""
    if row.get("type") != "route" or row.get("origin") != "extract":
        return ""
    _, found, program = str(row.get("summary") or "").rpartition(_READ_BY)
    return program.removesuffix(")") if found else ""


def with_comment(summary: str, comment: str) -> str:
    return f"{summary}{_OPEN}{comment}{_CLOSE}" if comment else summary


def comment_behind(plain: str, summary: str) -> str | None:
    """The comment in a summary that a tool wrote; None when these are the words of somebody else."""
    if summary == plain:
        return ""
    if summary.startswith(plain + _OPEN) and summary.endswith(_CLOSE):
        return summary[len(plain + _OPEN):-len(_CLOSE)]
    return None

"""The summary of a function or class that a tool writes: what it is, where it is, and what the comment above it says.

`function save in src/a.ts /** Stores the cart */`: the comment signs say whose words these are. No word is added to
them, because every word of a summary is searched.
"""

from __future__ import annotations

MOST_ALIKE = 8  # the same words above more definitions of one source tell none of them apart
_OPEN, _CLOSE = " /** ", " */"


def plain_summary(kind: str, qualname: str, path: str) -> str:
    return f"{kind} {qualname} in {path}"


def with_comment(summary: str, comment: str) -> str:
    return f"{summary}{_OPEN}{comment}{_CLOSE}" if comment else summary


def comment_behind(plain: str, summary: str) -> str | None:
    """The comment in a summary that a tool wrote; None when these are the words of somebody else."""
    if summary == plain:
        return ""
    if summary.startswith(plain + _OPEN) and summary.endswith(_CLOSE):
        return summary[len(plain + _OPEN):-len(_CLOSE)]
    return None

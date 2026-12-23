"""Text of a knowledge base as part of our own lines: it may say anything, but not in our name."""

from __future__ import annotations

import re

_UNSEEN = "[\u00ad\u200c\u200d]*"  # these are printed, and nobody sees them
_GRADES = "|".join(_UNSEEN.join(map(re.escape, grade)) for grade in ("confirmed", "tool-checked", "heuristic", "refuted"))
_GRADE = re.compile(rf"\[(?=(?:\s|{_UNSEEN[:-1]})*(?:{_GRADES}))", re.IGNORECASE)
_TAG = re.compile(r"<(?=[A-Za-z/!?])")
_TICK = "\u02cb"  # looks like a backtick and is none; a quote here would end the quotes of a command that holds the value
_ADDRESS = re.compile(r"https?://[^\s|<>`\"\\\[\]]+", re.IGNORECASE)


def told(text: object) -> str:
    """A grade in square brackets is said by this program only."""
    return _GRADE.sub("(", str(text))


def span(text: object) -> str:
    """For the place between two backticks, which one of its own would end."""
    return told(text).replace("`", _TICK)


def plain(text: object) -> str:
    """For Markdown outside backticks: no HTML, which could hide what follows, and no backtick left open."""
    out = _TAG.sub(r"\\<", told(text))
    return out.replace("`", _TICK) if out.count("`") % 2 else out


def address(url: str) -> str:
    """For a Markdown link; "" for what could end the link or is no address of the web."""
    return url.replace("(", "%28").replace(")", "%29") if _ADDRESS.fullmatch(url) else ""

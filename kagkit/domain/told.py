"""Text of a knowledge base as part of our own lines: it may say anything, but not in our name.

What Markdown would act on is written as a character reference and not behind a backslash of ours: a backslash that
the text brings itself would undo that.
"""

from __future__ import annotations

import re

_MARKS = "*_~`\\\\\u00ad\u200c\u200d"  # nobody sees these in a rendered word, or nobody sees them at all
_GRADES = "|".join(f"[{_MARKS}]*".join(map(re.escape, grade)) for grade in ("confirmed", "tool-checked", "heuristic", "refuted"))
_GRADE = re.compile(rf"\[(?=[\s{_MARKS}]*(?:{_GRADES}))", re.IGNORECASE)
_CODE = re.compile(r"(?<![`\\])`[^`]+`(?!`)")
_ACTIVE = re.compile(r"<(?=[A-Za-z/!?])|&(?=#?[0-9A-Za-z]+;)|`")
_TICK = "\u02cb"  # looks like a backtick and is none; a quote here would end the quotes of a command that holds the value
_INSTEAD = {"<": "&lt;", "&": "&amp;", "`": _TICK}
_ADDRESS = re.compile(r"https?://[^\s|<>`\"\\\[\]]+", re.IGNORECASE)


def told(text: object) -> str:
    """A grade in square brackets is said by this program only."""
    return _GRADE.sub("(", str(text))


def span(text: object) -> str:
    """For the place between two backticks, which one of its own would end."""
    return told(text).replace("`", _TICK)


def inert(text: str) -> str:
    """For Markdown outside backticks: no HTML and no character reference. A piece of code stays one, any other backtick could open one."""
    out, at = [], 0
    for code in _CODE.finditer(text):
        out += [_ACTIVE.sub(lambda m: _INSTEAD[m[0]], text[at:code.start()]), code[0]]
        at = code.end()
    return "".join(out) + _ACTIVE.sub(lambda m: _INSTEAD[m[0]], text[at:])


def plain(text: object) -> str:
    """A value of the KB outside backticks."""
    return inert(told(text))


def address(url: str) -> str:
    """For a Markdown link; "" for what could end the link or is no address of the web."""
    return url.replace("(", "%28").replace(")", "%29") if _ADDRESS.fullmatch(url) else ""

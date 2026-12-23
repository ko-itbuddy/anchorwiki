"""Text of a knowledge base as part of our own lines: it may say anything, but not in our name.

What Markdown would act on is written as a character reference and not behind a backslash of ours: a backslash that
the text brings itself would undo that.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

# Characters that are printed and that nobody sees, and the marks of Markdown that vanish from a rendered word.
_UNSEEN = "\u00ad\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0000-\U000e0fff"
_MARKS = "*_~`\\\\" + _UNSEEN
_GRADES = "|".join(f"[{_MARKS}]*".join(map(re.escape, grade)) for grade in ("confirmed", "tool-checked", "heuristic", "refuted"))
_GRADE = re.compile(rf"\[(?=[\s{_MARKS}]*(?:{_GRADES}))", re.IGNORECASE)
_CODE = re.compile(r"(?<![`\\])`[^`]+`(?!`)")
_ACTIVE = re.compile(r"<(?=[A-Za-z/!?])|&(?=#?[0-9A-Za-z]+;)|`|(?<=!)\[|(?<=\])[(\[]")
_TICK = "\u02cb"  # looks like a backtick and is none; a quote here would end the quotes of a command that holds the value
_INSTEAD = {"<": "&lt;", "&": "&amp;", "`": _TICK, "[": "&#91;", "(": "&#40;"}
_ADDRESS = re.compile(r"https?://[^\s|<>`\"\\\[\]]+", re.IGNORECASE)


def told(text: object) -> str:
    """A grade in square brackets is said by this program only."""
    return _GRADE.sub("(", str(text))


def span(text: object) -> str:
    """For the place between two backticks, which one of its own would end."""
    return told(text).replace("`", _TICK)


def inert(text: str) -> str:
    """For Markdown outside backticks: no HTML, no character reference, no picture and no link. A piece of code stays one, any other backtick could open one."""
    out, at = [], 0
    for code in _CODE.finditer(text):
        out += [_ACTIVE.sub(lambda m: _INSTEAD[m[0]], text[at:code.start()]), code[0]]
        at = code.end()
    return "".join(out) + _ACTIVE.sub(lambda m: _INSTEAD[m[0]], text[at:])


def plain(text: object) -> str:
    """A value of the KB outside backticks."""
    return inert(told(text))


def as_code(command: str) -> str:
    """A piece of code that shows a command as it is: its marks are longer than any run of backticks inside."""
    marks = "`" * (max(map(len, re.findall("`+", command)), default=0) + 1)
    return f"{marks}{command}{marks}"


def _one_line(text: str) -> str:
    # A backslash that the value has before the sign would undo ours.
    return re.sub(r"\\*\|", r"\\|", " ".join(text.splitlines())).strip()


def cell(text: object) -> str:
    """A value of the KB in a cell of a table or in a line."""
    return _one_line(plain(text))


def cell_code(text: object) -> str:
    """The same between backticks."""
    return _one_line(span(text))


def cell_note(text: str) -> str:
    """The same for a note of ours, whose values went through `told` when it was made."""
    return _one_line(inert(text))


def web_address(url: str) -> str:
    """"" for what could end a link or a cell, or is no address of the web."""
    return url if _ADDRESS.fullmatch(url) else ""


def address(url: str) -> str:
    """For a Markdown link."""
    return web_address(url).replace("(", "%28").replace(")", "%29")


_WORDS = frozenset({"label", "summary", "name", "name_when_linked", "says", "question", "owner", "default", "detail", "read_error", "warnings", "about", "found_by"})


def told_in_json(value: Any, words: bool = False) -> Any:
    """What a KB says in words forges no grade in JSON either. Ids, places, addresses and quoted originals stay as they are."""
    if isinstance(value, Mapping):
        return {key: told_in_json(one, key in _WORDS) for key, one in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(told_in_json(one, words) for one in value)
    return told(value) if words and isinstance(value, str) else value

"""Text of a knowledge base as part of our own lines: it may say anything, but not in our name.

What Markdown would act on is written as a character reference and not behind a backslash of ours: a backslash that
the text brings itself would undo that.
"""

from __future__ import annotations

import functools
import re
import unicodedata
from collections.abc import Mapping
from typing import Any

from gungye_wiki.domain.redaction import holds_value, mask_values
from gungye_wiki.domain.shell_words import in_powershell, quoted

# Characters that are printed and that nobody sees, and the marks of Markdown that vanish from a rendered word.
_UNSEEN = "\u00ad\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0000-\U000e0fff"
_MARKS = "*_~`\\\\" + _UNSEEN
_GRADES = "|".join(f"[{_MARKS}]*".join(map(re.escape, grade)) for grade in ("confirmed", "tool-checked", "heuristic", "refuted"))


@functools.cache
def _pattern_grade() -> re.Pattern[str]:
    """Compiled at the first text that is told: its wide ranges of characters take long to compile."""
    return re.compile(rf"\[(?=[\s{_MARKS}]*(?:{_GRADES}))", re.IGNORECASE)


_CODE = re.compile(r"(?<![`\\])`[^`]+`(?!`)")
_ACTIVE = re.compile(r"<(?=[A-Za-z/!?])|&(?=#?[0-9A-Za-z]+;)|`|(?<=!)\[|(?<=\])[(\[]")
_TICK = "\u02cb"  # looks like a backtick and is none; a quote here would end the quotes of a command that holds the value
_INSTEAD = {"<": "&lt;", "&": "&amp;", "`": _TICK, "[": "&#91;", "(": "&#40;"}
# "[name]: address" at the start of a line, or its end when the name began on the line before.
_DEFINES = re.compile(r"((?:(?:\s|>|[-*+]\s|\d+[.)]\s)*\[)?(?:[^\[\]\\]|\\.)*\]):")
_HEADING = re.compile(r"\A((?:\s|>|[-*+]\s|\d+[.)]\s)*)#")
_ADDRESS = re.compile(r"https?://[^\s|<>`\"\\\[\]]+", re.IGNORECASE)


def told(text: object) -> str:
    """A grade in square brackets is said by this program only."""
    return _pattern_grade().sub("(", str(text))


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


def in_text(text: object) -> str:
    """A value of the KB in a text that a terminal shows and that somebody may paste into Markdown.

    As it is; between backticks when Markdown would act on it, so that `GET /users/<id>` keeps its letters in both.
    """
    said = told(text)
    return said if starts_line(said) == said else f"`{span(said)}`"


def to_copy(option: str, value: str, instead: str) -> str:
    """An option with its value as a piece of code in Markdown, the value as it is, or the words `instead`.

    Some copy the marks too, and a shell runs what stands between backticks: a backtick in the value would end
    that, inside quotes as well, and the rest of the value would run. A line end would end the piece of code.
    """
    if "`" in value or not value.isprintable() or holds_value(value):
        return instead
    return f"`{option} {quoted(value)}`{in_powershell(value)}"


def option_in_text(option: str, value: str, instead: str) -> str:
    """The same for a text that a terminal shows, like `in_text`, at the end of an entry.

    A backtick alone does nothing there, and without marks round it the command is right for a shell.
    """
    if holds_value(value):
        return instead
    said = f"{option} {quoted(value)}{in_powershell(value)}"
    bare = said.replace("`", "")
    return said if inert(bare) == bare else to_copy(option, value, instead)


def one_line(text: object) -> str:
    """For a message: a line end in a name would let it write a line of its own."""
    return " ".join(str(text).splitlines())


def has_control(value: object) -> bool:
    """Whether a text, or a text anywhere in a JSON value, holds a sign that moves the cursor or ends a line. A tab does neither."""
    if isinstance(value, str):
        return any(sign != "\t" and unicodedata.category(sign) in ("Cc", "Zl", "Zp") for sign in value)
    if isinstance(value, dict):
        return any(has_control(part) for pair in value.items() for part in pair)
    return isinstance(value, list) and any(has_control(part) for part in value)


def as_typed(text: object) -> str:
    """Words from a file of a wiki inside a line of ours: one line, values masked, and what cannot be seen written as its code."""
    said = one_line(mask_values(str(text)))
    if said.isprintable():
        return said
    return "".join(sign if sign.isprintable() else sign.encode("unicode_escape").decode("ascii") for sign in said)


def _one_line(text: str) -> str:
    # A backslash that the value has before the sign would undo ours.
    return re.sub(r"\\*\|", r"\\|", one_line(text)).strip()


def joined(rel: str, two_way: object) -> str:
    """How a relation stands between its two ends in a line of text. `rel` is already made fit for the line."""
    return f"↔ {rel} ↔" if two_way else f"--{rel}-->"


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


def starts_line(text: object) -> str:
    """A value of the KB that a line begins with: no heading, and no link defined that a text elsewhere in the answer could use."""
    line = _HEADING.sub(r"\1&#35;", plain(text), count=1)
    return _DEFINES.sub(r"\1&#58;", line, count=1) if _DEFINES.match(line) else line


def quotation(text: str, most: int, indent: str) -> list[str]:
    """The first lines of an original, word for word, so that a person can compare them.

    Nothing in them is Markdown or HTML: they stand in a fence that is longer than every row of backticks they hold.
    Each line has the mark of a quote as well, for whoever reads the text as it is: a terminal, or a model.
    """
    lines = text.splitlines()[:most]
    fence = "`" * max([3, *(len(row) + 1 for line in lines for row in re.findall("`+", line))])
    return [f"{indent}> {line}" for line in (fence, *lines, fence)]


def address(url: str) -> str:
    """For a Markdown link."""
    return web_address(url).replace("(", "%28").replace(")", "%29")


NEXT_IN_JSON = "after the value of next in the JSON answer"
_WORDS = frozenset({"label", "summary", "name", "name_when_linked", "says", "question", "owner", "default", "detail", "not_shown", "read_error", "warnings", "about", "found_by"})


def told_in_json(value: Any, words: bool = False) -> Any:
    """What a KB says in words forges no grade in JSON either. Ids, places, addresses and quoted originals stay as they are."""
    if isinstance(value, Mapping):
        return {key: told_in_json(one, key in _WORDS) for key, one in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(told_in_json(one, words) for one in value)
    return told(value) if words and isinstance(value, str) else value

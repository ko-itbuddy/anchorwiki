"""What a short piece of text is made of: a number, a commit, a word in any case."""

from __future__ import annotations

from datetime import date
from itertools import takewhile

_HEX = frozenset("0123456789abcdef")
# Letters that a careless comparison takes for `i`, and that `casefold` keeps apart from it.
_I = str.maketrans({"\N{LATIN CAPITAL LETTER I WITH DOT ABOVE}": "i", "\N{LATIN SMALL LETTER DOTLESS I}": "i"})


def is_number(text: str, longest: int | None = None) -> bool:
    """Only the digits 0 to 9: `isdigit` alone also takes those of other scripts, and `²`."""
    return text.isascii() and text.isdigit() and (longest is None or len(text) <= longest)


def is_hex(text: str, shortest: int, longest: int | None = None) -> bool:
    """Small hexadecimal digits, as git and `hashlib` write them. Without `longest`: exactly `shortest` of them."""
    return shortest <= len(text) <= (longest or shortest) and _HEX.issuperset(text)


def is_commit(text: str) -> bool:
    """The whole name of a commit: SHA-1 or SHA-256."""
    return is_hex(text, 40) or is_hex(text, 64)


def is_word(text: str, also: str = "_") -> bool:
    """Letters, digits and the signs of `also`, at least one of them."""
    return bool(text) and all(c.isalnum() or c in also for c in text)


def leading_word(text: str) -> str:
    """The letters, digits and `_` that a text begins with."""
    return "".join(takewhile(is_word, text))


def begins_with(name: str, words: tuple[str, ...]) -> bool:
    """Whether a name of code begins with one of these words: with `find` do `find` and `findByName`, not `finder`."""
    return any(name.startswith(w) and (name == w or name[len(w)].isupper()) for w in words)


def at_humps(name: str, sign: str) -> str:
    """`baseUrl` as `base-Url`: `sign` in front of every capital letter behind a small one or a digit."""
    return "".join(sign + c if c.isupper() and (b.islower() or b.isdigit()) else c for b, c in zip(" " + name, name))


def in_any_case(text: str) -> str:
    """To compare with a small ASCII word so that no letter that only looks like another one passes a guard."""
    return text.translate(_I).casefold()


def is_date(text: str) -> bool:
    """A day of the calendar, written `2026-01-31`."""
    try:
        return len(text) == 10 and text[4] == text[7] == "-" and bool(date.fromisoformat(text))
    except ValueError:
        return False


def is_ticket_key(text: str) -> bool:
    """`SHOP-12`, in capital letters."""
    project, dash, number = text.partition("-")
    return bool(dash) and is_number(number) and project.isascii() and project[:1].isalpha() and project.replace("_", "A").isalnum() and project == project.upper()


def without_line(place: str) -> str:
    """`src/a.py:12` as `src/a.py`."""
    path, colon, line = place.rpartition(":")
    return path if colon and is_number(line) else place

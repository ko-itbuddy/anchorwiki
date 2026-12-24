"""What a short piece of text is made of: a number, a commit, a word in any case."""

from __future__ import annotations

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


def in_any_case(text: str) -> str:
    """To compare with a small ASCII word so that no letter that only looks like another one passes a guard."""
    return text.translate(_I).casefold()

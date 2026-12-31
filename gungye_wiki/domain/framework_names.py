"""Table names that a framework gives when the code names none. These are documented rules, not
guesses; a word whose plural the short rules below do not settle has no answer."""

from __future__ import annotations

from collections.abc import Callable

_SMALL = "abcdefghijklmnopqrstuvwxyz"
_LOWER, _UPPER, _DIGITS = frozenset(_SMALL), frozenset(_SMALL.upper()), frozenset("0123456789")
_IRREGULAR = {
    "person": "people", "child": "children", "man": "men", "woman": "women", "tooth": "teeth", "foot": "feet",
    "mouse": "mice", "status": "statuses", "alias": "aliases", "analysis": "analyses", "category": "categories",
}
_SAME = frozenset("equipment information news series species sheep fish deer rice police metadata feedback software".split())
# Endings with exceptions in the inflector that Laravel uses; a single `s` at the end is one too.
_DOUBTFUL = tuple("f fe o z us is as os um on ex ix ice people data media child man person".split())


def _underscored(name: str, splits: Callable[[str, str], bool]) -> str:
    """`name` with `_` before each upper-case letter, the first aside, that `splits` picks by the
    letter before it and the letter after it."""
    return "".join(
        f"_{c}" if at and c in _UPPER and splits(name[at - 1], name[at + 1:at + 2]) else c
        for at, c in enumerate(name))


def plural(word: str) -> str:
    """English plural of one lower-case word; "" when the ending has exceptions."""
    if word in _SAME:
        return word
    if word in _IRREGULAR:
        return _IRREGULAR[word]
    if word.endswith(("tion", "sion", "person")) and word != "person":
        return f"{word}s" if word.endswith("ion") else ""
    one_s = len(word) > 1 and word.endswith("s") and not word.endswith("ss")
    if not word or not _LOWER.issuperset(word) or one_s or word.endswith(_DOUBTFUL):
        return ""
    if len(word) > 1 and word.endswith("y") and word[-2] not in "aeiou":
        return f"{word[:-1]}ies"
    return f"{word}es" if word.endswith(("ss", "x", "ch", "sh")) else f"{word}s"


def laravel_snake(name: str) -> str:
    """`Str::snake`: an underscore before every upper-case letter but the first."""
    return _underscored(name, lambda before, after: True).lower()


def laravel_table(class_name: str) -> str:
    """Table of an Eloquent model without `$table`; "" when the plural is not settled."""
    head, sep, last = laravel_snake(class_name).rpartition("_")
    many = plural(last)
    return f"{head}{sep}{many}" if many else ""


def laravel_pivot(one: str, other: str) -> str:
    """Table between two models of `belongsToMany` that names none."""
    return "_".join(sorted((laravel_snake(one), laravel_snake(other))))


def spring_physical(name: str) -> str:
    """The name Spring Boot's default strategy makes of a JPA table name; "" when versions differ."""
    if any(c in _UPPER and (before.isdecimal() or before in _LOWER and after.isdecimal())
           for before, c, after in zip(name, name[1:], [*name[2:], ""])):
        return ""
    return _underscored(name.replace(".", "_"), lambda before, after: before in _LOWER and after in _LOWER).lower()


def flask_table(class_name: str) -> str:
    """Table of a Flask-SQLAlchemy model without `__tablename__`: the class name in snake case."""
    words = _underscored(class_name, lambda before, after: before in _LOWER | _DIGITS or after in _LOWER)
    return words.lower().lstrip("_")


def django_table(app_label: str, class_name: str) -> str:
    """Table of a Django model without `db_table`; "" when the server's limit would shorten it."""
    name = f"{app_label}_{class_name.lower()}"
    return name if len(name.encode("utf-8")) <= 63 else ""


def typeorm_table(class_name: str) -> str:
    """Table of a TypeORM entity without a name, by `DefaultNamingStrategy`: words split at every
    capital letter that follows a small letter, or that a small letter follows."""
    return _underscored(
        class_name, lambda before, after: before in _LOWER | _DIGITS or before in _UPPER and after in _LOWER).lower()

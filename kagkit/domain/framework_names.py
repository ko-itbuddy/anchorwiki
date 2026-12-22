"""Table names that a framework gives when the code names none. These are documented rules, not
guesses; a word whose plural the short rules below do not settle has no answer."""

from __future__ import annotations

import re

_IRREGULAR = {
    "person": "people", "child": "children", "man": "men", "woman": "women", "tooth": "teeth", "foot": "feet",
    "mouse": "mice", "status": "statuses", "alias": "aliases", "analysis": "analyses", "category": "categories",
}
_SAME = frozenset("equipment information news series species sheep fish deer rice police metadata feedback software".split())
# Endings with exceptions in the inflector that Laravel uses.
_DOUBTFUL = re.compile(r"(f|fe|o|z|us|is|as|os|um|on|ex|ix|ice|people|data|media|child|man|person|[^s]s)$")


def plural(word: str) -> str:
    """English plural of one lower-case word; "" when the ending has exceptions."""
    if word in _SAME:
        return word
    if word in _IRREGULAR:
        return _IRREGULAR[word]
    if word.endswith(("tion", "sion", "person")) and word != "person":
        return f"{word}s" if word.endswith("ion") else ""
    if not re.fullmatch(r"[a-z]+", word) or _DOUBTFUL.search(word):
        return ""
    if re.search(r"[^aeiou]y$", word):
        return f"{word[:-1]}ies"
    return f"{word}es" if re.search(r"(ss|x|ch|sh)$", word) else f"{word}s"


def laravel_snake(name: str) -> str:
    """`Str::snake`: an underscore before every upper-case letter but the first."""
    return re.sub(r"(.)(?=[A-Z])", r"\1_", name).lower()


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
    if re.search(r"\d[A-Z]|[a-z][A-Z]\d", name):
        return ""
    return re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", "_", name.replace(".", "_")).lower()


def flask_table(class_name: str) -> str:
    """Table of a Flask-SQLAlchemy model without `__tablename__`: the class name in snake case."""
    return re.sub(r"((?<=[a-z0-9])[A-Z]|(?!^)[A-Z](?=[a-z]))", r"_\1", class_name).lower().lstrip("_")


def django_table(app_label: str, class_name: str) -> str:
    """Table of a Django model without `db_table`; "" when the server's limit would shorten it."""
    name = f"{app_label}_{class_name.lower()}"
    return name if len(name.encode("utf-8")) <= 63 else ""


def typeorm_table(class_name: str) -> str:
    """Table of a TypeORM entity without a name, by `DefaultNamingStrategy`: words split at every
    capital letter that follows a small letter, or that a small letter follows."""
    split = re.sub(r"([A-Z])([A-Z])([a-z])", r"\1_\2\3", class_name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", split).lower()

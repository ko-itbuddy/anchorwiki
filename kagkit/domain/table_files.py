"""Which files hold the rows of a table. Everything that knows such a file by its name asks here.

The name of a file is its way from the folder of the files on, with `/` on every system and without the ending."""

from __future__ import annotations

from collections.abc import Iterable

ENDING = ".sql"


def path_of(name: str) -> str:
    """Where the file of this name lies, from the folder of the files on."""
    return f"{name}{ENDING}"


def name_of(path: str) -> str | None:
    """The other way round. None: it is no file with rows."""
    return path.removesuffix(ENDING) if path.endswith(ENDING) and "/" not in path else None


def table_of(name: str) -> str:
    """The table whose rows a file of this name holds, whether this version knows that table or not."""
    return name


def by_table(names: Iterable[str]) -> dict[str, list[str]]:
    """Table -> the names of its files among these, in their order."""
    found: dict[str, list[str]] = {}
    for name in sorted(names):
        found.setdefault(table_of(name), []).append(name)
    return found


def in_git(table: str) -> tuple[str, ...]:
    """The places, from the folder of the files on, where git looks for all files that the table ever had."""
    return (path_of(table),)

"""Which files hold the rows of a table. Everything that knows such a file by its name asks here.

The name of a file is its way from the folder of the files on, with `/` on every system and without the ending: `node` for the one
file of a table, `node/0a` for a part of one that is large (`domain/table_parts.py`)."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from itertools import product

NO_LINE = ("line is not canonical single-line INSERT; after a merge that git has stopped, run this: "
           "uv run scripts/migrate.py --merge --kb <dir>")
ENDING = ".sql"
IN_PARTS = frozenset({"sqldump-5", "sqldump-6"})  # the formats whose large tables lie in parts
DEEPEST = 2  # hex digits in the name of a part: 16 parts or 256
_HEX = "0123456789abcdef"


def path_of(name: str) -> str:
    """Where the file of this name lies, from the folder of the files on."""
    return f"{name}{ENDING}"


def name_of(path: str) -> str | None:
    """The other way round. None: it is no file with rows, as a copy in a folder below is none."""
    name = path.removesuffix(ENDING)
    _, *part = name.split("/")
    return name if name != path and (not part or len(part) == 1 and _is_part(part[0])) else None


def _is_part(said: str) -> bool:
    return 0 < len(said) <= DEEPEST and all(c in _HEX for c in said)


def table_of(name: str) -> str:
    """The table whose rows a file of this name holds, whether this version knows that table or not."""
    return name.partition("/")[0]


def digits_of(name: str) -> int:
    """How finely the table of this file is divided: 0 for the one file of a table."""
    return len(name.partition("/")[2])


def names_of(table: str, digits: int) -> tuple[str, ...]:
    """All files of a table that is divided so: each of them is there, also one without a row."""
    return tuple(f"{table}/{''.join(some)}" for some in product(_HEX, repeat=digits)) if digits else (table,)


def staged_as(path: str) -> str:
    """The name of this file in the journal of a write, which has no folders."""
    return path.replace("/", ".")


def name_staged(file: str) -> str | None:
    """The other way round: the name of the file that waits there. None: it is no file with rows."""
    return name_of(path_of(file.removesuffix(ENDING).replace(".", "/"))) if file.endswith(ENDING) else None


def by_table(names: Iterable[str]) -> dict[str, list[str]]:
    """Table -> the names of its files among these, in their order."""
    found: dict[str, list[str]] = {}
    for name in names:
        found.setdefault(table_of(name), []).append(name)
    return found


class NotWhole(ValueError):
    """A table of which a part is missing, or that is there twice."""


def fault(table: str, names: Collection[str], dump_format: str = "", *, merging: bool = False) -> str:
    """Why the files of these names are not one whole table ("" = they are). `dump_format`: of the wiki, "" where it does not matter.
    `merging`: git has stopped a merge there."""
    parts = sorted(name for name in names if name != table)
    if not parts:
        return ""
    if dump_format and dump_format not in IN_PARTS:
        return (f"{path_of(parts[0])} is a part of a table, and kb.toml names the format {dump_format}, which has none. "
                "Take kb.toml from git, or, when the move to a newer format was undone, take the folder away")
    finest = max(map(digits_of, parts))
    other = [name for name in names if digits_of(name) != finest]
    if other:
        return (f"the table {table} is there twice, in {path_of(other[0])} and divided otherwise in {path_of(next(n for n in parts if digits_of(n) == finest))}, "
                "as after a merge of a branch that has the table in parts and one that has not. Delete neither: each can hold rows that the other lacks. "
                + ("While the merge is not committed, uv run scripts/migrate.py --merge --kb <dir> joins the rows of both" if merging else
                   "No merge is open in git: one was committed like this, or a program that copies or writes these files still runs or was stopped. "
                   "When none runs any more, bring all files of the table back as they were, with git restore or from a copy"))
    if missing := [name for name in names_of(table, finest) if name not in set(parts)]:
        more = f" and {len(missing) - 1} more" if len(missing) > 1 else ""
        return f"{path_of(missing[0])}{more} is not there, a part of the table {table}: bring it back with git restore or from a copy"
    return ""


def refuse_faults(names: Iterable[str], dump_format: str = "", *, merging: bool = False) -> None:
    for table, some in by_table(names).items():
        if problem := fault(table, some, dump_format, merging=merging):
            raise NotWhole(problem)


def in_git(table: str) -> tuple[str, ...]:
    """The places, from the folder of the files on, where git looks for all files that the table ever had."""
    return path_of(table), table

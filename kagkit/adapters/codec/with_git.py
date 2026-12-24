"""What git knows about the dump files: one that is gone although it holds it, and whether git is writing just now."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from pathlib import Path

from kagkit.adapters.vcs.state_folder import tracked_once
from kagkit.domain.model import SIDE_SPECS, SourceUnreachableError
from kagkit.domain.stored_tables import REFERENCES

# Table -> the tables that each of its rows names, by a column that is never empty.
_NAMES = {table: {kind for kind, _ in columns.values() if kind not in ("item", table)} for table, columns in REFERENCES.items()}
_NAMES["chunk"] = {"source"}  # its parent is a chunk too
# The files whose lines begin with the key of a row, as "table:..."
_BY_KEY = ("row_time", "evidence", "review")


def _git_dir(base: Path) -> Path | None:
    """The folder where git keeps the repository that `base` lies in; found without starting git."""
    for folder in (base, *base.parents):
        mark = folder / ".git"
        if mark.is_dir():
            return mark
        if mark.is_file():
            said = mark.read_text(encoding="utf-8", errors="replace").strip()
            return (folder / said.removeprefix("gitdir: ")).resolve()
    return None


def refuse_while_git_writes(base: Path) -> None:
    git = _git_dir(base.resolve())
    if git is not None and (git / "index.lock").exists():
        raise ValueError(f"git is writing in this repository, so nothing was written: run this again when git has ended "
                         f"(if no git is running, delete {git / 'index.lock'})")


def _held_by_git(base: Path) -> set[str]:
    """The names of the dump files that git's index holds. None of them outside a repository that git may be asked about."""
    if not base.parent.is_dir():
        return set()
    try:
        names = tracked_once(base.parent) or []
    except SourceUnreachableError:  # a repository that the user has not accepted: no git is started there
        return set()
    prefix = f"{base.name}/"
    found = (name.removeprefix(prefix) for name in names if name.startswith(prefix))
    return {name for name in found if "/" not in name and name.endswith(".sql")}


class RowsGone(ValueError):
    """A file that had rows the last time is not there, and no git can say whether that was meant."""


def refuse_gone(base: Path, tables: Collection[str], files: Mapping[str, bytes] | None = None, had_rows: Collection[str] = ()) -> None:
    """ValueError for a file of a table that is not there and should be: an empty table is an empty file, or none from the start.

    `files` are the files that were read already; `had_rows`, the tables whose files had rows when they were read last. Git is asked only when a file is missing. Where git holds no dump file, the other files have to tell."""
    there = ({table: base / f"{table}.sql" for table in tables if (base / f"{table}.sql").is_file()} if files is None
             else {table: base / f"{table}.sql" for table in tables if table in files})
    missing = [table for table in tables if table not in there]
    if not missing:
        return
    if held := _held_by_git(base):
        for table in missing:
            if f"{table}.sql" in held:
                refuse_while_git_writes(base)  # git takes a file away for a moment while it writes it anew
                raise ValueError(f"{base / f'{table}.sql'} is not there although git holds it, so nothing was read or written: "
                                 "bring it back with git restore, or take it out with git rm if that was meant")
        return
    read = dict(files or {})
    for table in (t for t in missing if t not in SIDE_SPECS):
        key = f"VALUES ('{table}:".encode()
        for other, path in there.items():
            names_it = table in _NAMES.get(other, ()) and path.stat().st_size > 0
            if not names_it and other in _BY_KEY:
                names_it = key in (read[other] if other in read else read.setdefault(other, path.read_bytes()))
            if names_it:
                refuse_while_git_writes(base)
                raise ValueError(f"{base / f'{table}.sql'} is not there although {path.name} names rows of it, "
                                 "so nothing was read or written: put the file back")
    for table in (t for t in missing if t in had_rows):
        refuse_while_git_writes(base)
        raise RowsGone(f"{base / f'{table}.sql'} is not there although it had rows when it was read last, so nothing was read or written: "
                       "put the file back, or make an empty one if its rows are meant to be gone")

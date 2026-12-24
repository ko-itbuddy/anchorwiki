"""The journal of a write: the new files are staged beside the dumps, one rename of the COMMIT mark makes them count,
and whoever takes the lock next finishes a write that was stopped or throws away one that never counted."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Mapping
from pathlib import Path

from kagkit.adapters.vcs.state_folder import refuse_unknown_journal


def _fsync_write(path: Path, data: bytes) -> None:
    with path.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _journal_dir(base: Path) -> Path:
    return base.parent / ".state" / "dumps-journal"


def _is_plain(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


def _recover(base: Path, tables: tuple[str, ...], *, own: bool = False) -> None:
    """Finish a committed write, or throw away one that never committed. Caller holds the lock.

    `own` is for the write that this process has just staged; any other has to be from this machine."""
    dump_files = {f"{table}.sql" for table in tables}
    journal = _journal_dir(base)
    if not journal.is_dir():
        return
    commit = journal / "COMMIT"
    names = commit.read_text(encoding="utf-8").split() if _is_plain(commit) else []
    # All of it is looked at before anything moves: a KB from someone else can bring a journal.
    found = list(journal.iterdir())
    if not (
        all(_is_plain(path) for path in found)
        and {path.name for path in found} <= dump_files | {"COMMIT", "COMMIT.tmp"}
        and dump_files.issuperset(names)
    ):
        raise ValueError(
            f"{journal} is not what this program writes (a name that is no dump file, or a link); "
            "nothing was moved. If you do not know where it comes from, delete that folder"
        )
    if names and not own:
        refuse_unknown_journal(base.parent)
    for name in names:
        if (journal / name).is_file():
            os.replace(journal / name, base / name)
    shutil.rmtree(journal)


def _replace(
    base: Path, tables: tuple[str, ...], changed: Mapping[str, bytes], check: Callable[[Path], None] | None = None,
) -> None:
    # All-or-nothing: stage every file, commit with one rename, then move them into place.
    # A crash before COMMIT keeps the old set; after it, the next lock finishes the new set.
    journal = _journal_dir(base.resolve())
    journal.mkdir(parents=True)
    for name, data in changed.items():
        _fsync_write(journal / name, data)
    if check:  # sees the staged files; when it raises, none of them is taken
        try:
            check(journal)
        except BaseException:
            shutil.rmtree(journal)
            raise
    _fsync_write(journal / "COMMIT.tmp", "\n".join(changed).encode("utf-8"))
    os.replace(journal / "COMMIT.tmp", journal / "COMMIT")
    _recover(base.resolve(), tables, own=True)

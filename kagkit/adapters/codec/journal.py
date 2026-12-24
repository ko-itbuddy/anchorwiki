"""The journal of a write: the new files are staged beside the dumps, one rename of the COMMIT mark makes them count,
and whoever takes the lock next finishes a write that was stopped or throws away one that never counted."""

from __future__ import annotations

import os
import shutil
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from kagkit.adapters.codec.with_git import refuse_while_git_writes
from kagkit.adapters.vcs.state_folder import refuse_unknown_journal


def _fsync_write(path: Path, data: bytes) -> None:
    with path.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _journal_dir(base: Path) -> Path:
    return base.parent / ".state" / "dumps-journal"


def split(journal: Path, names: Iterable[str]) -> tuple[list[str], list[str]]:
    """The files of a committed write that are in their place already, and those that still wait: every one was staged before COMMIT."""
    arrived, waiting = list[str](), list[str]()
    for name in names:
        (waiting if (journal / name).is_file() else arrived).append(name)
    return arrived, waiting


def _is_plain(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


_TRIES = 40
_DELETED = "deleted_row.sql"
_NONE = "-"  # in COMMIT: there was no file


def _blob(data: bytes) -> str:
    from kagkit.adapters.store.stamps import blob_of  # here: only a write and the finishing of one need it, and it brings Peewee

    return blob_of(data)


def _content_id(path: Path) -> str:
    return _blob(path.read_bytes()) if path.is_file() else _NONE


def _ways_out(base: Path, journal: Path, names: list[str]) -> str:
    """What a person can do where the waiting write cannot be finished as it is."""
    arrived, waiting = split(journal, names)
    if not arrived or not waiting:
        return f"to keep the files as they are now, delete the folder {journal}, where the write waits, and make the change again"
    return (f"part of the write has arrived in {base} ({', '.join(arrived)}), the rest is only in {journal} ({', '.join(waiting)}). "
            "First way: put the changed file back as it was when the write was stopped, from git or a copy; the next command then finishes the "
            "write. If you delete that folder instead, the rest is lost, and a row that the write took from one file to another can be gone for good")


def _refuse_changed(base: Path, journal: Path, entries: list[list[str]]) -> None:
    """ValueError where finishing would write over what came since, or would leave a file of the write out.

    Each entry of COMMIT is a name with the content ids before and after; a name alone is of a program before these ids."""
    left = _ways_out(base, journal, [name for name, *_ in entries])
    for name, *ids in entries:
        if not ids:
            continue
        before, after = ids
        now = _content_id(base / name)
        if (journal / name).is_file():
            if now not in (before, after):
                raise ValueError(f"{base / name} changed after a write was stopped, so nothing was moved: {left}")
        elif now != after:
            raise ValueError(f"{base / name} is not what the stopped write made and its staged copy is gone, so nothing was moved: {left}")


def _move(staged: Path, target: Path) -> None:
    """Windows replaces no file that another program holds open: most hold it for a moment only."""
    for left in reversed(range(_TRIES)):
        try:
            os.replace(staged, target)
            return
        except PermissionError as exc:
            if not left:
                raise ValueError(f"{target} cannot be replaced, most often because another program holds it open ({exc.strerror}); "
                                 "the write is kept and the next command finishes it") from None
            time.sleep(0.05)


def _recover(base: Path, tables: tuple[str, ...], *, own: bool = False) -> None:
    """Finish a committed write, or throw away one that never committed. Caller holds the lock.

    `own` is for the write that this process has just staged; any other has to be from this machine."""
    dump_files = {f"{table}.sql" for table in tables}
    journal = _journal_dir(base)
    if not journal.is_dir():
        return
    commit = journal / "COMMIT"
    entries = [line.split() for line in commit.read_text(encoding="utf-8").splitlines() if line.strip()] if _is_plain(commit) else []
    names = [entry[0] for entry in entries]
    # All of it is looked at before anything moves: a KB from someone else can bring a journal.
    found = list(journal.iterdir())
    if not (
        all(_is_plain(path) for path in found)
        and {path.name for path in found} <= dump_files | {"COMMIT", "COMMIT.tmp"}
        and dump_files.issuperset(names)
        and all(len(entry) in (1, 3) for entry in entries)
    ):
        raise ValueError(
            f"{journal} is not what this program writes (a name that is no dump file, or a link); "
            "nothing was moved. If you do not know where it comes from, delete that folder"
        )
    if names and not own:
        refuse_unknown_journal(base.parent)
        refuse_while_git_writes(base)
        _refuse_changed(base, journal, entries)
    for name in names:  # in the order of COMMIT
        if (journal / name).is_file():
            _move(journal / name, base / name)
    shutil.rmtree(journal)


def _replace(
    base: Path, tables: tuple[str, ...], changed: Mapping[str, bytes], check: Callable[[Path], None] | None = None,
    known: Mapping[str, str] | None = None, *, restores: bool = False,
) -> None:
    """`known`: the content ids of the files as they are, for who has them already; one that is not named is not there.

    What was deleted is written before the rows leave their own files, and says that they live again only after they are back there
    (`restores`): so each row is in one of the two after every single file."""
    # All-or-nothing: stage every file, commit with one rename, then move them into place.
    # A crash before COMMIT keeps the old set; after it, the next lock finishes the new set.
    refuse_while_git_writes(base)
    changed = {name: changed[name] for name in sorted(changed, key=lambda name: (name == _DELETED) == restores)}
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
    held = [f"{name} {_content_id(base / name) if known is None else known.get(name, _NONE)} {_blob(data)}" for name, data in changed.items()]
    _fsync_write(journal / "COMMIT.tmp", "\n".join(held).encode("utf-8"))
    os.replace(journal / "COMMIT.tmp", journal / "COMMIT")
    _recover(base.resolve(), tables, own=True)

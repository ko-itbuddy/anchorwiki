"""Temporary folders that hold texts of a knowledge base or its sources, and are gone when the command is, also when it was killed.

Each has a file in the cache folder that its program keeps locked. A file that nobody locks belongs to a program that has
ended: the next command removes that folder.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from kagkit.adapters.cache._paths import default_cache_dir
from kagkit.adapters.file_lock import try_lock

PREFIXES = ("kag-view-", "kag-eval-", "kag-snapshot-")
_DAY = 24 * 60 * 60  # a folder without a file beside it: nobody can tell whether its program still runs
_held: dict[Path, tuple[IO[str], Path]] = {}


def _files() -> Path:
    return default_cache_dir() / "running"


def make_folder(prefix: str) -> Path:
    assert prefix in PREFIXES
    remove_left()
    folder = Path(tempfile.mkdtemp(prefix=prefix)).resolve()
    try:
        _files().mkdir(mode=0o700, parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(prefix="new-", dir=_files())
        file = os.fdopen(handle, "w", encoding="utf-8")
        ready = _files() / f"{folder.name}.held"
        if not try_lock(file):
            file.close()
            return folder
        file.write(str(folder))
        file.flush()
        os.replace(name, ready)  # only a file that is locked already gets the name that others look for
        _held[folder] = (file, ready)
    except OSError:
        pass  # no place for the file: the folder is still removed at the end of the command, or after a day
    return folder


def let_go(folder: Path) -> None:
    """The folder was removed, or its program gives it up."""
    if entry := _held.pop(folder, None):
        entry[1].unlink(missing_ok=True)
        entry[0].close()


@contextmanager
def passing_folder(prefix: str) -> Iterator[Path]:
    folder = make_folder(prefix)
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        let_go(folder)


def _is_ours(folder: Path) -> bool:
    """What a file names is only removed when it is a folder of this user that this program could have made."""
    try:
        return (
            folder.parent == Path(tempfile.gettempdir()).resolve() and folder.name.startswith(PREFIXES)
            and folder.is_dir() and not folder.is_symlink() and (os.name == "nt" or folder.lstat().st_uid == os.getuid())
        )
    except OSError:
        return False


def remove_left() -> bool:
    """Removes the folders of programs that have ended. False when one could not be removed."""
    whole, in_use = True, {folder.name for folder in _held}
    for file in _files().glob("*.held"):
        if file.stem in in_use:
            continue
        try:
            with file.open("r+", encoding="utf-8") as handle:
                if not try_lock(handle):
                    in_use.add(file.stem)
                    continue
                folder = Path(handle.read())
                if _is_ours(folder):
                    shutil.rmtree(folder, ignore_errors=True)
                    if folder.exists():
                        whole = False
                        continue
            file.unlink(missing_ok=True)
        except OSError:
            continue
    for prefix in PREFIXES:
        for folder in Path(tempfile.gettempdir()).resolve().glob(f"{prefix}*"):
            try:
                old = folder.name not in in_use and time.time() - folder.lstat().st_mtime > _DAY
            except OSError:
                continue
            if old and _is_ours(folder):
                shutil.rmtree(folder, ignore_errors=True)
                whole = whole and not folder.exists()
    return whole

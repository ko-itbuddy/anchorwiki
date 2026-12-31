"""Temporary folders that hold texts of a knowledge base or its sources, and are gone when the command is, also when it was killed.

Each has a file in the cache folder that its program keeps locked. A file that nobody locks belongs to a program that has
ended: the next command removes that folder.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import stat
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.system.file_lock import try_lock
from gungye_wiki.adapters.system.open_files import can_rename_open_file, deletes_open_files
from gungye_wiki.adapters.system.owner import belongs_to_me, files_have_owners

PREFIXES = ("kag-view-", "kag-eval-", "kag-snapshot-")
_NAME = re.compile(f"(?:{'|'.join(PREFIXES)})[a-z0-9_]{{8}}")  # as mkdtemp names them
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
        ready = _files() / f"{folder.name}.held"
        if not can_rename_open_file():  # who finds it before it is locked reads no folder in it
            handle, name = os.open(ready, os.O_CREAT | os.O_EXCL | os.O_WRONLY), str(ready)
        else:
            handle, name = tempfile.mkstemp(prefix="new-", dir=_files())
    except OSError:
        return folder  # no place for the file: the folder is still removed at the end of the command, or after a day
    file = os.fdopen(handle, "w", encoding="utf-8")
    try:
        if try_lock(file):
            file.write(str(folder))
            file.flush()
            if can_rename_open_file():
                os.replace(name, ready)  # only a file that is locked already gets the name that others look for
            _held[folder] = (file, ready)
            return folder
    except OSError:
        pass  # the same: a disk that is full or has no locks
    with contextlib.suppress(OSError):
        file.close()
    with contextlib.suppress(OSError):
        Path(name).unlink()
    return folder


def let_go(folder: Path) -> None:
    """The folder was removed, or its program gives it up."""
    if entry := _held.pop(folder, None):
        if not deletes_open_files():
            entry[0].close()
        with contextlib.suppress(PermissionError):  # the next command looks at it just now, and removes it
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
            folder.parent == Path(tempfile.gettempdir()).resolve() and _NAME.fullmatch(folder.name) is not None
            and folder.is_dir() and not is_link(folder) and belongs_to_me(folder.lstat())
        )
    except OSError:
        return False


def folders_of_others() -> list[Path]:
    """The temporary folders with the text of a wiki that another program of this user still uses, or that could not be removed. A
    `kag-snapshot-` is left out: it is a state of a repository, unpacked from git for as long as a command runs."""
    held = {folder.name for folder in _held}
    place = Path(tempfile.gettempdir()).resolve()
    return [folder for prefix in PREFIXES if prefix != "kag-snapshot-" for folder in sorted(place.glob(f"{prefix}*")) if folder.name not in held and _is_ours(folder)]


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
            in_use.add(file.stem)  # nobody can tell
    if not files_have_owners():  # nothing there tells a folder of mkdtemp from one that a person made
        return whole
    for prefix in PREFIXES:
        for folder in Path(tempfile.gettempdir()).resolve().glob(f"{prefix}*"):
            try:
                info = folder.lstat()
                old = folder.name not in in_use and time.time() - info.st_mtime > _DAY and stat.S_IMODE(info.st_mode) == 0o700
            except OSError:
                continue
            if old and _is_ours(folder):
                shutil.rmtree(folder, ignore_errors=True)
                whole = whole and not folder.exists()
    return whole

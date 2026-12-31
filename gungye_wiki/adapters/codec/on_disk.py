"""The files of the tables that lie in a folder."""

from __future__ import annotations

import stat
import time
from pathlib import Path

from gungye_wiki.domain.table_files import name_of, name_staged

_LOOKS, _PAUSE = 20, 0.01  # seconds


def files_in(base: Path) -> dict[str, Path]:
    """Name (`domain/table_files.py`) -> the file, in the order of the names. None is opened. A link among them is for the reader to
    refuse; a folder of parts that is one is refused here, for its files would look like ordinary ones."""
    try:
        st = base.lstat()
    except FileNotFoundError:
        return {}
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
        raise ValueError(f"{base.name} is a link; the parts of a table must lie in a folder of its own")
    refuse_linked(base)
    found = {}
    for path in (*base.glob("*.sql"), *base.glob("*/*.sql")):
        if (name := name_of(path.relative_to(base).as_posix())) is not None:
            found[name] = path
    for folder in {path.parent for path in found.values()} - {base}:
        refuse_linked(folder)
    return dict(sorted(found.items()))


def staged_in(journal: Path) -> dict[str, Path]:
    """The same for the files that wait in the journal of a write."""
    return {name: path for path in sorted(journal.glob("*.sql")) if (name := name_staged(path.name)) is not None}


def leads_away(folder: Path) -> bool:
    """Whether it is a link, also a junction of Windows, which is no symbolic link there. While a folder is being deleted, Windows says
    that it lies elsewhere: so that counts when it stays."""
    for left in reversed(range(_LOOKS)):
        if folder.resolve() == folder.parent.resolve() / folder.name:
            return False
        if left:
            time.sleep(_PAUSE)
    return True


def refuse_linked(folder: Path) -> None:
    if leads_away(folder):
        raise ValueError(f"{folder.name} is a link; the parts of a table must lie in a folder of its own")

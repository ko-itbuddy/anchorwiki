"""Whether a path is a link, of whatever kind this system has."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

_JUNCTION = 0xA0000003  # IO_REPARSE_TAG_MOUNT_POINT. Other tags are no links: a file that lies in a cloud, for one


def is_link(path: Path | os.DirEntry[str]) -> bool:
    """A symlink, or a junction of Windows, which Python takes for a folder."""
    if path.is_symlink():
        return True
    if os.name != "nt":
        return False
    try:
        # What the listing of the folder said: a folder that is just being deleted cannot be asked any more.
        found = path.stat(follow_symlinks=False) if isinstance(path, os.DirEntry) else os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return getattr(found, "st_reparse_tag", 0) == _JUNCTION


def all_below(folder: Path) -> Iterator[Path]:
    """All that lies in the folder, what is in a folder before the folder itself. A link is named and not entered."""
    for path in sorted(folder.iterdir()):
        if path.is_dir() and not is_link(path):
            yield from all_below(path)
        yield path

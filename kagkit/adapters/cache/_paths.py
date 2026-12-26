"""The cache folder of the user (`$KAG_CACHE_DIR` or `~/.cache/kag-harness`), and what a folder is called in it."""

from __future__ import annotations

import errno
import hashlib
import os
import unicodedata
from pathlib import Path

from kagkit.adapters.vcs.git_facts import once

NO_WRITING = (errno.EACCES, errno.EPERM, errno.EROFS)  # the folder can be read, and nothing can be written there


def default_cache_dir() -> Path:
    override = os.environ.get("KAG_CACHE_DIR")
    if override:
        return Path(override)
    return Path.home() / ".cache" / "kag-harness"


def _letters(name: str) -> str:
    """The same for all spellings that a disk may take for one name: large and small letters, and the two ways to write a Korean one."""
    return unicodedata.normalize("NFC", name).casefold()


def as_on_disk(folder: Path) -> Path:
    """The whole path of a folder in the spelling of the disk. macOS and Windows find it by others too, such as `Wiki` for `wiki`."""
    folder = folder.resolve()
    found = Path(folder.anchor)
    for name in folder.parts[1:]:
        try:
            names = os.listdir(found)
            if name not in names:
                name = next((other for other in names if _letters(other) == _letters(name) and (found / other).samefile(found / name)), name)
        except OSError:  # the folder above cannot be listed, or is not there
            pass
        found /= name
    return found


def kept_name(folder: Path) -> str:
    """Which folder it is, however its path is written: every cache of a wiki has this name."""
    spelled = once(("as on disk", folder), lambda: as_on_disk(folder))  # it lists every folder above
    return hashlib.sha256(str(spelled).encode("utf-8", "surrogateescape")).hexdigest()[:32]


def is_same(path: Path, folder: Path) -> bool:
    try:
        return path.samefile(folder)
    except OSError:
        return False

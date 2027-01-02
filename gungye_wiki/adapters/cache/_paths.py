"""The cache folder of the user (`$GUNGYE_WIKI_CACHE_DIR` or `~/.cache/gungye-wiki`), and what a folder is called in it."""

from __future__ import annotations

import errno
import functools
import hashlib
import os
import shutil
import stat
import sys
import unicodedata
from pathlib import Path

from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.system.owner import belongs_to_me, files_have_owners
from gungye_wiki.adapters.vcs.git_facts import once

NO_WRITING = (errno.EACCES, errno.EPERM, errno.EROFS)  # the folder can be read, and nothing can be written there


def private_folder(folder: Path) -> bool:
    """Whether only this user can have put something into `folder`."""
    if not files_have_owners():
        return True
    info = folder.lstat()
    return stat.S_ISDIR(info.st_mode) and belongs_to_me(info, 0o022)


def default_cache_dir() -> Path:
    override = os.environ.get("GUNGYE_WIKI_CACHE_DIR")
    if override:
        return Path(override)
    return Path.home() / ".cache" / "gungye-wiki"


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


def remove_inside(base: Path, path: Path) -> bool:
    """Deletes a file or folder that lies below `base`; True when it is gone. ValueError, with nothing deleted, for one that does not."""
    if is_link(path) or base.resolve() not in path.resolve().parents:
        raise ValueError(f"{path} does not lie in {base}, so it is not deleted")
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            return False
    return not os.path.lexists(path)


def is_same(path: Path, folder: Path) -> bool:
    try:
        return path.samefile(folder)
    except OSError:
        return False


@functools.cache
def _say_unused(folder: str) -> None:
    print(f"note: {folder} is not used as a cache: a link leads to it or above it", file=sys.stderr)


def link_stops_cache(folder: Path) -> bool:
    """Whether a link leads to the folder or above it. Then it is no cache, and that is said once."""
    if not any(is_link(part) for part in (folder, *folder.parents)):
        return False
    _say_unused(str(folder))
    return True

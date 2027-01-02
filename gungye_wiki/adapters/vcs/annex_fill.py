"""Puts the content git-annex keeps in the clone into a snapshot, where git committed only its name.

git-annex is never started and its filters stay off. Only the key that git committed names the object,
and what is copied is what the key's size and hash say.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from pathlib import Path

from gungye_wiki.domain.doc_formats import MOST_BYTES, READ_FROM_A_FILE, extension_of
from gungye_wiki.domain.stand_in import annex_key

_PIECE = 1 << 20
NOT_AS_COMMITTED: set[str] = set()  # files of a snapshot whose object holds other content than git committed


def fill(snapshot: Path, git_folder: Path, warn: Callable[[str], None]) -> None:
    """`git_folder`: the common git folder of the real clone."""
    held: dict[str, Path] | None = None
    if not (git_folder / "annex" / "objects").is_dir():
        return
    for file in _read_by_a_source(snapshot):
        named = annex_key(_committed_name(file))
        if not named:
            continue
        key, size, digest = named
        if held is None:
            held = _objects(git_folder)
        if size > MOST_BYTES or key not in held:
            continue
        if not _copy(held[key], file, size, digest):
            NOT_AS_COMMITTED.add(_named(file))
            warn(f"{file.relative_to(snapshot).as_posix()}: the content here is not what git committed; it is not read")


def _read_by_a_source(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return [folder] if extension_of(folder.name) in READ_FROM_A_FILE else []
    found: list[Path] = []
    for place, folders, files in os.walk(folder):  # links are not followed
        folders[:] = [name for name in folders if name != ".git"]
        found += [Path(place) / name for name in files if extension_of(name) in READ_FROM_A_FILE]
    return found


def _committed_name(file: Path) -> str:
    """The target of a link, or the text of a small file."""
    try:
        if file.is_symlink():
            return os.readlink(file)
        if file.stat().st_size > 4096:
            return ""
        return file.read_bytes().decode("utf-8", "replace")
    except OSError:
        return ""


def _objects(git_folder: Path) -> dict[str, Path]:
    """Key -> object. A link on the way that leads out of the git folder leaves its objects out."""
    top = git_folder.resolve() / "annex" / "objects"
    found: dict[str, Path] = {}
    if top.resolve() != top:
        return found
    for first in _folders(top):
        for second in _folders(first):
            for folder in _folders(second):
                object_file = folder / folder.name
                if object_file.is_file() and not object_file.is_symlink():
                    found[folder.name] = object_file
    return found


def _folders(place: Path) -> list[Path]:
    try:
        with os.scandir(place) as entries:
            return [Path(entry.path) for entry in entries if entry.is_dir(follow_symlinks=False)]
    except OSError:
        return []


def _named(file: Path) -> str:
    return str(file.parent.resolve() / file.name)


def not_as_committed(file: Path) -> bool:
    return _named(file) in NOT_AS_COMMITTED


def _copy(source: Path, file: Path, size: int, digest: str) -> bool:
    """Whether the bytes of `source` are the committed ones; only then do they take the place of `file`."""
    part = file.with_name(file.name + ".annex-part")
    hashed, written = hashlib.sha256(), 0
    try:
        with source.open("rb") as read, part.open("xb") as write:
            while written <= size and (piece := read.read(_PIECE)):
                hashed.update(piece)
                written += len(piece)
                write.write(piece)
        if written != size or hashed.hexdigest() != digest:
            return False
        os.replace(part, file)
        return True
    except OSError:
        return False
    finally:
        part.unlink(missing_ok=True)

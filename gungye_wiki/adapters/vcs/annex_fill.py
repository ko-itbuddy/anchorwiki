"""Puts the content git-annex keeps in the clone into a snapshot, where git committed only its name.

git-annex is never started and its filters stay off. Only the key that git committed names the object,
and what is copied is what the key's size and hash say.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

from gungye_wiki.domain.doc_formats import MOST_BYTES, READ_FROM_A_FILE, extension_of
from gungye_wiki.domain.not_seen import closed_name
from gungye_wiki.domain.stand_in import annex_key, names_annex_content

_PIECE = 1 << 20
WHY_LEFT: dict[str, tuple[str, bool]] = {}  # file of a snapshot -> why its stand-in was left, and whether that is a fault
READ_INSTEAD: dict[str, str] = {}  # folder of a snapshot -> the folder of the user that it stands for

_NOT_COMMITTED = "the content here is not what git committed; it is not read"
_NO_HASH = "the key of git-annex has no SHA256, so the content is not read"
_CLOSED = "names the content of a file that is closed by its name; it is not read"
_TOO_LARGE = f"larger than {MOST_BYTES // 1_000_000} MB, so it is not read"


def read_instead(snapshot: Path, folder: Path) -> None:
    READ_INSTEAD[str(snapshot.resolve())] = str(folder.resolve())


def real_place(folder: Path) -> str:
    """The folder that a person knows: never the one of a snapshot."""
    place = folder.resolve()
    for snapshot, real in READ_INSTEAD.items():
        if place.is_relative_to(snapshot):
            return (Path(real) / place.relative_to(snapshot)).as_posix()
    return place.as_posix()


def fill(snapshot: Path, git_folder: Path, warn: Callable[[str], None], tree: Path | None = None,
         copied: dict[str, tuple[Path, str]] | None = None, opens_by_name: bool = False) -> None:
    """`git_folder`: the common git folder of the real clone. `tree`: the whole snapshot that `snapshot` is part of.
    `copied`: by key, what earlier calls for this snapshot did.
    `opens_by_name`: a person allowed Markdown files of this source that a word in their name would close. Under
    another name, or in a folder that is not this source's, the same content stays closed."""
    if not (git_folder / "annex" / "objects").is_dir():
        return
    held: dict[str, Path] | None = None
    closed: set[str] | None = None
    copied = {} if copied is None else copied
    top = tree or snapshot
    for file in _read_by_a_source(snapshot):
        text = _committed_name(file)
        shown = file.relative_to(top).as_posix()
        if closed_name(shown, opens_by_name):
            continue
        if not (named := annex_key(text)):
            if names_annex_content(text):
                _leave(file, _NO_HASH)
            continue
        key, size, digest = named
        if held is None or closed is None:
            held, closed = _objects(git_folder), _closed_content(top, snapshot if opens_by_name else None)
        if digest in closed:
            _leave(file, _CLOSED)
            warn(f"{shown}: {_CLOSED}")
        elif size > MOST_BYTES:
            _leave(file, f"the content is here but {_TOO_LARGE}" if key in held else f"the content is {_TOO_LARGE}")
        elif key in held:
            first, why = copied.get(key) or (file, "")
            if key not in copied:
                why = _copy(held[key], file, size, digest)
                copied[key] = file, why
            elif not why and first != file:
                why = _link(first, file)
            if why:
                _leave(file, why, fault=True)
                warn(f"{shown}: {why}")


def _leave(file: Path, why: str, fault: bool = False) -> None:
    WHY_LEFT[_named(file)] = why, fault


def why_left(file: Path) -> str:
    """Why the content was not put in this place; "" when nothing but its absence kept it out."""
    return WHY_LEFT.get(_named(file), ("", False))[0]


def fault_left(file: Path) -> str:
    """`why_left`, when the content that is here could not be used."""
    why, fault = WHY_LEFT.get(_named(file), ("", False))
    return why if fault else ""


def _closed_content(tree: Path, allowed: Path | None) -> set[str]:
    """The hashes of what is kept in the annex for a file whose name closes it, anywhere in the tree."""
    found: set[str] = set()
    for place, folders, files in os.walk(tree):  # links are not followed
        folders[:] = [name for name in folders if name != ".git"]
        for name in files + [name for name in folders if (Path(place) / name).is_symlink()]:
            file = Path(place) / name
            opens = allowed is not None and file.is_relative_to(allowed)
            if closed_name(file.relative_to(tree).as_posix(), opens) and (named := annex_key(_committed_name(file))):
                found.add(named[2])
    return found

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


def _copy(source: Path, file: Path, size: int, digest: str) -> str:
    """Only the committed bytes take the place of `file`; "" then, and why not otherwise."""
    part = ""
    hashed, written = hashlib.sha256(), 0
    try:
        handle, part = tempfile.mkstemp(dir=file.parent, prefix=".annex-")
        with open(handle, "wb") as write, source.open("rb") as read:
            while written <= size and (piece := read.read(_PIECE)):
                hashed.update(piece)
                written += len(piece)
                write.write(piece)
        if written != size or hashed.hexdigest() != digest:
            return _NOT_COMMITTED
        os.replace(part, file)
        return ""
    except OSError as exc:
        return f"could not copy the content ({exc.strerror}); it is not read"
    finally:
        if part:
            Path(part).unlink(missing_ok=True)


def _link(first: Path, file: Path) -> str:
    """The same content under a further name: a hard link to the copy, or a copy where the system refuses a link."""
    part = ""
    try:
        handle, part = tempfile.mkstemp(dir=file.parent, prefix=".annex-")
        os.close(handle)
        os.unlink(part)
        try:
            os.link(first, part)
        except OSError:
            shutil.copyfile(first, part)
        os.replace(part, file)
        return ""
    except OSError as exc:
        return f"could not copy the content ({exc.strerror}); it is not read"
    finally:
        if part:
            Path(part).unlink(missing_ok=True)

"""A start that many tests share is built once in a test program; each test gets a folder of its own, copied from it."""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

_BUILT: dict[Callable[[Path], Any], tuple[tempfile.TemporaryDirectory, Any, list[Path]]] = {}


def copy_of(build: Callable[[Path], Any], into: Path) -> Any:
    """Puts what `build` makes into `into` and gives what it returned. `build` runs only the first time.

    What it makes is the same for every test. A file that names the folder it was built in, as git writes
    into `FETCH_HEAD`, names `into` in the copy.
    """
    if build not in _BUILT:
        folder = tempfile.TemporaryDirectory(prefix="built-once-")
        place = Path(folder.name).resolve()
        said = build(place)
        _BUILT[build] = folder, said, _naming_their_folder(place)
    folder, said, naming = _BUILT[build]
    place = Path(folder.name).resolve()
    shutil.copytree(place, into, symlinks=True, dirs_exist_ok=True)
    for name in naming:
        copy = into / name
        data = copy.read_bytes()
        for old, new in zip(_spellings(place), _spellings(into.resolve())):
            data = data.replace(old, new)
        copy.write_bytes(data)
    return said


def _spellings(place: Path) -> list[bytes]:
    """As the system writes the folder and, on Windows, as git does: with "/", and in its settings with each backslash doubled."""
    return [text.encode() for text in dict.fromkeys((str(place), place.as_posix(), str(place).replace("\\", "\\\\")))]


def _naming_their_folder(place: Path) -> list[Path]:
    """The files that hold the address of `place`, relative to it. An address in another spelling is refused."""
    found = []
    for path in place.rglob("*"):
        if path.is_file() and not path.is_symlink() and place.name.encode() in (data := path.read_bytes()):
            if data.count(place.name.encode()) != sum(map(data.count, _spellings(place))):
                raise AssertionError(f"a file of the shared start names its folder in a way a copy cannot follow: {path}")
            found.append(path.relative_to(place))
    return found

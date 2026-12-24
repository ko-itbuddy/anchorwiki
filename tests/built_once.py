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
        copy.write_bytes(copy.read_bytes().replace(str(place).encode(), str(into.resolve()).encode()))
    return said


def _naming_their_folder(place: Path) -> list[Path]:
    """The files that hold the address of `place`, relative to it. An address in another spelling is refused."""
    found = []
    for path in place.rglob("*"):
        if path.is_file() and not path.is_symlink() and place.name.encode() in (data := path.read_bytes()):
            if data.count(place.name.encode()) != data.count(str(place).encode()):
                raise AssertionError(f"a file of the shared start names its folder in a way a copy cannot follow: {path}")
            found.append(path.relative_to(place))
    return found

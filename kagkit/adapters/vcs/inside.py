"""Files that really lie in a folder. A folder from someone else can hold links to files of the user."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import Path


def is_inside(base: Path, path: Path) -> bool:
    return path.resolve().is_relative_to(base.resolve())


def inside(base: Path, paths: Iterable[Path]) -> Iterator[Path]:
    """The paths below the folder `base` that do not lead out of it when links are followed."""
    real = base.resolve()
    folders: dict[Path, bool] = {}
    for path in paths:
        folder = path.parent
        if folder not in folders:
            folders[folder] = folder.resolve().is_relative_to(real)
        if folders[folder] and (not path.is_symlink() or path.resolve().is_relative_to(real)):
            yield path

"""The files of the tables that lie in a folder."""

from __future__ import annotations

from pathlib import Path

from kagkit.domain.table_files import name_of


def files_in(base: Path) -> dict[str, Path]:
    """Name (`domain/table_files.py`) -> the file, in the order of the names. None is opened, and a link is among them: who reads refuses it."""
    return {name: path for path in sorted(base.glob("*.sql")) if (name := name_of(path.name)) is not None}

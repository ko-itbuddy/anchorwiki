"""Load the `.sql` files under a folder. Read-only."""

from __future__ import annotations

import os
from pathlib import Path

from gungye_wiki.adapters.ddl.orm_definitions import orm_kind
from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.domain.db_schema import Gap, Place
from gungye_wiki.domain.key_files import named

_SKIPPED_DIRS = frozenset(".git .venv node_modules vendor target build dist".split())
_MAX_BYTES = 5_000_000


def load_sql_files(source: str, root: str) -> tuple[dict[str, str], list[Gap]]:
    """Texts by relative path, and one gap for each file or folder that could not be read."""
    base = Path(root)
    files: dict[str, str] = {}
    gaps: list[Gap] = []

    def skip(path: Path, reason: str) -> None:
        gaps.append(Gap(reason, Place(path.relative_to(base).as_posix(), 1, 1, source)))

    for folder, directories, names in os.walk(
        base, onerror=lambda error: skip(Path(error.filename), "unreadable-directory")
    ):
        here = Path(folder)
        directories[:] = sorted(d for d in directories if d not in _SKIPPED_DIRS)
        for name in directories:
            if is_link(here / name):
                skip(here / name, "symlink")
        directories[:] = [d for d in directories if not is_link(here / d)]
        for name in sorted(names):
            path = here / name
            if path.suffix.lower() != ".sql" and not orm_kind(name):
                continue
            if path.is_symlink():
                skip(path, "symlink")
            elif named(path.relative_to(base).as_posix()):
                skip(path, "sensitive-name")
            else:
                try:
                    if path.stat().st_size > _MAX_BYTES:
                        skip(path, "too-large")
                    else:
                        files[path.relative_to(base).as_posix()] = path.read_text(encoding="utf-8-sig")
                except UnicodeDecodeError:
                    skip(path, "not-utf8")
                except OSError:
                    skip(path, "unreadable-file")
    return files, gaps

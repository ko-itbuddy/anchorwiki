"""Looks again whether a text is left in the files that Gungye Wiki keeps on this computer, and removes the older copies of a wiki."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Collection, Iterator
from contextlib import closing
from datetime import datetime
from pathlib import Path

from gungye_wiki.adapters.cache._paths import remove_inside
from gungye_wiki.adapters.system.any_link import is_link

_BLOCK = 1 << 20
_OF_A_WIKI = ("dumps", "snapshots", ".state", "questions.jsonl")  # beside kb.db and its side files
_COPIES = ("kb.db-recovery-*", "kb.db-legacy-*")


def files_of_wiki(kb_dir: Path) -> list[Path]:
    return [kb_dir / name for name in _OF_A_WIKI if (kb_dir / name).exists()] + sorted(kb_dir.glob("kb.db*"))


def older_copies(kb_dir: Path) -> list[Path]:
    """What a migration and a repair have kept of an earlier state. They hold what stood in the wiki then."""
    kept = kb_dir / ".state" / "backup"
    backups = [] if is_link(kept.parent) or is_link(kept) or not kept.is_dir() else sorted(kept.iterdir())
    return backups + database_copies(kb_dir)


def database_copies(kb_dir: Path) -> list[Path]:
    """The copies of the database that builds have set aside."""
    return sorted(path for pattern in _COPIES for path in kb_dir.glob(pattern))


def day_and_size(copy: Path) -> str:
    """For the person who decides whether it may go."""
    try:
        size = sum(file.stat().st_size for file in _under(copy))
        return f"{datetime.fromtimestamp(copy.lstat().st_mtime):%Y-%m-%d %H:%M}, {size / 1_000_000:.1f} MB"
    except OSError:
        return "date and size cannot be read"


def remove_older_copies(kb_dir: Path, agreed: Collection[Path]) -> list[Path]:
    """Those of `agreed` that are still there. One that was made after the question stays. The caller holds the lock of the wiki."""
    return [path for path in older_copies(kb_dir) if path in agreed and not remove_inside(kb_dir, path)]


def _under(root: Path) -> Iterator[Path]:
    if is_link(root):
        return
    if root.is_file():
        yield root
    elif root.is_dir():
        with os.scandir(root) as entries:
            below = sorted(Path(entry.path) for entry in entries)
        for path in below:
            yield from _under(path)


def _spellings(piece: str) -> set[bytes]:
    """As the files hold it: plain, and as JSON writes letters outside ASCII."""
    return {piece.encode("utf-8", "surrogatepass"), json.dumps(piece)[1:-1].encode("ascii")}


def _holds(path: Path, wanted: Collection[bytes]) -> bool:
    longest = max(map(len, wanted))
    tail = b""
    with path.open("rb") as stream:
        while block := stream.read(_BLOCK):
            block = tail + block
            if any(one in block for one in wanted):
                return True
            tail = block[-longest:]
    return False


def files_with(pieces: Collection[str], roots: Collection[Path]) -> tuple[list[Path], list[Path], int]:
    """(files that hold one of the pieces, places that could not be read, how many files were read)."""
    wanted = {spelled for piece in pieces for spelled in _spellings(piece)}
    found: list[Path] = []
    closed: list[Path] = []
    read = 0
    for root in roots if wanted else ():
        try:
            for path in _under(root):
                try:
                    if _holds(path, wanted):
                        found.append(path)
                    read += 1
                except FileNotFoundError:  # another command took its own file away meanwhile
                    continue
                except OSError:
                    closed.append(path)
        except OSError:
            closed.append(root)
    return found, closed, read


def passages_in(database: Path, source: str) -> dict[str, str] | None:
    """The passages of a source in the search database, None without one that can be read."""
    if not database.is_file():
        return None
    try:
        with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            return {str(key): str(text or "") for key, text in conn.execute("SELECT chunk_id, text FROM chunk WHERE source = ?", (source,))}
    except sqlite3.Error:
        return None

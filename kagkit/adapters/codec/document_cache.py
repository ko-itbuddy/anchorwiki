"""The derived pieces saved on this computer for one version of a document."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from contextlib import suppress
from pathlib import Path
from time import perf_counter
from typing import cast

from kagkit.adapters.cache._paths import private_folder
from kagkit.adapters.cache.view_cache import _owned_views
from kagkit.adapters.system.any_link import is_link
from kagkit.adapters.system.change_time import changed_ns
from kagkit.adapters.system.kind import system_name
from kagkit.adapters.system.owner import belongs_to_me, files_have_owners
from kagkit.adapters.vcs.git_env import run_git
from kagkit.domain.checks import LOCAL_DOCUMENTS, reviewed_chunk_ids
from kagkit.domain.model import Rows
from kagkit.domain.personal_data import document_of
from kagkit.domain.pieces import Piece
from kagkit.domain.signs import is_hex

_FORMAT = 1
_LIMIT = 32 * 1024 * 1024
_CACHE_BYTES = 64 * 1024 * 1024
_STRINGS = frozenset({"chunk_id", "source", "locator_json", "anchor_json", "text"})


def _valid_piece(piece: object, source: str, file: str) -> bool:
    if not isinstance(piece, dict) or piece.keys() != _STRINGS | {"parent_id"}:
        return False
    if not all(isinstance(piece[key], str) for key in _STRINGS) or piece["source"] != source or not piece["chunk_id"]:
        return False
    if piece["parent_id"] is not None and not isinstance(piece["parent_id"], str):
        return False
    locator, anchor = json.loads(piece["locator_json"]), json.loads(piece["anchor_json"])
    return (
        isinstance(locator, dict) and any(locator.get(key) == file for key in ("doc_id", "file", "doi"))
        and document_of(locator) == file and isinstance(anchor, dict)
    )


def _read_pieces(path: Path, version: str, source: str, file: str) -> list[Piece] | None:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > _LIMIT:
        return None
    with path.open("rb") as cached:
        raw = cached.read(_LIMIT + 1)
    if len(raw) > _LIMIT:
        return None
    header, _, payload = raw.partition(b"\n")
    if json.loads(header) != [_FORMAT, version, hashlib.sha256(payload).hexdigest()]:
        return None
    pieces = json.loads(payload)
    if not isinstance(pieces, list) or not all(_valid_piece(piece, source, file) for piece in pieces):
        return None
    return cast(list[Piece], pieces)


def _plain_blobs(root: Path, blobs: dict[str, str]) -> dict[str, str]:
    """Working tree filters and encodings can give different bytes for the same Git blob."""
    paths = list(blobs)
    for start in range(0, len(paths), 128):
        batch = paths[start:start + 128]
        attrs = run_git(root, ["check-attr", "-z", "filter", "working-tree-encoding", "ident", "--", *batch])
        fields = attrs.stdout.split(b"\0")
        if attrs.returncode or len(fields) != 9 * len(batch) + 1:
            return {}
        for path, _, value in zip(fields[0::3], fields[1::3], fields[2::3]):
            if value not in (b"unspecified", b"unset"):
                blobs.pop(os.fsdecode(path), None)
    return blobs


def _ready_folder(folder: Path, *, create: bool = False) -> Path | None:
    path = folder.absolute()
    if system_name() == "Darwin" and path.anchor == "/" and path.parts[1:2] in {("var",), ("tmp",), ("etc",)}:
        if Path("/", path.parts[1]).lstat().st_uid == 0:
            path = Path("/private", *path.parts[1:])
    if any(is_link(part) for part in (path, *path.parents)):
        return None
    rows = path.parent
    if rows.name == ".rows" and rows.exists() and not private_folder(rows):
        return None
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_dir() and private_folder(path) and (rows.name != ".rows" or private_folder(rows)):
        return path
    return None


def _document_entries(folder: Path, dir_fd: int | None = None) -> Iterator[tuple[Path, os.stat_result]]:
    with suppress(OSError):
        if dir_fd is None and is_link(folder):
            return
        for name in os.listdir(folder if dir_fd is None else dir_fd):
            if is_hex(name, 64, 64):
                path = folder / name
                with suppress(FileNotFoundError):
                    info = path.lstat() if dir_fd is None else os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
                    if stat.S_ISREG(info.st_mode):
                        yield path, info


def _evict_documents(folder: Path) -> None:
    with suppress(OSError):
        ready = _ready_folder(folder)
        if ready is None:
            return
        if not (hasattr(os, "O_DIRECTORY") and os.unlink in os.supports_dir_fd):
            _evict_entries(ready)
            return
        dir_fd = os.open(ready, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0))
        try:
            opened, expected = os.fstat(dir_fd), ready.lstat()
            if (opened.st_dev, opened.st_ino) != (expected.st_dev, expected.st_ino):
                return
            if not files_have_owners() or belongs_to_me(opened, 0o022):
                _evict_entries(ready, dir_fd)
        finally:
            os.close(dir_fd)


def _evict_entries(folder: Path, dir_fd: int | None = None) -> None:
    entries = list(_document_entries(folder, dir_fd))
    size = sum(info.st_size for _, info in entries)
    if size <= _CACHE_BYTES:
        return
    for path, info in sorted(entries, key=lambda entry: entry[1].st_mtime_ns):
        with suppress(FileNotFoundError):
            if dir_fd is None:
                path.unlink()
            else:
                os.unlink(path.name, dir_fd=dir_fd)
        size -= info.st_size
        if size <= _CACHE_BYTES:
            break


def _view_documents(views_base: Path) -> Iterator[tuple[Path, os.stat_result]]:
    with suppress(OSError):
        if is_link(views_base.parent):
            return
        for view, _ in _owned_views(views_base):
            rows = view / ".rows"
            documents = rows / "documents"
            with suppress(OSError):
                if not is_link(rows) and private_folder(rows) and private_folder(documents):
                    yield from _document_entries(documents)


def document_cache_stats(views_base: Path) -> dict[str, int]:
    count = size = 0
    for _, info in _view_documents(views_base):
        count += 1
        size += info.st_size
    return {"entries": count, "bytes": size}


def purge_document_caches(views_base: Path) -> int:
    removed = 0
    for path, _ in _view_documents(views_base):
        with suppress(OSError):
            path.unlink()
            removed += 1
    return removed


class DocumentCache:
    def __init__(self, folder: Path, policy: str, pinned_commit: Callable[[str], str | None] | None = None) -> None:
        self._folder, self._policy = folder, policy
        self._pinned_commit = pinned_commit

    now = staticmethod(perf_counter)

    @staticmethod
    def file_version(location: str, file: str) -> str:
        base = Path(location)
        single = base.is_file()
        path = base if single and base.name == file else base / file
        try:
            # An anchor can also depend on a revision manifest beside the source.
            manifest = (base.parent if single else base) / ".revisions.json"
            if manifest.exists() or manifest.is_symlink():
                return ""
            if path.resolve(strict=True) != path or not os.access(path, os.R_OK):
                return ""
            info = path.lstat()
        except (OSError, RuntimeError, ValueError):
            return ""
        if not stat.S_ISREG(info.st_mode) or not (changed := changed_ns(path, info)):
            return ""
        return f"stat:{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{changed}"

    def blobs(self, location: str, files: Sequence[str]) -> dict[str, str]:
        if self._pinned_commit is None:
            return {}
        place = Path(location).resolve()
        for root in (place, *place.parents):
            if not (root / ".git").exists() or not (commit := self._pinned_commit(str(root))):
                continue
            scope = place.relative_to(root)
            result = run_git(root, ["ls-tree", "-r", "-z", commit, "--", scope.as_posix()])
            if result.returncode:
                return {}
            prefix = "" if place.is_file() or scope == Path(".") else f"{scope.as_posix()}/"
            wanted = set(files)
            blobs = {}
            for entry in result.stdout.split(b"\0"):
                meta, _, name = entry.partition(b"\t")
                parts = meta.split()
                path = os.fsdecode(name)
                file = Path(path).name if place.is_file() else path.removeprefix(prefix)
                if len(parts) == 3 and parts[0] in (b"100644", b"100755") and file in wanted:
                    blobs[path] = parts[2].decode("ascii")
            plain = _plain_blobs(root, blobs)
            return {(Path(path).name if place.is_file() else path.removeprefix(prefix)): sha for path, sha in plain.items()}
        return {}

    def pieces(self, key: str, version: str, source: str, file: str, pieces: list[Piece] | None = None) -> list[Piece] | None:
        try:
            folder = _ready_folder(self._folder, create=pieces is not None)
            if folder is None:
                return None
            name = hashlib.sha256((self._policy + key).encode("utf-8", "surrogatepass")).hexdigest()
            path = folder / name
            if pieces is None:
                return _read_pieces(path, version, source, file)
            payload = json.dumps(pieces, ensure_ascii=True).encode("ascii")
            if len(payload) > _LIMIT:
                return None
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as out:
                pending = Path(out.name)
                try:
                    out.write(json.dumps([_FORMAT, version, hashlib.sha256(payload).hexdigest()]).encode("ascii") + b"\n")
                    out.write(payload)
                    out.close()
                    pending.replace(path)
                finally:
                    pending.unlink(missing_ok=True)
            _evict_documents(folder)
        except (OSError, ValueError, RecursionError):
            pass  # an unavailable cache has no effect on the source
        return None


def local_passages(rows: Rows, adapters: dict[str, str]) -> set[str]:
    """A row with an independently stored link, or required as its parent, stays in the dumps."""
    docs = {str(src["name"]) for src in rows.table("source") if adapters.get(str(src["kind"]), str(src["kind"])) in LOCAL_DOCUMENTS}
    pinned = reviewed_chunk_ids(rows) | {str(link["chunk_id"]) for link in rows.table("chunk_node")}
    pieces = {str(row["chunk_id"]): row for row in rows.table("chunk")}
    pinned.update(key for key, row in pieces.items() if row["source"] not in docs)
    parents: dict[str, set[str]] = defaultdict(set)
    for key, row in pieces.items():
        if row.get("parent_id"):
            parents[key].add(str(row["parent_id"]))
    pending = list(pinned)
    while pending:
        next_parents = parents.get(pending.pop(), set()) - pinned
        pinned.update(next_parents)
        pending.extend(next_parents)
    return pieces.keys() - pinned

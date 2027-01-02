"""The derived pieces saved on this computer for one version of a document."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
from time import perf_counter
from typing import cast

from gungye_wiki.adapters.cache._paths import link_stops_cache, private_folder
from gungye_wiki.adapters.cache.view_cache import _owned_views
from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.system.change_time import changed_ns
from gungye_wiki.adapters.system.home_place import under_home, user_home
from gungye_wiki.adapters.system.kind import system_name, windows_paths
from gungye_wiki.adapters.system.owner import belongs_to_me, files_have_owners
from gungye_wiki.adapters.vcs.git_env import run_git
from gungye_wiki.domain.checks import LOCAL_DOCUMENTS, reviewed_chunk_ids
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.personal_data import document_of
from gungye_wiki.domain.pieces import Piece
from gungye_wiki.domain.signs import is_hex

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
    return _decode_pieces(raw, version, source, file)


def _read_pieces_at(dir_fd: int, name: str, version: str, source: str, file: str) -> list[Piece] | None:
    flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(name, flags, dir_fd=dir_fd)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > _LIMIT:
            return None
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(_LIMIT + 1)
    finally:
        os.close(fd)
    return _decode_pieces(raw, version, source, file)


def _decode_pieces(raw: bytes, version: str, source: str, file: str) -> list[Piece] | None:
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


def _absolute_folder(folder: Path) -> Path:
    path = folder.absolute()
    if system_name() == "Darwin" and path.anchor == "/" and path.parts[1:2] in {("var",), ("tmp",), ("etc",)}:
        if Path("/", path.parts[1]).lstat().st_uid == 0:
            path = Path("/private", *path.parts[1:])
    return under_home(path, user_home()) or path


def _supports_dir_fd() -> bool:
    # CPython lists rename for the shared rename/replace implementation.
    return bool(
        getattr(os, "O_DIRECTORY", 0) and getattr(os, "O_NOFOLLOW", 0)
        and {os.open, os.mkdir, os.unlink, os.stat} <= os.supports_dir_fd
        and (os.replace in os.supports_dir_fd or os.rename in os.supports_dir_fd)
    )


@contextmanager
def _open_pinned_dir(folder: Path, *, create: bool) -> Iterator[int | None]:
    with ExitStack() as dirs:
        try:
            parent = _walk_pinned_dir(folder, create, dirs)
        except OSError:
            link_stops_cache(_absolute_folder(folder))
            parent = None
        yield parent


def _walk_pinned_dir(folder: Path, create: bool, dirs: ExitStack) -> int | None:
    path = _absolute_folder(folder)
    if not path.is_absolute() or ".." in path.parts:
        return None
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(Path(path.anchor), flags)
    dirs.callback(os.close, parent)
    for part in path.parts[1:]:
        try:
            child = os.open(part, flags, dir_fd=parent)
        except FileNotFoundError:
            if not create:
                return None
            with suppress(FileExistsError):
                os.mkdir(part, mode=0o700, dir_fd=parent)
            child = os.open(part, flags, dir_fd=parent)
        dirs.callback(os.close, child)
        parent = child
        if part == ".rows" and files_have_owners() and not belongs_to_me(os.fstat(parent), 0o022):
            return None
    if files_have_owners() and not belongs_to_me(os.fstat(parent), 0o022):
        return None
    return parent


def _ready_folder(folder: Path, *, create: bool = False) -> Path | None:
    path = _absolute_folder(folder)
    if link_stops_cache(path):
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


@contextmanager
def _document_folder(folder: Path, *, create: bool = False) -> Iterator[tuple[Path, int | None] | None]:
    if _supports_dir_fd():
        with _open_pinned_dir(folder, create=create) as dir_fd:
            yield (folder, dir_fd) if dir_fd is not None else None
    elif windows_paths():
        ready = _ready_folder(folder, create=create)
        yield (ready, None) if ready is not None else None
    else:
        yield None


def _evict_documents(folder: Path) -> None:
    with suppress(OSError), _document_folder(folder) as opened:
        if opened is not None:
            _evict_entries(*opened)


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


def _view_documents(views_base: Path) -> Iterator[tuple[Path, os.stat_result, int | None]]:
    with suppress(OSError):
        if is_link(views_base.parent):
            return
        for view, _ in _owned_views(views_base):
            with suppress(OSError), _document_folder(view / ".rows" / "documents") as opened:
                if opened is not None:
                    folder, dir_fd = opened
                    for path, info in _document_entries(folder, dir_fd):
                        yield path, info, dir_fd


def document_cache_stats(views_base: Path) -> dict[str, int]:
    count = size = 0
    for _, info, _ in _view_documents(views_base):
        count += 1
        size += info.st_size
    return {"entries": count, "bytes": size}


def purge_document_caches(views_base: Path) -> int:
    removed = 0
    for path, _, dir_fd in _view_documents(views_base):
        with suppress(OSError):
            if dir_fd is None:
                path.unlink()
            else:
                os.unlink(path.name, dir_fd=dir_fd)
            removed += 1
    return removed


def _write_pieces_at(dir_fd: int, name: str, data: bytes) -> None:
    tmp = f".tmp-{os.getpid()}-{os.urandom(8).hex()}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    tmp_fd = os.open(tmp, flags, 0o600, dir_fd=dir_fd)
    published = False
    try:
        try:
            with os.fdopen(tmp_fd, "wb", closefd=False) as out:
                out.write(data)
        finally:
            os.close(tmp_fd)
        os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        published = True
    finally:
        if not published:
            with suppress(FileNotFoundError):
                os.unlink(tmp, dir_fd=dir_fd)


def _write_pieces(path: Path, data: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        pending = Path(out.name)
        try:
            out.write(data)
            out.close()
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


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
            with _document_folder(self._folder, create=pieces is not None) as opened:
                if opened is None:
                    return None
                folder, dir_fd = opened
                name = hashlib.sha256((self._policy + key).encode("utf-8", "surrogatepass")).hexdigest()
                path = folder / name
                if pieces is None:
                    if dir_fd is not None:
                        return _read_pieces_at(dir_fd, name, version, source, file)
                    return _read_pieces(path, version, source, file)
                payload = json.dumps(pieces, ensure_ascii=True).encode("ascii")
                header = json.dumps([_FORMAT, version, hashlib.sha256(payload).hexdigest()]).encode("ascii")
                if len(header) + 1 + len(payload) > _LIMIT:
                    return None
                data = header + b"\n" + payload
                if dir_fd is None:
                    _write_pieces(path, data)
                else:
                    _write_pieces_at(dir_fd, name, data)
                _evict_entries(folder, dir_fd)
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

"""Read dump payloads independently of their representation on disk."""

from __future__ import annotations

import errno
import gzip
import importlib
import io
import os
import stat
import sys
import tempfile
import zlib
import tomllib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import BinaryIO, cast

from kagkit.adapters.codec.on_disk import refuse_linked

MAX_DUMP_BYTES = 512 * 1024 * 1024
MAX_LINE_BYTES = 16 * 1024 * 1024
_PLAIN_READ_BYTES = Path.read_bytes


def representation(header: bytes) -> str:
    if header.startswith(b"\x1f\x8b"):
        return "gzip"
    if header.startswith(b"\x28\xb5\x2f\xfd"):
        return "zstd"
    return "none"


def _zstd() -> ModuleType:
    try:
        return importlib.import_module("compression.zstd")
    except ModuleNotFoundError as exc:
        raise ValueError("zstd dump compression requires Python 3.14 or later") from exc


def dump_options(kb_dir: Path) -> tuple[str, bool]:
    settings = kb_dir / "kb.toml"
    if settings.is_symlink():
        raise ValueError("kb.toml is a link")
    try:
        with settings.open("rb") as source:
            data = tomllib.load(source)
    except FileNotFoundError:
        return "none", True
    options = data.get("dumps", {})
    if not isinstance(options, dict):
        raise ValueError("[dumps] must be a table")
    mode = options.get("compression", "none")
    passages = options.get("store_doc_passages", True)
    if mode not in ("none", "gzip", "zstd") or not isinstance(passages, bool):
        raise ValueError("invalid [dumps] compression or store_doc_passages setting")
    if (mode != "none" or not passages) and data.get("codec") != "sqldump-6":
        raise ValueError("these [dumps] settings require sqldump-6")
    if mode == "zstd":
        _zstd()
    return mode, passages


def _check_plain(data: bytes, label: str, cap: int) -> None:
    if len(data) > cap:
        raise ValueError(f"{label}: dump exceeds {cap} decompressed bytes")
    start = 0
    while start < len(data):
        newline = data.find(b"\n", start)
        end = len(data) if newline < 0 else newline + 1
        if end - start > MAX_LINE_BYTES:
            raise ValueError(f"{label}: dump line exceeds {MAX_LINE_BYTES} decompressed bytes")
        start = end


def encode(data: bytes, mode: str, *, label: str = "dump") -> bytes:
    _check_plain(data, label, MAX_DUMP_BYTES)
    if mode == "gzip":
        packed = gzip.compress(data, compresslevel=6, mtime=0)
        return packed[:9] + b"\xff" + packed[10:]
    if mode == "zstd":
        return bytes(_zstd().compress(data, level=3))
    return data


@contextmanager
def _payload(source: BinaryIO, label: str, mode: str | None = None) -> Iterator[BinaryIO]:
    if mode is None:
        mode = representation(source.read(4))
        source.seek(0)
    try:
        if mode == "gzip":
            with gzip.GzipFile(fileobj=source, mode="rb") as decoded:
                yield cast(BinaryIO, decoded)
        elif mode == "zstd":
            zstd = _zstd()
            with zstd.ZstdFile(source, options={zstd.DecompressionParameter.window_log_max: 27}) as decoded:
                yield decoded
        else:
            yield source
    except (OSError, EOFError, zlib.error) as exc:
        raise ValueError(f"{label}: corrupt dump: {exc}") from exc


def _lines(source: BinaryIO, label: str, cap: int) -> Iterator[bytes]:
    remaining = cap
    while line := source.readline(min(MAX_LINE_BYTES, remaining) + 1):
        remaining -= len(line)
        if remaining < 0:
            raise ValueError(f"{label}: dump exceeds {cap} decompressed bytes")
        if len(line) > MAX_LINE_BYTES:
            raise ValueError(f"{label}: dump line exceeds {MAX_LINE_BYTES} decompressed bytes")
        yield line


def _collect_bytes(source: BinaryIO, label: str, cap: int) -> bytes:
    out = io.BytesIO()
    remaining = cap
    line_len = 0
    while chunk := source.read(min(65536, remaining + 1)):
        remaining -= len(chunk)
        if remaining < 0:
            raise ValueError(f"{label}: dump exceeds {cap} decompressed bytes")
        pos = 0
        while (nl := chunk.find(b"\n", pos)) >= 0:
            if line_len + (nl + 1 - pos) > MAX_LINE_BYTES:
                raise ValueError(f"{label}: dump line exceeds {MAX_LINE_BYTES} decompressed bytes")
            line_len = 0
            pos = nl + 1
        if pos < len(chunk):
            line_len += len(chunk) - pos
            if line_len > MAX_LINE_BYTES:
                raise ValueError(f"{label}: dump line exceeds {MAX_LINE_BYTES} decompressed bytes")
        out.write(chunk)
    return out.getvalue()


def decode_stream(raw: BinaryIO, label: str, cap: int = MAX_DUMP_BYTES) -> bytes:
    with _payload(raw, label) as source:
        return _collect_bytes(source, label, cap)


def decode(data: bytes, label: str, cap: int = MAX_DUMP_BYTES) -> bytes:
    mode = representation(data[:4])
    if mode == "none":
        _check_plain(data, label, cap)
        return data
    return decode_stream(io.BytesIO(data), label, cap)


def validate_encoded(data: bytes, label: str) -> None:
    if representation(data[:4]) == "none":
        _check_plain(data, label, MAX_DUMP_BYTES)
        return
    with _payload(io.BytesIO(data), label) as source:
        for _ in _lines(source, label, MAX_DUMP_BYTES):
            pass


def _require_dump_file(path: Path) -> None:
    st = path.lstat()
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"{path.name} is a link; a dump must be a regular file of its own")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"{path.name}: a dump must be a regular file of its own")


class _BoundedStream(io.BufferedIOBase):
    def __init__(self, source: BinaryIO, label: str) -> None:
        self._source = source
        self._label = label
        self._limit = MAX_DUMP_BYTES + 1024 * 1024

    def _read(self, read: Callable[[int], bytes], size: int | None) -> bytes:
        remaining = self._limit - self._source.tell()
        data = read(remaining + 1 if size is None or size < 0 else min(size, remaining + 1))
        if len(data) > remaining:
            raise ValueError(f"{self._label}: raw dump exceeds {self._limit} bytes")
        return data

    def read(self, size: int | None = -1, /) -> bytes:
        return self._read(self._source.read, size)

    def readline(self, size: int | None = -1, /) -> bytes:
        return self._read(self._source.readline, size)

    def seek(self, offset: int, whence: int = os.SEEK_SET, /) -> int:
        return self._source.seek(offset, whence)


@contextmanager
def _open_raw(path: Path, cap: int) -> Iterator[BinaryIO]:
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(os.fspath(path), flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError(f"{path.name} is a link; a dump must be a regular file of its own") from exc
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"{path.name}: a dump must be a regular file of its own")
        source = open(fd, "rb", buffering=min(65536, max(512, cap + 64)))
    except BaseException:
        os.close(fd)
        raise
    with source:
        yield cast(BinaryIO, _BoundedStream(source, path.name))


@contextmanager
def open_dump(path: Path) -> Iterator[BinaryIO]:
    _require_dump_file(path)
    refuse_linked(path.parent)
    with _open_raw(path, MAX_DUMP_BYTES) as source, _payload(source, path.name) as decoded:
        yield decoded


def read_dump_with_mode(path: Path, cap: int = MAX_DUMP_BYTES) -> tuple[bytes, str]:
    _require_dump_file(path)
    refuse_linked(path.parent)
    with _open_raw(path, cap) as source:
        mode = representation(source.read(4))
        source.seek(0)
        with _payload(source, path.name, mode) as decoded:
            result = _collect_bytes(decoded, path.name, cap)
    if Path.read_bytes is not _PLAIN_READ_BYTES:
        patched_raw = path.read_bytes()
        patched_mode = representation(patched_raw[:4])
        patched_source = cast(BinaryIO, _BoundedStream(io.BytesIO(patched_raw), path.name))
        with _payload(patched_source, path.name, patched_mode) as decoded:
            return _collect_bytes(decoded, path.name, cap), patched_mode
    return result, mode


def read_dump(path: Path, cap: int = MAX_DUMP_BYTES) -> bytes:
    return read_dump_with_mode(path, cap)[0]


def dump_lines(path: Path, *, label: str | None = None) -> Iterator[bytes]:
    with open_dump(path) as source:
        yield from _lines(source, label or path.name, MAX_DUMP_BYTES)


def disk_representation(path: Path) -> str:
    _require_dump_file(path)
    with path.open("rb") as source:
        return representation(source.read(4))


def update_attributes(folder: Path, mode: str) -> None:
    path = folder / ".gitattributes"
    if path.is_symlink():
        raise ValueError("dump .gitattributes is a link")
    before = path.read_text(encoding="utf-8") if path.is_file() else ""
    prefix = "# AnchorWiki compressed SQL"
    rule = "*.sql -text diff=anchorwiki-dump -merge"
    lines = [line for line in before.splitlines() if not line.startswith(prefix) and line != rule]
    if mode != "none":
        recipe = 'from kagkit.adapters.codec.compression import textconv; raise SystemExit(textconv())'
        lines.extend((
            f'{prefix}: git config diff.anchorwiki-dump.textconv "python -c \'{recipe}\'"',
            rule,
        ))
    after = "".join(f"{line}\n" for line in lines)
    if after != before:
        write_text_atomically(path, after)


def write_text_atomically(path: Path, text: str) -> None:
    if path.is_symlink():
        raise ValueError(f"{path.name} is a link")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            out.write(text.encode("utf-8"))
            out.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def textconv() -> int:
    args = sys.argv[1:]
    if len(args) != 1:
        print("usage: AnchorWiki dump textconv FILE", file=sys.stderr)
        return 2
    try:
        for line in dump_lines(Path(args[0])):
            sys.stdout.buffer.write(line)
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0

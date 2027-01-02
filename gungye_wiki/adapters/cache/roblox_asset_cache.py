"""Bounded, disposable projections of Roblox assets in the user's cache."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import zlib
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path

from gungye_wiki.adapters.cache._paths import link_stops_cache, private_folder
from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.system.file_lock import take_lock
from gungye_wiki.adapters.system.home_place import under_home, user_home
from gungye_wiki.domain.signs import is_hex

_ENTRY_BYTES = 16 * 1024 * 1024
_STORED_BYTES = _ENTRY_BYTES + 64 * 1024  # compressed data and checksum
_CACHE_BYTES = 64 * 1024 * 1024
_SAFE_OPEN = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)


class RobloxAssetCache:
    def __init__(self, root: Path) -> None:
        self.root = under_home(root, user_home()) or root.absolute()
        self.folder = self.root / "roblox-assets"

    def _file(self, key: tuple[str, str, str, str]) -> Path:
        digest = hashlib.sha256(json.dumps(key).encode("ascii")).hexdigest()
        return self.folder / (digest + ".z")

    def _ready(self, *, create: bool = False) -> bool:
        if link_stops_cache(self.folder):
            return False
        if create:
            self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        if not self.root.is_dir() or not private_folder(self.root):
            return False
        if create:
            self.folder.mkdir(mode=0o700, exist_ok=True)
        return self.folder.is_dir() and private_folder(self.folder)

    def get(self, key: tuple[str, str, str, str]) -> str | None:
        file = self._file(key)
        try:
            if not self._ready() or is_link(file) or not stat.S_ISREG(file.lstat().st_mode):
                return None
            with os.fdopen(os.open(file, os.O_RDONLY | _SAFE_OPEN), "rb") as stream:
                raw = stream.read(_STORED_BYTES + 1)
            if len(raw) > _STORED_BYTES:
                return None
            checksum, _, body = raw.partition(b"\n")
            if checksum != hashlib.sha256(body).hexdigest().encode("ascii"):
                return None
            inflater = zlib.decompressobj()
            data = inflater.decompress(body, _ENTRY_BYTES + 1)
            if len(data) <= _ENTRY_BYTES and inflater.eof and not inflater.unused_data:
                return data.decode("utf-8")
        except (OSError, ValueError, zlib.error):
            pass
        return None

    def put(self, key: tuple[str, str, str, str], value: str) -> None:
        if len(value) > _ENTRY_BYTES:
            return
        file = self._file(key)
        lock = self.root / "roblox-assets.lock"
        try:
            data = value.encode("utf-8")
            if len(data) > _ENTRY_BYTES or not self._ready(create=True) or is_link(lock):
                return
            body = zlib.compress(data, level=1)
            payload = hashlib.sha256(body).hexdigest().encode("ascii") + b"\n" + body
            with os.fdopen(os.open(lock, os.O_CREAT | os.O_RDWR | _SAFE_OPEN, 0o600), "r+b") as handle:
                if stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    take_lock(handle)
                    if not is_link(file) and len(payload) <= _STORED_BYTES:
                        self._make_room(file, len(payload))
                        self._write(file, payload)
        except (OSError, ValueError):
            pass

    def _make_room(self, file: Path, size: int) -> None:
        entries = []
        for name, info in self._entries():
            if name != file.name:
                size += info.st_size
                entries.append((info.st_mtime_ns, name, info.st_size))
        if size > _CACHE_BYTES:
            for _, name, used in sorted(entries):
                (self.folder / name).unlink()
                size -= used
                if size <= _CACHE_BYTES:
                    break

    def _entries(self) -> Iterator[tuple[str, os.stat_result]]:
        with os.scandir(self.folder) as listing:
            for entry in listing:
                # Include old buckets in the budget as they are replaced by projections.
                if not (is_hex(entry.name, 3, 3) or entry.name.endswith(".z") and is_hex(entry.name[:-2], 64, 64)):
                    continue
                with suppress(FileNotFoundError):
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISREG(info.st_mode):
                        yield entry.name, info

    def stats(self) -> dict[str, int]:
        count = size = 0
        with suppress(OSError):
            if self._ready():
                for _, info in self._entries():
                    count += 1
                    size += info.st_size
        return {"entries": count, "bytes": size}

    def clear(self) -> tuple[int, bool]:
        lock = self.root / "roblox-assets.lock"
        removed, ok = 0, True
        try:
            try:
                self.folder.lstat()
            except FileNotFoundError:
                for ancestor in (self.root, *self.root.parents):
                    with suppress(FileNotFoundError):
                        if not stat.S_ISDIR(ancestor.lstat().st_mode) or is_link(ancestor):
                            return 0, False
                return 0, True
            if not self._ready() or is_link(lock):
                return 0, False
            with os.fdopen(os.open(lock, os.O_CREAT | os.O_RDWR | _SAFE_OPEN, 0o600), "r+b") as handle:
                if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    return 0, False
                take_lock(handle)
                if not self._ready():
                    return 0, False
                for name, _ in self._entries():
                    try:
                        (self.folder / name).unlink()
                        removed += 1
                    except FileNotFoundError:
                        pass
                    except OSError:
                        ok = False
        except OSError:
            return removed, False
        return removed, ok

    def purge(self) -> int:
        return self.clear()[0]

    def _write(self, file: Path, payload: bytes) -> None:
        fresh = None
        try:
            handle, fresh = tempfile.mkstemp(dir=self.folder)
            with os.fdopen(handle, "wb") as stream:
                stream.write(payload)
            os.replace(fresh, file)
            fresh = None
        finally:
            if fresh is not None:
                Path(fresh).unlink(missing_ok=True)

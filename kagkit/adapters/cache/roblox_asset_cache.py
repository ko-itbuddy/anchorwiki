"""Bounded, disposable projections of Roblox assets in the user's cache."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path

from kagkit.adapters.cache.view_cache import _private
from kagkit.adapters.system.any_link import is_link

_BUCKET_BYTES = 1024 * 1024
_BUCKET_DIGITS = 3  # 4,096 files of at most one MiB each


class RobloxAssetCache:
    def __init__(self, root: Path) -> None:
        self.root = root.absolute()
        self.folder = self.root / "roblox-assets"

    def _file(self, key: tuple[str, str, str, str]) -> tuple[str, Path]:
        digest = hashlib.sha256(json.dumps(key).encode("ascii")).hexdigest()
        return digest, self.folder / digest[:_BUCKET_DIGITS]

    def _ready(self, *, create: bool = False) -> bool:
        if any(is_link(path) for path in (self.folder, self.root, *self.root.parents)):
            return False
        if create:
            self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        if not self.root.is_dir() or not _private(self.root):
            return False
        if create:
            self.folder.mkdir(mode=0o700, exist_ok=True)
        return self.folder.is_dir() and _private(self.folder)

    def _read(self, file: Path) -> dict[str, str]:
        try:
            if is_link(file) or not stat.S_ISREG(file.lstat().st_mode):
                return {}
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            with os.fdopen(os.open(file, flags), "rb") as stream:
                raw = stream.read(_BUCKET_BYTES + 1)
            if len(raw) > _BUCKET_BYTES:
                return {}
            checksum, _, body = raw.partition(b"\n")
            if checksum != hashlib.sha256(body).hexdigest().encode("ascii"):
                return {}
            data = json.loads(body)
            if isinstance(data, dict) and all(isinstance(value, str) for value in data.values()):
                return data
        except (OSError, ValueError, RecursionError):
            pass
        return {}

    def get(self, key: tuple[str, str, str, str]) -> str | None:
        digest, file = self._file(key)
        try:
            return self._read(file).get(digest) if self._ready() else None
        except OSError:
            return None

    def put(self, key: tuple[str, str, str, str], value: str) -> None:
        digest, file = self._file(key)
        fresh = None
        try:
            if len(value) > _BUCKET_BYTES or not self._ready(create=True) or is_link(file):
                return
            entries = self._read(file)
            entries.pop(digest, None)
            entries[digest] = value
            while True:
                body = json.dumps(entries, ensure_ascii=False).encode("utf-8")
                if len(body) <= _BUCKET_BYTES - 65:
                    break
                if len(entries) == 1:
                    return
                del entries[next(iter(entries))]
            handle, fresh = tempfile.mkstemp(dir=self.folder)
            with os.fdopen(handle, "wb") as stream:
                stream.write(hashlib.sha256(body).hexdigest().encode("ascii") + b"\n")
                stream.write(body)
            os.replace(fresh, file)
            fresh = None
        except (OSError, ValueError):
            pass
        finally:
            if fresh is not None:
                try:
                    os.unlink(fresh)
                except OSError:
                    pass

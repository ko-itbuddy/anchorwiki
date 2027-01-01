"""The SQL files as a command found them, for one that stores in several steps and must leave nothing when it is stopped."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from gungye_wiki.adapters.codec.journal import _replace
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec, _files
from gungye_wiki.domain.table_files import path_of


class PutBack:
    """Takes back what this command wrote, and only that: where another command wrote in between, every file stays as it is.

    No lock is held between the writes, so others go on asking and storing."""

    def __init__(self, codec: SqlDumpCodec, dump_dir: str) -> None:
        self._codec, self._dump_dir, self._folder = codec, dump_dir, Path(dump_dir).resolve()
        self._others = False
        with codec.locked(dump_dir):
            self._found = self._now()
        self._left = self._found

    def _now(self) -> dict[str, bytes]:
        return {path_of(name): data for name, data in _files(self._folder).items()}

    @contextmanager
    def writing(self) -> Iterator[None]:
        """Around one write of this command."""
        with self._codec.locked(self._dump_dir):
            self._others |= self._now() != self._left
            yield
            self._left = self._now()

    def put_back(self) -> bool:
        """Whether the files are as the command found them."""
        with self._codec.locked(self._dump_dir):
            now = self._now()
            if self._others or now != self._left:
                return now == self._found
            if changed := {name: self._found.get(name) for name in {*now, *self._found} if now.get(name) != self._found.get(name)}:
                _replace(self._folder, self._codec.tables, changed, restores=True)
            return True

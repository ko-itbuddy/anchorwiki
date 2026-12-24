"""The adapter of the port `rows` over the living database, put together as a command would have it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from kagkit.adapters.codec.sqldump import SqlDumpCodec
from kagkit.adapters.store import unit as units
from kagkit.adapters.store.first import RowsFirst
from kagkit.adapters.store.import_files import FileImport
from kagkit.adapters.store.living import LivingDatabase
from tests.rows_contract import CLOCK, PACK


class LivingCodec:
    """`cache`: the folder of the database, by default one beside the knowledge base."""

    def __init__(self, cache: Path | None = None) -> None:
        self._cache = cache
        self._codec = SqlDumpCodec("sqldump-4", clock=CLOCK, first=RowsFirst(lambda: cache, PACK))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._codec, name)

    def way(self, dump_dir: str) -> FileImport:
        files = Path(dump_dir)
        return FileImport(LivingDatabase(self._cache or files.parents[1] / "cache" / files.parent.name, PACK), files, lambda: self._codec._reading(dump_dir))

    def look(self, dump_dir: str, *tables: str) -> Any:
        return units.look(self.way(dump_dir), Path(dump_dir), CLOCK, tables)

    def change(self, dump_dir: str) -> Any:
        return units.change(self.way(dump_dir), self, Path(dump_dir), CLOCK)

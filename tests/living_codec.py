"""The codec of a wiki as a command has it, with the clock and the pack of the tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from kagkit.adapters.codec.sqldump import SqlDumpCodec
from kagkit.adapters.store import living_codec
from kagkit.adapters.store.first import RowsFirst
from kagkit.adapters.store.import_files import FileImport
from kagkit.domain.model import Rows
from kagkit.domain.redaction import Refusal
from kagkit.ports.protocols import Clock
from kagkit.ports.rows import Why
from tests.rows_contract import CLOCK, PACK


class LivingCodec:
    """`cache`: the folder of the database, by default one beside each knowledge base."""

    def __init__(self, cache: Path | None = None, clock: Clock = CLOCK) -> None:
        self._cache, self._clock = cache, clock

    def _of(self, dump_dir: str) -> living_codec.LivingCodec:
        base = Path(dump_dir)
        folder = self._cache or base.parents[1] / "cache" / base.parent.name
        first = RowsFirst(lambda: folder, PACK)
        return living_codec.LivingCodec(SqlDumpCodec("sqldump-4", clock=self._clock, first=first), first, self._clock)

    def __getattr__(self, name: str) -> Any:
        if name in ("screen", "settled", "parse_table", "tables"):
            return getattr(SqlDumpCodec("sqldump-4", clock=CLOCK), name)
        return lambda dump_dir, *given, **named: getattr(self._of(dump_dir), name)(dump_dir, *given, **named)

    def write(self, dump_dir: str, rows: Rows, **why: Any) -> tuple[Refusal, ...]:
        """All rows at once, through the one way of the commands."""
        with self.change(dump_dir) as unit:
            unit.become(rows, of=unit.mark())
            return unit.keep(Why(**why))

    def way(self, dump_dir: str) -> FileImport:
        codec = self._of(dump_dir)
        return codec.way(codec._first.databases()[0], dump_dir)

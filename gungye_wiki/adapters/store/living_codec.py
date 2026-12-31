"""The codec of one wiki as its commands have it: rows are found and changed in its living database.

Without a place for it (`cache = "null"`, a cache that nobody can write, one that cannot be held) the same database is made in memory.
Rows that break a rule are in it too, beside the tables (`refused.py`): a person has to see and repair them.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Collection, Iterator, Mapping
from contextlib import AbstractContextManager, ExitStack, contextmanager
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from gungye_wiki.adapters.codec import units
from gungye_wiki.adapters.codec.compression import disk_representation, dump_options
from gungye_wiki.adapters.codec.on_disk import files_in
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec
from gungye_wiki.adapters.codec.with_git import RowsGone
from gungye_wiki.adapters.store.first import RowsFirst
from gungye_wiki.adapters.store.living import BeingChanged, LivingDatabase, NotLiving
from gungye_wiki.adapters.store.look import LivingUnit, look
from gungye_wiki.domain.redaction import Refusal
from gungye_wiki.domain.model import DumpState, Rows
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.record_date import RecordDate, record_dates
from gungye_wiki.domain.row_hash import parse_row_key
from gungye_wiki.domain.row_time import SINCE
from gungye_wiki.ports.protocols import Clock
from gungye_wiki.ports.rows import Change, Look, Tried

if TYPE_CHECKING:  # a question whose database is up to date imports no more than it needs
    from gungye_wiki.adapters.store.import_files import FileImport


class LivingCodec:
    """`files`: the codec of the SQL files. It has their lock and the rules of a write, and says what is asked of the files
    themselves. `first` knows the places of the database and the pack whose rules it keeps."""

    def __init__(self, files: SqlDumpCodec, first: RowsFirst, clock: Clock) -> None:
        self._files, self._first, self._clock = files, first, clock
        self.document_cache = first.document_cache
        self.restore_documents = first.restore_documents

    document_pack: Pack | None = None

    def indexed_local_documents(self, rows: Rows) -> set[str]:
        return set()

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):  # `copy` asks for these before there is a `_files`
            raise AttributeError(name)
        return getattr(self._files, name)

    @property
    def masked(self) -> dict[tuple[str, tuple[Any, ...]], Refusal]:
        return self._files.masked

    def checked_by(self, first: RowsFirst) -> LivingCodec:
        """This codec for rows that keep the rules of another pack than the one it was made for."""
        return LivingCodec(self._files.checked_by(first), first, self._clock)

    def way(self, database: LivingDatabase, dump_dir: str) -> FileImport:
        from gungye_wiki.adapters.store.import_files import FileImport

        return FileImport(database, Path(dump_dir), lambda: self._files.reading(dump_dir), self._files.dump_format)

    def _up_to_date(self, database: LivingDatabase, dump_dir: str) -> AbstractContextManager[sqlite3.Connection]:
        return database.up_to_date(Path(dump_dir), lambda: self._files.reading(dump_dir), lambda: self.way(database, dump_dir).bring_up())

    def look_at_some(self, dump_dir: str, *tables: str) -> AbstractContextManager[LivingUnit]:
        """These tables alone, whatever is wrong with the files of others. Nothing is kept on the disk."""
        from gungye_wiki.adapters.store.some_tables import look_at_some

        return look_at_some(Path(dump_dir), lambda: self._files.reading(dump_dir), self._first.pack, self._clock, tables, self._files.dump_format)

    def _entered(self, held: ExitStack[bool | None], dump_dir: str, tables: tuple[str, ...]) -> LivingUnit:
        """ValueError for a file that is no SQL file of ours. The tables that were asked for are still given where their files are whole."""
        if not Path(dump_dir).is_dir():
            return held.enter_context(self.look_at_some(dump_dir, *tables))
        places = self._first.databases(units.is_changing(dump_dir))
        for database in places:
            try:
                return held.enter_context(look(self._up_to_date(database, dump_dir), Path(dump_dir), self._clock, tables, self._files.dump_format, database=database))
            except (BeingChanged, RowsGone):
                raise
            except (NotLiving, sqlite3.Error):
                if database is places[-1]:
                    raise
            except ValueError:
                if not tables:
                    raise
                break
        return held.enter_context(self.look_at_some(dump_dir, *tables))

    @contextmanager
    def _living(self, dump_dir: str, tables: tuple[str, ...] = ()) -> Iterator[LivingUnit]:
        with ExitStack() as held:
            yield self._entered(held, dump_dir, tables)

    def look(self, dump_dir: str, *tables: str) -> AbstractContextManager[Look]:
        return self._living(dump_dir, tables)

    def change(self, dump_dir: str) -> AbstractContextManager[Change]:
        from gungye_wiki.adapters.store.unit import change

        return change([self.way(database, dump_dir) for database in self._first.databases()], self._files, Path(dump_dir), self._clock)

    def sync_dump_options(self, dump_dir: str) -> bool:
        from gungye_wiki.adapters.store.opened import told
        from gungye_wiki.adapters.store.stamps import DUMP_POLICY

        folder = Path(dump_dir)
        mode, stored = dump_options(folder.parent)
        with self._living(dump_dir) as seen:
            policy, = told(seen._conn, DUMP_POLICY)
            mismatched = any(disk_representation(path) != mode for path in files_in(folder).values())
        if not mismatched and (policy == f"{mode}:{stored}" or (stored and policy in (None, "none:True"))):
            return False
        with self.change(dump_dir) as unit:
            cast(Any, unit).keep(repack=mismatched)
        return True

    def keep_texts(self, dump_dir: str, texts: Mapping[str, str], tried: Collection[Tried] = ()) -> int:
        from gungye_wiki.adapters.store.texts import keep

        if units.is_changing(dump_dir):
            raise RuntimeError("a change of this knowledge base is open: end it before texts are kept")
        places = self._first.databases()
        with self._files.reading(dump_dir):
            for database in places:
                try:
                    return keep(self.way(database, dump_dir), texts, tried)
                except (NotLiving, sqlite3.Error):
                    if database is places[-1]:
                        raise
        raise NotLiving("no place for the texts")

    def state(self, dump_dir: str) -> DumpState:
        with self._living(dump_dir) as unit:
            return unit.state()

    def fingerprint(self, dump_dir: str) -> str:
        try:
            with self._living(dump_dir) as unit:
                return unit.mark()
        except (BeingChanged, RowsGone):
            raise
        except ValueError:  # the bytes of the files say it, whatever stands in them
            return str(self._files.fingerprint(dump_dir))

    def refuse_newer(self, dump_dir: str) -> None:
        try:
            with self._living(dump_dir):
                pass
        except (BeingChanged, RowsGone):
            raise
        except ValueError:  # the database takes no such row
            self._files.refuse_newer(dump_dir)

    def record_dates(self, dump_dir: str, keys: Collection[str], now: datetime) -> dict[str, RecordDate]:
        with self.look(dump_dir) as unit:
            return record_dates(keys, unit.about([parse_row_key(key) for key in keys]), unit.times({*keys, SINCE}), now)


class LocalDocumentCodec(LivingCodec):
    document_pack: Pack

    def __init__(self, files: SqlDumpCodec, first: RowsFirst, clock: Clock) -> None:
        super().__init__(files, first, clock)
        self.document_pack = first.pack

    def indexed_local_documents(self, rows: Rows) -> set[str]:
        from gungye_wiki.adapters.codec.document_cache import local_passages

        kinds = {str(row["kind"]): self.document_pack.adapter_of(str(row["kind"])) for row in rows.table("source")}
        indexed = local_passages(rows, kinds)
        return {str(row["source"]) for row in rows.table("chunk") if row["chunk_id"] in indexed and row["text"] is not None}

"""The codec of a batch: each write is kept in memory, so that many of them reach the files as one, or not at all."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from dataclasses import replace

from kagkit.adapters.codec import units
from kagkit.adapters.codec.deletions import not_deleted
from kagkit.adapters.codec.sqldump import SqlDumpCodec
from kagkit.domain.disclosure import RowKey
from kagkit.domain.model import Rows
from kagkit.domain.redaction import Refusal
from kagkit.domain.removal import Deletions
from kagkit.domain.stale_note import Seen
from kagkit.ports.rows import Change, Look


class Staged:
    """What a use case that writes one row needs of a codec. Make and use it while `codec` is locked.

    A write sees the writes before it, and is screened as the real write screens. `commit` writes all of them.
    """

    def __init__(self, codec: SqlDumpCodec, dump_dir: str) -> None:
        self._codec, self._dump_dir = codec, dump_dir
        self._state = codec.load(dump_dir)
        self._deletions = codec.settled(self._state)
        self._rows = self._state.rows
        self._by_hand: set[RowKey] = set()
        self._holds: set[str] = set()

    @contextmanager
    def locked(self, dump_dir: str) -> Iterator[None]:
        yield

    def read(self, dump_dir: str) -> Rows:
        return self._rows.copy()

    def load(self, dump_dir: str):
        return replace(self._state, rows=self._rows.copy())

    def part(self, dump_dir: str, tables: Collection[str]):
        return self.load(dump_dir)

    def look(self, dump_dir: str, *tables: str) -> AbstractContextManager[Look]:
        return units.look(self, dump_dir, tables)

    def change(self, dump_dir: str) -> AbstractContextManager[Change]:
        return units.change(self, dump_dir)

    def settled(self, state):
        return self._deletions

    def fingerprint(self, dump_dir: str) -> str:
        """Of the files, which nothing kept here has reached yet."""
        return self._codec.fingerprint(dump_dir)

    def read_table(self, dump_dir: str, table: str) -> list[dict]:
        return [dict(row) for row in self._rows.table(table)]

    def write(
        self, dump_dir: str, rows: Rows, by_hand: Collection[RowKey] = (), moved: Mapping[str, Collection[str]] | None = None,
        restored: Mapping[str, tuple[str | None, str | None]] | None = None, deletions: Deletions | None = None,
        seen: Seen = Seen(), whole: bool = False,
    ) -> tuple[Refusal, ...]:
        """The arguments of `SqlDumpCodec.write`. Keys that moved, came back or were deleted belong to no batch: they are refused."""
        if moved or restored or deletions is not None:
            raise RuntimeError("a batch cannot carry moved, restored or deleted keys: make this change outside the batch")
        kept, refused = self._codec.screen(not_deleted(rows, self._deletions, by_hand), self._rows, by_hand)
        if not (refused and whole):
            self._rows = kept
            self._by_hand.update(by_hand)
            self._holds.update(seen.holds)
        return refused

    def look_at_new(self, stored: Rows, rows: Rows) -> None:
        self._codec.look_at_new(stored, rows)

    def commit(self) -> tuple[Refusal, ...]:
        return self._codec.write(self._dump_dir, self._rows, self._by_hand, seen=Seen(holds=frozenset(self._holds)), whole=True)

"""The rows of one KB, read and changed. Use cases know these methods and nothing of where the rows lie."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Collection, Iterable, Mapping, Protocol

from kagkit.domain.model import Rows
from kagkit.domain.redaction import Refusal
from kagkit.domain.removal import Deletions
from kagkit.domain.stale_note import Seen

Row = dict[str, Any]
Key = tuple[Any, ...]

# Columns that `find` may ask by: each begins an index, so that no question reads a whole table.
FINDABLE: Mapping[str, tuple[str, ...]] = {
    "source": ("name",), "node": ("id", "type", "label"), "edge": ("src", "dst"), "evidence": ("row_key", "source"),
    "chunk": ("chunk_id", "source", "parent_id"), "chunk_node": ("chunk_id", "node_id"), "concept": ("key", "phrase"),
    "concept_rel": ("src", "dst"), "term": ("term", "concept"), "node_concept": ("node_id", "concept"), "review": ("row_key",),
    "schema_migration": ("version",), "former_name": ("name", "node"),
}


@dataclass(frozen=True)
class Why:
    """What rows cannot say themselves; the arguments of `DumpCodec.write`, with the same meaning."""

    by_hand: Collection[tuple[str, Key]] = ()
    moved: Mapping[str, Collection[str]] | None = None
    restored: Mapping[str, tuple[str | None, str | None]] | None = None
    deletions: Deletions | None = None
    seen: Seen = field(default_factory=Seen)
    whole: bool = False


class Look(Protocol):
    """One state of the rows. What others write meanwhile is not seen, and nobody waits for it."""

    def get(self, table: str, key: Key) -> Row | None: ...
    def find(self, table: str, **where: Any) -> list[Row]: ...
    def about(self, keys: Collection[tuple[str, Key]]) -> Rows: ...
    def everything(self) -> Rows: ...
    def deletions(self) -> Deletions: ...
    def mark(self) -> str: ...


class Change(Look, Protocol):
    """One unit of work. `put`, `take` and `become` collect; what is read sees them. Only `keep` writes."""

    def put(self, table: str, rows: Iterable[Row]) -> None: ...
    def take(self, table: str, keys: Iterable[Key]) -> None: ...
    def become(self, rows: Rows) -> None: ...
    def keep(self, why: Why = Why()) -> tuple[Refusal, ...]: ...

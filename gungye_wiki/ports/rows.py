"""The rows of one KB, read and changed. Use cases know these methods and nothing of where the rows lie."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Collection, Iterable, Mapping, Protocol

from gungye_wiki.domain.model import DumpState, Rows
from gungye_wiki.domain.redaction import Refusal
from gungye_wiki.domain.removal import Deletions
from gungye_wiki.domain.stale_note import Seen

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
    """What rows cannot say themselves. The times of the rows are set by the write, nobody can hand them in.

    `by_hand`: rows that a person or a model wrote, whatever origin they give. `moved`: the key of a row -> the keys it had before.
    `restored`: the key of a row that comes back -> when it was created and last changed. `deletions`: the lines as `removal_uc` alone
    changes them, else the stored ones stay. `seen`: which cited texts were compared with their originals just now. `whole`: one refused
    row stops the whole write, for the call of a person or a model.
    `ids`: the name and the text of a table of moved ids. It stands beside the dumps if these rows arrive, and only then."""

    by_hand: Collection[tuple[str, Key]] = ()
    moved: Mapping[str, Collection[str]] | None = None
    restored: Mapping[str, tuple[str | None, str | None]] | None = None
    deletions: Deletions | None = None
    seen: Seen = field(default_factory=Seen)
    whole: bool = False
    ids: tuple[str, str] | None = None


@dataclass(frozen=True)
class Tried:
    """The texts of a source were looked for in this `state` of it, and `count` of its passages are without one since, for this `reason`.
    Who finds another state or another count looks again."""

    source: str
    state: str
    reason: str
    count: int


class Look(Protocol):
    """One state of the rows. What others write meanwhile is not seen, and nobody waits for it."""

    def get(self, table: str, key: Key) -> Row | None: ...
    def find(self, table: str, **where: Any) -> list[Row]: ...
    def about(self, keys: Collection[tuple[str, Key]]) -> Rows: ...
    def everything(self) -> Rows: ...
    def deletions(self) -> Deletions: ...
    def mark(self) -> str: ...

    # What is stored beside the rows, of the whole knowledge base: a unit of named tables refuses these four. `put` changes none.
    def times(self, keys: Collection[str] | None = None) -> dict[str, list[Row]]:
        """Row key -> its lines of `row_time` (created_at, updated_at, said): one, or more after a merge, for `row_time.times_of`
        to settle. Of these rows, of those that have one; without `keys` all lines, that of the knowledge base itself too."""
        ...

    def notes(self) -> dict[str, str]:
        """Cited text (`stale_note.subject_of`) -> when its change was first noticed."""
        ...

    def uids(self) -> dict[tuple[str, Key], int]:
        """(table, key) -> the number that the row is stored under."""
        ...

    def refused(self) -> list[tuple[str, str, str]]:
        """(file, key, what is wrong) of every stored row that breaks a rule, or refers to one that does. They are read like all others."""
        ...

    def missing_texts(self) -> list[Row]:
        """The rows of `chunk` whose text is not on this computer (None)."""
        ...

    def texts_tried(self) -> list[Tried]: ...

    def format_errors(self) -> list[str]:
        """What is wrong with the form of what is stored; ["empty input"] where there is no row."""
        ...

    def as_written(self) -> bool:
        """Whether the lines of the files are those that SQLite writes, in its order: git can join them in another."""
        ...

    def whole(self) -> DumpState:
        """All of it at once, for a check or a move: what a merge has brought beside a deletion is told, and not settled yet."""
        ...


class TextKeeper(Protocol):
    """The codec of one KB whose rows lie in a database of this computer."""

    def keep_texts(self, dump_dir: str, texts: Mapping[str, str], tried: Collection[Tried] = ()) -> int:
        """Id of a passage -> its text, as proved by the caller. Only passages without a text get one, and no file is written. `tried` takes
        the place of what was said of these sources; nothing is said any more of one that misses no text. Returns how many got one."""
        ...


class Change(Look, Protocol):
    """One unit of work. `put`, `take` and `become` collect; what is read sees them. Only `keep` writes."""

    def put(self, table: str, rows: Iterable[Row]) -> None: ...
    def take(self, table: str, keys: Iterable[Key]) -> None: ...
    def become(self, rows: Rows, *, of: str) -> None:
        """`rows` are all the rows from now on. `of`: the `mark` of the state that they were made from; ChangedMeanwhile where this unit
        stands on another one."""
        ...
    def keep(self, why: Why = Why()) -> tuple[Refusal, ...]: ...

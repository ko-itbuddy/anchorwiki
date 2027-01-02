"""Pure domain data models and canonical table definitions."""

from __future__ import annotations

import json
import unicodedata
from bisect import bisect_left
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from functools import cache
from typing import TYPE_CHECKING, Any
from gungye_wiki.domain.peers import Identity
from gungye_wiki.domain.personal_data import Settings as PersonalData
from gungye_wiki.domain.table_files import path_of

if TYPE_CHECKING:
    from gungye_wiki.domain.route_map import Binding

# tool-checked: running the tool again on the indexed commit gives the same row. Not a review.
TOOL_CHECKED = "tool-checked"
REFUTED = "refuted"
PERSON = "person"  # in place of a checklist version: a person gave this verdict, not a model


def says_person(checklist_version: object) -> bool:
    """Also in another case, with spaces, or with characters that nobody sees: for a reader it would say the same."""
    text = unicodedata.normalize("NFKC", str(checklist_version))
    return "".join(c for c in text if unicodedata.category(c) != "Cf").strip().casefold() == PERSON


MODEL = "model"  # shown on request only; never stored as a grade
CONFIDENCE_VALUES: tuple[str, ...] = ("heuristic", TOOL_CHECKED, "confirmed")
ORIGIN_VALUES: tuple[str, ...] = ("extract", "agent", "owner")
VERDICT_VALUES: tuple[str, ...] = ("pass", "refuted", "unresolved")
CORE_CONCEPT_RELS: tuple[str, ...] = ("synonym", "isA", "partOf", "causes")

# Canonical table order, columns, and primary keys.
TABLE_SPECS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "source": (
        ("name", "kind", "location", "main_branch", "settings_json"),
        ("name",),
    ),
    "node": (
        ("id", "type", "label", "summary", "attrs_json", "origin", "confidence"),
        ("id",),
    ),
    "edge": (
        ("src", "rel", "dst", "origin", "confidence"),
        ("src", "rel", "dst"),
    ),
    "evidence": (
        ("row_key", "seq", "kind", "source", "locator_json", "anchor_json"),
        ("row_key", "seq"),
    ),
    "chunk": (
        ("chunk_id", "source", "locator_json", "anchor_json", "parent_id", "text"),
        ("chunk_id",),
    ),
    "chunk_node": (
        ("chunk_id", "node_id", "origin", "confidence"),
        ("chunk_id", "node_id"),
    ),
    "concept": (
        ("key", "phrase", "confidence"),
        ("key",),
    ),
    "concept_rel": (
        ("src", "rel", "dst", "evidence", "confidence"),
        ("src", "rel", "dst"),
    ),
    "term": (
        ("term", "concept", "origin", "evidence", "confidence"),
        ("term", "concept"),
    ),
    "node_concept": (
        ("node_id", "concept", "evidence", "confidence"),
        ("node_id", "concept"),
    ),
    "review": (
        (
            "row_key",
            "round",
            "verdict",
            "row_sha256",
            "reason",
            "reviewer_checklist_version",
            "reviewed_at",
        ),
        ("row_key", "round"),
    ),
    "schema_migration": (
        ("version", "pack", "applied_at", "sha256"),
        ("version",),
    ),
    "former_name": (
        ("name", "node"),
        ("name", "node"),
    ),
}

TABLE_ORDER: tuple[str, ...] = tuple(TABLE_SPECS.keys())
# Columns that a row has only when they say something: one without them has no such column, in its line and its hash neither.
OPTIONAL_COLUMNS: dict[str, tuple[str, ...]] = {"edge": ("attrs_json",)}  # see domain/relation_values.py

# The tables of each dump format, by the name in kb.toml. A table that is new in TABLE_SPECS must
# not reach the files, the fingerprint or the journal of a KB that other programs still read by an
# older format: it belongs to a format of its own.
_TABLES_2: tuple[str, ...] = (
    "source", "node", "edge", "evidence", "chunk", "chunk_node", "concept", "concept_rel", "term", "node_concept", "review", "schema_migration",
)
# What the dumps say about rows. These tables are no part of `Rows`: nobody can hand one to a write,
# and the rows themselves keep their bytes. Git may keep the lines of both sides of a merge
# (`merge=union`), so there can be several for one key, in any order.
SIDE_SPECS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "row_time": (("row_key", "created_at", "updated_at", "said"), ("row_key",)),
    "note": (("kind", "subject", "reason", "noticed_at"), ("kind", "subject")),
    "deleted_row": (  # see domain/removal.py
        ("row_key", "n", "deleted_at", "restored_at", "moved_at", "reason", "purged_at", "created_at", "updated_at", "moves", "content"),
        ("row_key", "n"),
    ),
}
DUMP_FORMATS: dict[str, tuple[str, ...]] = dict.fromkeys(("sqldump-4", "sqldump-5", "sqldump-6"), (*_TABLES_2, "former_name", *SIDE_SPECS))
# What stands in the database of one computer alone: the files name the place in the original, and a line that has it is refused.
LOCAL_COLUMNS: dict[str, tuple[str, ...]] = {"chunk": ("text",)}
_LOCAL_IN = frozenset({"sqldump-5", "sqldump-6"})
DEFAULT_FORMAT = "sqldump-6"  # what a new wiki gets, what `migrate.py --format` moves to, and what is meant where none is named
# No command reads these; `migrate.py --format` moves a wiki of them. `sqldump` is also the one of a kb.toml that names none.
# In DUMP_FORMATS every stored row but those of `row_time` has a number of its own, `uid`, the last column of its line. It is no
# column of TABLE_SPECS: `Rows` never hold it (`domain/row_uids.py`).
OLD_FORMATS: tuple[str, ...] = ("sqldump", "sqldump-2", "sqldump-3")


def every_column(table: str) -> tuple[str, ...]:
    """Those that each row has, then those that a row may have."""
    return (*TABLE_SPECS[table][0], *OPTIONAL_COLUMNS.get(table, ()))


def without_empty(table: str, row: dict[str, Any]) -> dict[str, Any]:
    """The row without the optional columns that say nothing."""
    empty = [c for c in OPTIONAL_COLUMNS.get(table, ()) if c in row and row[c] in (None, "", "{}", {})]
    return {c: v for c, v in row.items() if c not in empty} if empty else row


def local_columns(dump_format: str, table: str) -> tuple[str, ...]:
    """The columns of this table that the files of this format do not have."""
    return LOCAL_COLUMNS.get(table, ()) if dump_format in _LOCAL_IN else ()


def older_format(name: str) -> str:
    """What to do about a KB of one of OLD_FORMATS, on one line."""
    if name == "sqldump":
        return ("this knowledge base is from before version 0.2.0. Move it with Gungye Wiki 0.5.0 first: "
                "uv run --extra map scripts/migrate.py --ids --apply --kb <dir>")
    return (f"this knowledge base has an older format ({name}). Move it once, a backup is made first: "
            "uv run scripts/migrate.py --format --kb <dir>")


# Tables that carry a confidence column and can be reviewed/promoted.
REVIEWABLE_TABLES: frozenset[str] = frozenset(
    {"node", "edge", "chunk_node", "concept", "concept_rel", "term", "node_concept"}
)

JSON_COLUMNS: frozenset[str] = frozenset(
    {"settings_json", "attrs_json", "locator_json", "anchor_json"}
)

INT_COLUMNS: frozenset[str] = frozenset({"seq", "round", "n"})


def canonical_json(value: Any) -> str:
    """Serialize a JSON-compatible object deterministically."""
    if isinstance(value, str):
        parsed = json.loads(value)
    else:
        parsed = value
    return json.dumps(parsed, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class DriftStatus(str, Enum):
    SAME = "same"
    MOVED = "moved"
    SUPERSEDED = "superseded"
    CHANGED = "changed"
    GONE = "gone"
    UNCHECKED = "unchecked"


def unsafe_relpath(path: str) -> bool:
    """True when a locator path could leave its source folder."""
    clean = path.replace("\\", "/")
    return clean.startswith("/") or (len(clean) > 1 and clean[1] == ":") or ".." in clean.split("/")


class StoreDivergedError(Exception):
    """The derived database holds content that its build did not put there."""


class StoreUnreadableError(Exception):
    """The file of the derived database cannot be read as one."""


class DumpFormatError(ValueError):
    """A line in the dumps that this program does not write."""


class SourceUnreachableError(BaseException):
    """A git source with an origin remote could not be read at its latest remote state.

    Derives from BaseException so that no broad `except Exception` can turn it into
    a fallback to local content; the CLI boundary maps it to exit code 4.
    """


class UntrustedRepositoryError(SourceUnreachableError):
    """The git settings of a folder name a program, and the user has not said that they trust it."""

    waits: str = ""  # the folder to ask the user about, where a command can ask about it


@dataclass(frozen=True)
class Locator:
    kind: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        return canonical_json(self.data)

    def key(self) -> str:
        return self.to_json()


@dataclass(frozen=True)
class Anchor:
    kind: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        return canonical_json(self.data)

    def file_alone(self) -> Anchor:
        """Without a commit, a revision or a hash: what stands in this file now."""
        keep = ("file", "snapshot", "effective_from", "version") if self.kind in ("law", "paper") else ("file", "snapshot")
        return Anchor(self.kind, {k: self.data[k] for k in keep if k in self.data})

    def anchor_id(self) -> str:
        for field_name in ("commit", "revision", "version", "retrieved_at", "sha256"):
            val = self.data.get(field_name)
            if val:
                if field_name == "version" and self.data.get("effective_from"):
                    return f"{self.data['effective_from']}:{val}"
                return str(val)
        return self.to_json()


@dataclass(frozen=True)
class Drift:
    status: DriftStatus
    detail: str = ""
    new_locator: Locator | None = None
    new_anchor: Anchor | None = None
    kept_elsewhere: bool = False  # the content is not on this computer; `detail` says how to get it
    unproved: bool = False  # kept elsewhere, and nothing shows that it still says this: no merge on that
    unread_change: bool = False  # other content than quoted, which is not here to be read


@dataclass(frozen=True)
class CachePolicy:
    allowed: bool
    key: str = ""
    reason: str = ""


@dataclass(frozen=True)
class KBConfig:
    pack: tuple[str, ...]  # one or several; `kb.toml` writes one as a plain string
    store: str = "sqlite"
    codec: str = DEFAULT_FORMAT
    cache: str = "sqlite-cache"
    grouper: str = "none"
    # source -> why it may be read by parsing alone, without a language server
    fallback_ok: Mapping[str, str] = field(default_factory=dict)
    open_by_name: Mapping[str, str] = field(default_factory=dict)  # `[[open_by_name]]`: source -> why a person allows it
    defer_promotion: str = ""  # `[check]`: why a person confirms nothing here for now; "" = C9 fails as ever
    own_reader: Mapping[str, str] = field(default_factory=dict)  # source -> the program of the user that reads it, and why
    identity: Identity = Identity()
    identity_problems: tuple[str, ...] = ()
    timezone: str = ""  # which day a time belongs to when a search names a day; "" = the zone of the computer
    missed: bool = False  # keep the questions without an answer in a list on this machine
    refresh: str = ""  # where the automatic refresh runs, in the words of a person; nothing looks for the schedule
    team: bool = False  # several people use this wiki; `doctor.py` asks more of it
    personal: PersonalData = PersonalData()  # own patterns, and the documents that may hold personal data
    follow: tuple[str, ...] = ()  # ids of the columns whose value is followed through the statements of the code
    unread: tuple[str, ...] = ()  # one sentence for each key of kb.toml that is not read where it stands
    source_bindings: Mapping[str, Mapping[str, Binding]] = field(default_factory=dict)
    dump_compression: str = "none"
    store_doc_passages: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.pack, str):
            object.__setattr__(self, "pack", (self.pack,))


@dataclass(frozen=True)
class Source:
    name: str
    kind: str
    location: str
    main_branch: str | None = None
    settings_json: str = "{}"
    opens_by_name: bool = False  # `kb.toml` [[open_by_name]]: a person allowed its Markdown files that a word in their name closes

    @property
    def settings(self) -> dict[str, Any]:
        held = json.loads(self.settings_json or "{}")
        return held if isinstance(held, dict) else {}  # files of an older format can hold any JSON

    def to_row(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "location": self.location,
            "main_branch": self.main_branch,
            "settings_json": self.settings_json,
        }


@dataclass(frozen=True)
class Node:
    id: str
    type: str
    label: str
    summary: str = ""
    attrs_json: str = "{}"
    origin: str = "extract"
    confidence: str = "heuristic"

    def to_row(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "label": self.label,
            "summary": self.summary,
            "attrs_json": self.attrs_json,
            "origin": self.origin,
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class Edge:
    src: str
    rel: str
    dst: str
    origin: str = "extract"
    confidence: str = "heuristic"

    def to_row(self) -> dict[str, Any]:
        return {
            "src": self.src,
            "rel": self.rel,
            "dst": self.dst,
            "origin": self.origin,
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class Evidence:
    row_key: str
    seq: int
    kind: str
    source: str
    locator_json: str
    anchor_json: str

    def to_row(self) -> dict[str, Any]:
        return {
            "row_key": self.row_key,
            "seq": self.seq,
            "kind": self.kind,
            "source": self.source,
            "locator_json": self.locator_json,
            "anchor_json": self.anchor_json,
        }


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    source: str
    locator_json: str
    anchor_json: str
    parent_id: str | None
    text: str

    def to_row(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "source": self.source,
            "locator_json": self.locator_json,
            "anchor_json": self.anchor_json,
            "parent_id": self.parent_id,
            "text": self.text,
        }


@dataclass(frozen=True)
class Concept:
    key: str
    phrase: str
    confidence: str = "heuristic"

    def to_row(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "phrase": self.phrase,
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class Review:
    row_key: str
    round: int
    verdict: str
    row_sha256: str
    reason: str
    reviewer_checklist_version: str
    reviewed_at: str

    def to_row(self) -> dict[str, Any]:
        return {
            "row_key": self.row_key,
            "round": self.round,
            "verdict": self.verdict,
            "row_sha256": self.row_sha256,
            "reason": self.reason,
            "reviewer_checklist_version": self.reviewer_checklist_version,
            "reviewed_at": self.reviewed_at,
        }


def row_pk_tuple(table: str, row: dict[str, Any]) -> tuple[Any, ...]:
    if table not in TABLE_SPECS:
        raise ValueError(f"unknown table: {table}")
    _, pk_cols = TABLE_SPECS[table]
    return tuple(row[col] for col in pk_cols)


def normalize_row(table: str, row: dict[str, Any]) -> dict[str, Any]:
    """The row with its columns in order and JSON in its one form. ValueError tells every column that is missing, unknown or no number."""
    if table not in TABLE_SPECS:
        raise ValueError(f"unknown table: {table}")
    cols, _ = TABLE_SPECS[table]
    if table in OPTIONAL_COLUMNS:
        row = without_empty(table, row)
        cols = (*cols, *(c for c in OPTIONAL_COLUMNS[table] if c in row))
    faults = []
    if missing := [col for col in cols if col not in row]:
        faults.append(f"table {table} missing column {', '.join(missing)}")
    if len(row) + len(missing) != len(cols):
        faults.append(f"table {table} has unknown column(s): {sorted(set(row) - set(cols))}")
    faults += [
        f"table {table}.{col} must be int, got {type(row[col]).__name__}" for col in cols
        if col in INT_COLUMNS and row.get(col) is not None and (isinstance(row[col], bool) or not isinstance(row[col], int))]
    if faults:
        raise ValueError("; ".join(faults))
    return {col: canonical_json(row[col]) if col in JSON_COLUMNS and row[col] is not None else row[col] for col in cols}


ValuesOf = Callable[[dict[str, Any]], Iterable[Any]]
Differences = dict[tuple[str, tuple[Any, ...]], tuple[dict[str, Any] | None, dict[str, Any] | None]]  # (table, primary key) -> the row before and after


@cache
def _values_in(column: str) -> ValuesOf:
    return lambda row: (row[column],)


class Rows:
    """Canonical in-memory representation of all KB tables."""

    def __init__(self, tables: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self._tables: dict[str, list[dict[str, Any]]] = {t: [] for t in TABLE_ORDER}
        self._found: dict[tuple[str, Any], tuple[ValuesOf, dict[Any, list[dict[str, Any]]]]] = {}  # (table, name) -> what tells the values, value -> rows
        self._kept: dict[Any, tuple[Collection[str], Any]] = {}  # name -> the tables that it was made of, what `once` made
        if tables:
            for t, items in tables.items():
                if t not in TABLE_SPECS:
                    raise ValueError(f"unknown table: {t}")
                self._tables[t] = [normalize_row(t, r) for r in items]
        self.sort_all()

    @classmethod
    def empty(cls) -> "Rows":
        return cls()

    def table(self, name: str) -> list[dict[str, Any]]:
        if name not in TABLE_SPECS:
            raise ValueError(f"unknown table: {name}")
        return list(self._tables[name])

    def set_table(self, name: str, items: list[dict[str, Any]]) -> None:
        if name not in TABLE_SPECS:
            raise ValueError(f"unknown table: {name}")
        normalized = [normalize_row(name, r) for r in items]
        normalized.sort(key=lambda r: row_pk_tuple(name, r))
        self._tables[name] = normalized
        self._forget(name)

    def leave(self, name: str, wanted: Callable[[dict[str, Any]], bool]) -> None:
        """Only these rows of the table stay. What stays is in canonical form and order as before."""
        self._tables[name] = [r for r in self._tables[name] if wanted(r)]
        self._forget(name)

    def renew(self, name: str, items: list[dict[str, Any]]) -> None:
        """The rows that `table` gave, some of them exchanged for one with the same key."""
        self._tables[name] = [new if new is old else normalize_row(name, new) for old, new in zip(self._tables[name], items, strict=True)]
        self._forget(name)

    def upsert(self, table: str, row: dict[str, Any]) -> None:
        if table not in TABLE_SPECS:
            raise ValueError(f"unknown table: {table}")
        norm = normalize_row(table, row)
        self.exchange(table, row_pk_tuple(table, norm), norm)

    def get(self, table: str, pk: tuple[Any, ...]) -> dict[str, Any] | None:
        first = TABLE_SPECS[table][1][0]
        try:
            some = self._with(table, first, _values_in(first), pk[0]) if pk else []
        except TypeError:  # a value that is no key of anything, such as a list
            some = self._tables[table]
        return next((dict(cur) for cur in some if row_pk_tuple(table, cur) == pk), None)

    def find(self, table: str, **where: Any) -> list[dict[str, Any]]:
        """Copies of the rows with these values, in the order of the key. A value may be a collection: a row has one of them.
        `table` and a loop walk the whole table for each question; this walks it once."""
        (first, values), *rest = ((c, {v} if isinstance(v, (str, int)) or v is None else set(v)) for c, v in where.items())
        found = [row for value in values for row in self.having(table, first, _values_in(first), value) if all(row[c] in among for c, among in rest)]
        return found if len(values) == 1 else sorted(found, key=lambda r: row_pk_tuple(table, r))

    def having(self, table: str, name: Any, values_of: ValuesOf, value: Any) -> list[dict[str, Any]]:
        """`find` for a value that is worked out: `values_of` gives those of a row. `name` stands for it, for its answers are kept."""
        return [dict(row) for row in sorted(self._with(table, name, values_of, value), key=lambda r: row_pk_tuple(table, r))]

    def once(self, name: Any, tables: Collection[str], make: Callable[[], Any]) -> Any:
        """What `make` works out of these tables, made again only after one of them has changed. `name` says what it is."""
        if name not in self._kept:
            self._kept[name] = tables, make()
        return self._kept[name][1]

    def _with(self, table: str, name: Any, values_of: ValuesOf, value: Any) -> list[dict[str, Any]]:
        """The rows themselves."""
        if (table, name) not in self._found:
            by_value: dict[Any, list[dict[str, Any]]] = {}
            for row in self.table(table):
                for one in dict.fromkeys(values_of(row)):
                    by_value.setdefault(one, []).append(row)
            self._found[(table, name)] = values_of, by_value
        return self._found[(table, name)][1].get(value, [])

    def _forget(self, table: str) -> None:
        self._found = {key: held for key, held in self._found.items() if key[0] != table}
        self._forget_made(table)

    def _forget_made(self, table: str) -> None:
        self._kept = {name: held for name, held in self._kept.items() if table not in held[0]}

    def exchange(self, table: str, pk: tuple[Any, ...], new: dict[str, Any] | None) -> None:
        """This row, in canonical form, in place of the one with the key; None: that one goes. The table is not walked."""
        rows = self._tables[table]
        at = bisect_left(rows, pk, key=lambda r: row_pk_tuple(table, r))
        gone = [row for row in rows[at:at + 1] if row_pk_tuple(table, row) == pk]  # of two rows with one key the first, as `get`
        rows[at:at + len(gone)] = [] if new is None else [new]
        for (of, _), (values_of, by_value) in self._found.items():
            if of == table:
                for old in gone:
                    for one in dict.fromkeys(values_of(old)):
                        by_value[one] = [row for row in by_value[one] if row is not old]
                if new is not None:
                    for one in dict.fromkeys(values_of(new)):
                        by_value.setdefault(one, []).append(new)
        self._forget_made(table)

    def unlike(self, stored: "Rows") -> "Differences":
        """What stands here otherwise than in `stored`, in the order of the tables and their keys, and last what is gone."""
        before, after = ({(t, row_pk_tuple(t, r)): r for t in TABLE_ORDER for r in rows.table(t)} for rows in (stored, self))
        return {
            **{key: (before.get(key), row) for key, row in after.items() if before.get(key) != row},
            **{key: (row, None) for key, row in before.items() if key not in after}}

    def by_key(self, table: str) -> dict[tuple[Any, ...], dict[str, Any]]:
        """Every row by its key, for who needs them all. Of two rows with one key the first, as `get`."""
        found: dict[tuple[Any, ...], dict[str, Any]] = {}
        for row in self.table(table):
            found.setdefault(row_pk_tuple(table, row), row)
        return found

    def delete(self, table: str, pk: tuple[Any, ...]) -> bool:
        there = self.get(table, pk) is not None
        if there:
            self.exchange(table, pk, None)
        return there

    def sort_all(self) -> None:
        for t in TABLE_ORDER:
            self._tables[t].sort(key=lambda r: row_pk_tuple(t, r))
        self._found, self._kept = {}, {}

    def to_dict(self) -> dict[str, list[dict[str, Any]]]:
        return {t: [dict(r) for r in self._tables[t]] for t in TABLE_ORDER}

    def copy(self) -> "Rows":
        """New rows with the same content. They are in canonical form and order already."""
        return Rows.in_order(self.to_dict())

    @classmethod
    def in_order(cls, tables: dict[str, list[dict[str, Any]]]) -> "Rows":
        """Rows that are in canonical form and in the order of their keys already, as `table` gives them."""
        made = cls()
        made._tables |= tables
        return made

    def counts(self) -> dict[str, int]:
        return {t: len(self._tables[t]) for t in TABLE_ORDER}


@dataclass(frozen=True)
class DumpState:
    """Everything a command needs to know about the dumps, from one read of the files."""

    rows: Rows
    fingerprint: str
    format_errors: list[str]
    times: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # row key -> its lines of `row_time`
    notes: dict[str, str] = field(default_factory=dict)  # cited text -> when its change was first noticed
    deletions: Any = None  # `domain.removal.Deletions`; what they hide is in no reader's rows
    beside: dict[str, Any] = field(default_factory=dict)  # deleted key -> what a merge brought beside it
    uids: dict[Any, int] = field(default_factory=dict)  # (table, primary key) -> the number of the row
    dates: Any = None  # `domain.record_date.RowTimes`, what `times` comes to, where it was known already; `times` is empty then


@dataclass(frozen=True)
class DumpLine:
    """One line of a dump file as `migrate.py --format` reads it: the row without its number, or why nobody can read it."""

    table: str
    number: int  # its place in the file, from 1
    row: dict[str, Any] | None  # None where `problem` or `repair` says why
    uid: str | None = None  # the number that the line has, as its text
    problem: str = ""  # never a word of what stands in the line
    repair: str = ""  # what was put right by itself; with no row, the line holds none that would be missed
    text: str = ""  # what stands in the line; it may be private and is masked wherever it is shown
    name: str = ""  # of the file (`domain/table_files.py`), where it is a part of the table

    @property
    def file(self) -> str:
        return f"dumps/{path_of(self.name or self.table)}"


@dataclass(frozen=True)
class Change:
    """One mutation applied through the KnowledgeStore gateway."""

    op: str  # "upsert" | "delete"
    table: str
    row: dict[str, Any]


@dataclass(frozen=True)
class ApplyResult:
    ok: bool
    applied: int = 0
    error: str = ""

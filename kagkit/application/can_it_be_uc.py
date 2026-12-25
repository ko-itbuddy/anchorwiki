"""The facts of a wiki from which domain/can_it_be.py judges whether a column can come to be empty.

What each writer does with the empty value is not stored with the table: it comes in through one place, `DecidedWriters`.
Without it every writer is undecided, and the verdict is "unknown" as long as anything writes the table.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from kagkit.application.db_kb_uc import DdlSetting, Pinned, SqlFiles, ddl_setting
from kagkit.application.index_uc import STALE, USE_KIND, SourceStatus, states_now
from kagkit.application.relations_uc import edge_key, where_of
from kagkit.application.sources import resolve_source
from kagkit.domain.can_it_be import (
    EMPTY, Calculated, Chain, Definition, Facts, ForeignKey, SourceRead, Verdict, Writer, can_it_be,
)
from kagkit.domain.db_schema import Inherit, Statement, is_undo_file
from kagkit.domain.filters import Condition, Where
from kagkit.domain.model import REFUTED, TOOL_CHECKED, Source, SourceUnreachableError
from kagkit.domain.names import keys_of_name
from kagkit.domain.pack_schema import Pack
from kagkit.domain.reach import BEHIND, NEVER_READ, NO_READER, NOT_ASKED, READ_FAILED
from kagkit.domain.relations import IN
from kagkit.domain.table_access import DELETE, EITHER, WRITES
from kagkit.domain.value_use import UNCONFIRMED
from kagkit.domain.writer_rules import CONTRADICTED, FILLED, GAP, MAX_CANDIDATES, NONE, OPEN
from kagkit.ports.ddl import DdlReader
from kagkit.ports.protocols import VersionControl, WorkspaceFS
from kagkit.ports.route_map import SourceTree

if TYPE_CHECKING:
    from kagkit.application.view_uc import CheckedView

READ_IN_PART = "read-in-part"
_DDL = "ddl"  # among the kinds that were read of a source: its table definitions
_SETS = WRITES - {DELETE}  # a deleted row holds no empty value
_NOT_SEEN = "unknown"  # the database of a table that only code names

# Of the statements in definition files that define no table: these run other statements, whatever they name …
_RUNS = frozenset({"TRIGGER", "PROCEDURE", "FUNCTION", "EVENT", "RULE", "AGGREGATE", "ROUTINE", "DO", "CALL", "PREPARE", "EXECUTE"})
# … these write no value into a table that they name, and every other one may.
_WRITES_NOTHING = frozenset("DELETE TRUNCATE DROP GRANT REVOKE COMMENT LOCK UNLOCK ANALYZE OPTIMIZE CHECK REPAIR SHOW DESCRIBE DESC EXPLAIN".split())

# (view, id of the column, ids of the functions that write its table) -> one `Writer` for EACH statement of them that writes
# the table: `rel` says which of creates, updates, writes it is; `if_empty` is NOT_NAMED only when a tool proved that the statement
# does not name the column, and UNCONFIRMED when no tool could decide it. A function that is left out counts as undecided.
DecidedWriters = Callable[["CheckedView", str, Sequence[str]], Iterable[Writer]]


@dataclass(frozen=True)
class SqlReading:
    """How definition files are read again, for the statements that the wiki keeps no row of."""

    tree_at: Callable[[Pinned], SourceTree]
    make_reader: Callable[[], DdlReader]


def nobody_decided(view: CheckedView, column: str, functions: Sequence[str]) -> tuple[Writer, ...]:
    return ()


def can_column_be(
    view: CheckedView, pack: Pack, column: str, sources: Sequence[Mapping[str, Any]], vcs: VersionControl | None, fs: WorkspaceFS, kb_dir: str,
    *, wished: str = EMPTY, sql: SqlReading | None = None, decided: DecidedWriters = nobody_decided,
    chains: Sequence[Chain] = (), calculated: Sequence[Calculated] = (),
) -> Verdict | None:
    """`column`: its id; None when no table of this wiki has it. `sources`: the registered ones of this wiki. `vcs` or `sql` None: no code or no definition file can be
    read here. `chains`, `calculated`: how the value reaches the column and what is made from it, as far as somebody followed it."""
    facts = facts_of(view, pack, column, sources, vcs, fs, kb_dir, sql=sql, decided=decided)
    return None if facts is None else can_it_be(replace(facts, chains=tuple(chains), calculated=tuple(calculated)), wished)


def facts_of(
    view: CheckedView, pack: Pack, column: str, sources: Sequence[Mapping[str, Any]], vcs: VersionControl | None, fs: WorkspaceFS, kb_dir: str,
    *, sql: SqlReading | None = None, decided: DecidedWriters = nobody_decided,
) -> Facts | None:
    with getattr(view.full, "reading", nullcontext)():
        nodes, edges = view.full.neighbours([column])
        here = {str(n["id"]): n for n in nodes}
        tables = [str(e["src"]) for e in edges if e["rel"] == "has" and e["dst"] == column and here.get(str(e["src"]), {}).get("type") == "table"]
        if column not in here or len(tables) != 1:
            return None
        table = here[tables[0]]
        code = [raw for raw in sources if pack.adapter_of(str(raw["kind"])) == "code"]
        links = view.full.neighbours([tables[0]], direction=IN)[1]
        writing = [e for e in links if e["rel"] in _SETS and e["dst"] == tables[0]]
        others = _others(str(table["label"]), _pinned(code, vcs, fs, kb_dir), sql)
        return Facts(
            column, _sources(view, pack, code, vcs, fs, kb_dir), _open_places(view, pack, table), _writers(view, pack, column, tables[0], writing, decided),
            _definition(view, pack, here[column], table, [e for e in edges if e["rel"] == "references" and e["src"] == column], others),
        )


# --- how far the code was read


def _sources(
    view: CheckedView, pack: Pack, code: Sequence[Mapping[str, Any]], vcs: VersionControl | None, fs: WorkspaceFS, kb_dir: str,
) -> tuple[SourceRead, ...]:
    """The code sources, and the linked wikis: their code was not asked."""
    linked = [SourceRead(kb, why=NOT_ASKED) for kb in sorted({link.kb for link in view.links})]
    if vcs is None:
        return (*(SourceRead(str(raw["name"]), why=READ_FAILED) for raw in code), *linked)
    return (*(SourceRead(s.source, s.indexed, _why_not_whole(s)) for s in states_now(view.full, pack, code, vcs, fs, kb_dir)), *linked)


def _why_not_whole(state: SourceStatus) -> str:
    if state.error or state.mixed:
        return READ_FAILED
    if state.without((USE_KIND,)):
        return NEVER_READ
    kinds = [state.coverage[kind] for kind in (USE_KIND, _DDL) if kind in state.coverage]
    if state.behind or STALE in kinds:
        return BEHIND
    if state.not_read:
        return NO_READER
    return "" if {*kinds} <= {"full", "none"} else READ_IN_PART  # none: it holds no file for these readers


# --- the rows of the table


def why_not(view: CheckedView, *rows: str) -> str:
    """Why one of these rows does not hold as a tool read it; "" when all do."""
    if any(row in view.refuted for row in rows):
        return REFUTED
    found = sorted(str(entry["status"]) for row in rows for entry in view.stale.get(row, ()))
    return found[0] if found else "downgraded" if any(row in view.downgraded for row in rows) else ""


def by_tool(row: Mapping[str, Any]) -> bool:
    return row.get("origin") == "extract" and row.get("confidence") in (TOOL_CHECKED, "confirmed")


def _places(view: CheckedView, pack: Pack, rows: Iterable[str]) -> dict[str, str]:
    wanted = list(dict.fromkeys(rows))
    return {row: where_of(pack, proofs[0]) for row, proofs in view.full.evidence_of(wanted).items() if proofs} if wanted else {}


def _writers(
    view: CheckedView, pack: Pack, column: str, table: str, writing: Sequence[Mapping[str, Any]], decided: DecidedWriters,
) -> tuple[Writer, ...]:
    """Every stored writer with what was decided of its statements; `unconfirmed` where nothing was."""
    keys = [edge_key(e) for e in writing]
    for findings in (view.stale, view.refuted, view.downgraded):
        findings.read([*keys, *(f"node:{e['src']}" for e in writing), f"node:{table}"])  # at once, not one by one
    places = _places(view, pack, keys)
    stored = {}
    for edge, key in zip(writing, keys):
        why = why_not(view, key, f"node:{edge['src']}", f"node:{table}")
        stored[str(edge["src"]), str(edge["rel"])] = Writer(id=str(edge["src"]), rel=str(edge["rel"]), where=places.get(key, ""), why=why, tool=by_tool(edge))
    for key in view.refuted_at.get(table, ()):  # that somebody refuted it is no proof of a tool that it does not write
        src, _, rest = str(key).removeprefix("edge:").partition("|")
        rel, _, dst = rest.partition("|")
        if rel in _SETS and dst == table:
            stored[src, rel] = Writer(id=src, rel=rel, why=REFUTED)
    said = list(decided(view, column, sorted({one for one, _ in stored})))
    told = {(w.id, w.rel) for w in said}
    out = [replace(w, if_empty=UNCONFIRMED) for key, w in stored.items() if key not in told]
    for one in said:
        link = stored.get((one.id, one.rel))
        # What is said of a statement holds no better than that the function writes this table.
        out.append(replace(one, why=one.why or link.why, tool=one.tool and link.tool) if link else replace(one, tool=False))
    return tuple(sorted(out, key=lambda w: (w.id, w.rel, w.where)))


def _definition(
    view: CheckedView, pack: Pack, column: Mapping[str, Any], table: Mapping[str, Any], keys: Sequence[Mapping[str, Any]], others: tuple[str, ...] | None,
) -> Definition:
    attrs, of_table = json.loads(column.get("attrs_json") or "{}"), json.loads(table.get("attrs_json") or "{}")
    rows = [f"node:{column['id']}", f"node:{table['id']}", f"edge:{table['id']}|has|{column['id']}"]
    places = _places(view, pack, [rows[0], *(edge_key(e) for e in keys)])
    seen = of_table.get("database", _NOT_SEEN) != _NOT_SEEN
    nullable = attrs.get("nullable") if seen else None
    return Definition(
        where=places.get(rows[0], ""), why=why_not(view, *rows), tool=by_tool(column) and by_tool(table),
        nullable=nullable, has_default=bool(attrs.get("has_default") or attrs.get("auto_increment")) if seen else None, generated=bool(attrs.get("generated")),
        complete=seen and not of_table.get("incomplete"),
        # What the key does when its other end goes is not stored. A column that refuses NULL is never set to it.
        foreign_keys=tuple(ForeignKey(where=places.get(edge_key(e), ""), why=why_not(view, edge_key(e)), tool=by_tool(e), sets_empty=False if nullable is False else None)
                           for e in keys),
        others=others,
    )


# --- what may write the table without a relation to it


def _open_places(view: CheckedView, pack: Pack, table: Mapping[str, Any]) -> tuple[str, ...]:
    """Open places and untied connections that may write this table. One that a model or a person closed counts as open until its
    row is confirmed; one that names other tables only is none, unless its list was cut."""
    store, one = view.full, str(table["id"])
    ours = {one, "schema." + one.removeprefix("table.").rpartition("/")[0]}
    where = Where(types=(GAP,), conditions=(
        Condition("rel", "in", (*sorted(_SETS), EITHER, "binding"), (GAP,)), Condition("state", "in", (OPEN, FILLED, CONTRADICTED, NONE), (GAP,))))
    found = store.matching(where)
    gaps = store.neighbours(sorted(found), depth=0)[0] if found else []
    told = [(gap, json.loads(gap.get("attrs_json") or "{}")) for gap in gaps]
    confirmed = _confirmed(view, {str(attrs["filled_by"]) for _, attrs in told if attrs.get("state") == FILLED and attrs.get("filled_by")})
    may: list[str] = []
    for gap, attrs in told:
        base = str(attrs.get("base") or "")
        if attrs.get("rel") == "binding" and base and not base.startswith("db:"):
            continue  # an address or a queue
        closed = attrs.get("filled_by") in confirmed if attrs["state"] == FILLED else attrs["state"] == NONE and gap.get("confidence") == "confirmed"
        among = json.loads(attrs.get("candidates") or "[]")
        if not closed and (not among or len(among) >= MAX_CANDIDATES or not ours.isdisjoint(among)):
            may.append(f"node:{gap['id']}")
    namesakes = [str(n["id"]) for n in store.under_names(keys_of_name(str(table["label"]).lower()))
                 if n["type"] == "table" and str(n["label"]).lower() == str(table["label"]).lower() and n["id"] != one
                 and json.loads(n.get("attrs_json") or "{}").get("database", _NOT_SEEN) == _NOT_SEEN]
    if namesakes:  # code names a table like this one, and nobody knows of which database
        may += [edge_key(e) for e in store.neighbours(namesakes, direction=IN)[1] if e["rel"] in _SETS]
    places = _places(view, pack, may)
    return tuple(sorted({places.get(row, row) for row in may}))


def _confirmed(view: CheckedView, rows: Collection[str]) -> set[str]:
    """Those of these rows, relations and bindings, that were confirmed and hold."""
    nodes = sorted(row.removeprefix("node:") for row in rows if row.startswith("node:"))
    ends = sorted({row.removeprefix("edge:").partition("|")[0] for row in rows if row.startswith("edge:")})
    found = {f"node:{n['id']}": n for n in view.current.neighbours(nodes, depth=0)[0]} if nodes else {}
    found |= {edge_key(e): e for e in view.current.neighbours(ends)[1]} if ends else {}
    return {key for key, row in found.items() if key in rows and row["confidence"] == "confirmed"}


# --- what the definition files hold beside the tables


def _pinned(code: Sequence[Mapping[str, Any]], vcs: VersionControl | None, fs: WorkspaceFS, kb_dir: str) -> dict[str, tuple[Source, str]] | None:
    """The latest commit of each code source; None when one of them cannot be read."""
    if vcs is None:
        return None
    try:
        return {src.name: (src, vcs.head(src)) for src in (resolve_source(raw, kb_dir, fs) for raw in code)}
    except (OSError, RuntimeError, SourceUnreachableError):
        return None


def _others(table: str, pinned: Pinned | None, sql: SqlReading | None) -> tuple[str, ...] | None:
    """Places in the SQL files of all code sources that may write `table` unseen. All files, not only those of the setting `ddl`:
    a trigger may stand beside the definitions."""
    if pinned is None or sql is None:
        return None
    try:
        settings = {name: ddl_setting(src) for name, (src, _) in pinned.items()}
        tree, reader, wants = sql.tree_at(pinned), sql.make_reader(), SqlFiles()
        found: set[str] = set()
        for name in pinned:
            loaded = tree.load(name, "", (wants,))
            found |= {f"{name}:{lost.file}" for lost in loaded.unread if wants.language(lost.file)}
            found |= _in_files(table, name, {file: text for file, text in loaded.files.items() if not is_undo_file(file)}, settings[name], reader)
        return tuple(sorted(found))
    except (ImportError, OSError, RuntimeError, SourceUnreachableError, ValueError):
        return None  # nobody could look


def _in_files(table: str, source: str, files: Mapping[str, str], setting: DdlSetting | None, reader: DdlReader) -> set[str]:
    shown = {file: reader.dialects(file, text) for file, text in files.items()}
    everywhere = frozenset[str]().union(*shown.values())
    found = set()
    for file, text in files.items():
        own = shown[file] or everywhere
        dialect = setting.dialect if setting and setting.dialect else next(iter(own)) if len(own) == 1 else ""
        lines = text.splitlines()
        for statement in reader.read(source, file, text, dialect).statements:
            at = statement.place
            if _may_write(table, statement, "\n".join(lines[at.line - 1:at.line_end])):
                found.add(f"{source}:{file}:{at.line}")
    return found


def _may_write(table: str, statement: Statement, text: str) -> bool:
    """Whether a statement that defines no table may change its rows, now or when it is called."""
    if ends := [change.table.name for change in statement.changes if isinstance(change, Inherit)]:
        # What is written into a partition stands in this table too, and the other way round.
        return table.lower() in {name.lower() for name in (*ends, statement.table.name if statement.table else "")}
    if statement.action not in ("skipped", "unread", "view", "defines", "calls"):
        return False
    words = statement.kind.split()
    if words and words[0] in _WRITES_NOTHING:
        return False
    return not _RUNS.isdisjoint(words) or _names(table, text)


def _names(table: str, text: str) -> bool:
    """Whether the name stands in the text, in any letters; a longer name that holds it is another one."""
    table, text = table.lower(), text.lower()
    if not all(letter.isalnum() or letter in "_$" for letter in table):
        return table in text
    return table in "".join(letter if letter.isalnum() or letter in "_$" else " " for letter in text).split()


__all__ = ["DecidedWriters", "SqlReading", "by_tool", "can_column_be", "facts_of", "nobody_decided", "why_not"]

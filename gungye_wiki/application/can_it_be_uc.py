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

from gungye_wiki.application.db_kb_uc import DdlSetting, Pinned, SqlFiles, ddl_setting
from gungye_wiki.application.index_uc import STALE, USE_KIND, SourceStatus, states_now
from gungye_wiki.application.relations_uc import edge_key, where_of
from gungye_wiki.application.sources import resolve_source
from gungye_wiki.domain.can_it_be import (
    EMPTY, Calculated, Chain, Definition, Facts, ForeignKey, SourceRead, Verdict, Writer, can_it_be,
)
from gungye_wiki.domain.column_types import first_word, is_own, key_may_be_empty
from gungye_wiki.domain.db_schema import MYSQL, POSTGRES, AddColumn, Inherit, RenameTo, Statement, is_undo_file
from gungye_wiki.domain.filters import Condition, Where
from gungye_wiki.domain.model import REFUTED, TOOL_CHECKED, Source, SourceUnreachableError
from gungye_wiki.domain.names import keys_of_name
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.reach import BEHIND, NEVER_READ, NO_READER, NOT_ASKED, READ_FAILED
from gungye_wiki.domain.relations import IN
from gungye_wiki.domain.table_access import DELETE, EITHER, READ, WRITES
from gungye_wiki.domain.table_named import CodeText, Lines, names, open_lines
from gungye_wiki.domain.value_use import UNCONFIRMED
from gungye_wiki.domain.writer_rules import CONTRADICTED, FILLED, GAP, MAX_CANDIDATES, NONE, OPEN
from gungye_wiki.ports.ddl import DdlReader
from gungye_wiki.ports.protocols import VersionControl, WorkspaceFS
from gungye_wiki.ports.route_map import NamingTree, SourceTree

if TYPE_CHECKING:
    from gungye_wiki.application.view_uc import CheckedView

READ_IN_PART = "read-in-part"
_DDL = "ddl"  # among the kinds that were read of a source: its table definitions
_SETS = WRITES - {DELETE}  # a deleted row holds no empty value
_NOT_SEEN = "unknown"  # the database of a table that only code names

# Of the statements in definition files that define no table: these run other statements, whatever they name …
_RUNS = frozenset({"TRIGGER", "PROCEDURE", "FUNCTION", "EVENT", "RULE", "AGGREGATE", "ROUTINE", "DO", "CALL", "PREPARE", "EXECUTE"})
# … these write no value into a table that they name, and every other one may.
_WRITES_NOTHING = frozenset("DELETE TRUNCATE DROP GRANT REVOKE COMMENT LOCK UNLOCK ANALYZE OPTIMIZE CHECK REPAIR SHOW DESCRIBE DESC EXPLAIN".split())

_DEFINES = frozenset({"create", "like", "alter", "rename"})  # in a file that is no definition file they say something that nobody applied
_SQLITE_MARKS = ("sqlite", "libsql", "turso", "d1_databases", "d1database", "@cloudflare/d1")

# (view, id of the column, ids of the functions that write its table) -> one `Writer` for EACH statement of them that writes
# the table: `rel` says which of creates, updates, writes it is; `if_empty` is NOT_NAMED only when a tool proved that the statement
# does not name the column, and UNCONFIRMED when no tool could decide it. A function that is left out counts as undecided.
DecidedWriters = Callable[["CheckedView", str, Sequence[str]], Iterable[Writer]]


@dataclass(frozen=True)
class SqlReading:
    """How definition files are read again, for the statements that the wiki keeps no row of."""

    tree_at: Callable[[Pinned], NamingTree]
    make_reader: Callable[[], DdlReader]
    texts_in: Callable[[str, str], Sequence[CodeText] | None]  # path, content -> the texts of a program; None: every line of the file counts


@dataclass(frozen=True)
class Beside:
    """What was found of a table beside its rows in the wiki. Places are `source:file:line`."""

    others: tuple[str, ...]  # statements of SQL files that may write it unseen, or change its definition
    unread: tuple[str, ...] = ()  # places that name it and that nobody decided
    limits: tuple[str, ...] = ()  # what may refuse NULL although the column is written as taking it
    added: tuple[str, ...] = ()  # where the column came to a table that may hold rows, without a value for them
    sqlite: bool = False  # the code names it: there a key takes NULL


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
        links = view.full.edges_of([tables[0]], rel=_SETS, direction=IN)
        writing = [e for e in links if e["dst"] == tables[0]]
        beside = _beside(view, table, here[column], _pinned(code, vcs, fs, kb_dir), sql)
        return Facts(
            column, _sources(view, pack, code, vcs, fs, kb_dir), _open_places(view, pack, table), _writers(view, pack, column, tables[0], writing, decided),
            _definition(view, pack, here[column], table, [e for e in edges if e["rel"] == "references" and e["src"] == column], beside),
            None if beside is None else beside.unread,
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
    view: CheckedView, pack: Pack, column: Mapping[str, Any], table: Mapping[str, Any], keys: Sequence[Mapping[str, Any]], beside: Beside | None,
) -> Definition:
    attrs, of_table = json.loads(column.get("attrs_json") or "{}"), json.loads(table.get("attrs_json") or "{}")
    rows = [f"node:{column['id']}", f"node:{table['id']}", f"edge:{table['id']}|has|{column['id']}"]
    places = _places(view, pack, [rows[0], *(edge_key(e) for e in keys)])
    seen = of_table.get("database", _NOT_SEEN) != _NOT_SEEN
    nullable = attrs.get("nullable") if seen else None
    if beside and beside.sqlite and attrs.get("key") == "primary" and key_may_be_empty(str(attrs.get("type", ""))):
        nullable = None
    return Definition(
        where=places.get(rows[0], ""), why=why_not(view, *rows), tool=by_tool(column) and by_tool(table),
        nullable=nullable, has_default=bool(attrs.get("has_default") or attrs.get("auto_increment")) if seen else None, generated=bool(attrs.get("generated")),
        complete=seen and not of_table.get("incomplete"),
        # What the key does when its other end goes is not stored. A column that refuses NULL is never set to it.
        foreign_keys=tuple(ForeignKey(where=places.get(edge_key(e), ""), why=why_not(view, edge_key(e)), tool=by_tool(e), sets_empty=False if nullable is False else None)
                           for e in keys),
        others=beside.others if beside else None,
        limits=(*(beside.limits if beside else ()), *(() if is_own(str(attrs.get("type", ""))) else (places.get(rows[0], "") or str(column["id"]),))),
        added=beside.added if beside and nullable is not False else (),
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
        may += [edge_key(e) for e in store.edges_of(namesakes, rel=_SETS, direction=IN)]
    places = _places(view, pack, may)
    return tuple(sorted({places.get(row, row) for row in may}))


def _confirmed(view: CheckedView, rows: Collection[str]) -> set[str]:
    """Those of these rows, relations and bindings, that were confirmed and hold."""
    nodes = sorted(row.removeprefix("node:") for row in rows if row.startswith("node:"))
    ends = sorted({row.removeprefix("edge:").partition("|")[0] for row in rows if row.startswith("edge:")})
    found = {f"node:{n['id']}": n for n in view.current.neighbours(nodes, depth=0)[0]} if nodes else {}
    found |= {edge_key(e): e for e in view.current.edges_of(ends)} if ends else {}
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


def _beside(view: CheckedView, table: Mapping[str, Any], column: Mapping[str, Any], pinned: Pinned | None, sql: SqlReading | None) -> Beside | None:
    """None: nobody could look."""
    if pinned is None or sql is None:
        return None
    try:
        read, classes = _read_already(view, str(table["label"]))
        kind = str(json.loads(column.get("attrs_json") or "{}").get("type", ""))
        settings = {name: ddl_setting(src) for name, (src, _) in pinned.items()}
        return look_beside(str(table["label"]), str(column["label"]).rpartition(".")[2], kind, sql.tree_at(pinned), settings, sql, read, classes)
    except (ImportError, OSError, RuntimeError, SourceUnreachableError, ValueError):
        return None


def look_beside(
    table: str, column: str, kind: str, tree: NamingTree, settings: Mapping[str, DdlSetting | None], sql: SqlReading,
    read: Mapping[tuple[str, str], Sequence[Lines]], classes: Collection[str] = (),
) -> Beside:
    """Everything that is committed in these sources and may write the table or change what the column (its type: `kind`) takes. `read`: (source, file)
    -> the lines of the statements of code from which a reader made something. `classes`: those that stand for the table by a rule of a framework."""
    found = _InSql(table, column, first_word(kind), sql.make_reader())
    for name, setting in settings.items():
        found.source(name, tree, setting)
    decided = {at: [*read.get(at, ()), *found.read.get(at, ())] for at in (*read, *found.read)}
    terms = [table, *_SQLITE_MARKS, *sorted(found.former), *sorted(_implicit_models(table))]
    files = {name: tree.naming(name, terms) for name in settings}
    discovered = set(classes) | _declared_models(table, files)
    unread = _unread_names(table, discovered, files, tree, sql, decided, found.former)
    sqlite = any(
        mark in low
        for these in files.values()
        for text in these.values()
        for low in (text.lower(),)
        for mark in _SQLITE_MARKS
    )
    others, open_there, limits, added = (tuple(sorted(places)) for places in (found.others, unread, found.limits, found.added))
    return Beside(others, open_there, limits, added, sqlite)


# --- the places that name the table


def _read_already(view: CheckedView, table: str) -> tuple[dict[tuple[str, str], list[Lines]], set[str]]:
    """((source, file) -> the lines of statements from which a reader made a relation or an open place, the classes that stand for the table).
    A relation to a table of this name in another database counts too: that statement is decided."""
    store = view.full
    tables = [str(n["id"]) for n in store.under_names(keys_of_name(table.lower())) if n["type"] == "table" and str(n["label"]).lower() == table.lower()]
    uses = store.edges_of(tables, rel=(READ, *WRITES), direction=IN) if tables else []
    gaps = store.matching(Where(types=(GAP,), conditions=(Condition("rel", "in", (READ, *sorted(WRITES), EITHER), (GAP,)),)))
    by = {edge_key(e): str(e["src"]).rpartition("::")[2] for e in uses}
    read: dict[tuple[str, str], list[Lines]] = {}
    classes: set[str] = set()
    for row, proofs in store.evidence_of([*by, *(f"node:{gap}" for gap in sorted(gaps))]).items():
        for proof in proofs:
            at = json.loads(proof["locator_json"])
            if "path" not in at or "line" not in at:
                continue
            read.setdefault((str(proof["source"]), str(at["path"])), []).append((int(at["line"]), int(at.get("line_end") or at["line"])))
            name = str(at.get("symbol") or "")
            if row in by and name and name != by[row] and (last := name.rpartition(".")[2])[:1].isupper():
                classes.add(last)  # a framework gives the table its name after this class
    return read, classes


def _implicit_models(table: str) -> set[str]:
    """Candidate ORM class names derived from a prefixed table name (e.g. `shop_score` -> `Score`)."""
    low = table.lower()
    if "_" not in low:
        return set()
    parts = [p for p in low.split("_") if p]
    if len(parts) < 2:
        return set()
    suffix = parts[1:]
    return {"".join(word.capitalize() for word in suffix)}


def _declared_models(table: str, files: Mapping[str, Mapping[str, str]]) -> set[str]:
    """Implicit ORM model names that actually appear as class declarations in the fetched files."""
    candidates = _implicit_models(table)
    if not candidates:
        return set()
    found: set[str] = set()
    for these in files.values():
        for text in these.values():
            for model in candidates:
                for opener in (f"class {model}(", f"class {model}:", f"class {model} "):
                    if opener in text:
                        found.add(model)
                        break
    return found


def _is_dbt_model(file: str, table: str) -> bool:
    """Whether a SQL file follows dbt's `models/<table_name>.sql` convention."""
    norm = file.replace("\\", "/").lower()
    if not norm.startswith("models/") and "/models/" not in norm:
        return False
    stem = norm.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    low = table.lower()
    return stem == low or (stem.endswith(f"_{low}") and len(stem) > len(low) + 1)


def _unread_names(
    table: str, classes: set[str], files: Mapping[str, Mapping[str, str]], tree: NamingTree, sql: SqlReading,
    read: Mapping[tuple[str, str], Sequence[Lines]], former: Collection[str] = (),
) -> set[str]:
    """Each place in a committed file that names the table, a former name, or a class that stands for it, and that nobody decided."""
    found: set[str] = set()
    held = {(source, path): text for source, these in files.items() for path, text in these.items() if SqlFiles().language(path) != "sql"}
    texts = {at: sql.texts_in(at[1], text) for at, text in held.items()}
    classes = classes | {one.owner for these in texts.values() for one in these or () if one.owner and names(table, one.text)}
    if classes := {one for one in classes if one.lower() != table.lower()}:
        more = {(source, path): text for source in files for path, text in tree.naming(source, sorted(classes)).items() if SqlFiles().language(path) != "sql"}
        texts |= {at: sql.texts_in(at[1], text) for at, text in more.items() if at not in held}
        held |= more
    wanted = {table, *classes}
    for (source, path), these in texts.items():
        if not held[source, path]:
            found.add(f"{source}:{path}")  # it is not opened
        found |= {
            f"{source}:{path}:{line}"
            for line in open_lines(held[source, path], these, wanted, read.get((source, path), ()), former=former)
        }
    return found


# --- the SQL files


class _InSql:
    """The statements of all SQL files of all code sources, not only those of the setting `ddl`: a trigger may stand beside the definitions."""

    def __init__(self, table: str, column: str, kind: str, reader: DdlReader) -> None:
        self.table, self.column, self.kind, self.reader = table, column.lower(), kind, reader
        self.others, self.limits, self.added, self.former = set[str](), set[str](), set[str](), set[str]()
        self.read: dict[tuple[str, str], list[Lines]] = {}

    def source(self, name: str, tree: SourceTree, setting: DdlSetting | None) -> None:
        wants = SqlFiles()
        loaded = tree.load(name, "", (wants,))
        self.others |= {f"{name}:{lost.file}" for lost in loaded.unread if wants.language(lost.file)}
        files = {file: text for file, text in loaded.files.items() if not is_undo_file(file)}
        shown = {file: self.reader.dialects(file, text) for file, text in files.items()}
        everywhere = frozenset[str]().union(*shown.values())
        for file, text in files.items():
            own = shown[file] or everywhere
            # Nobody says which server reads it: then it counts what either of them would do.
            dialects = [setting.dialect] if setting and setting.dialect else sorted(own) if len(own) == 1 else [MYSQL, POSTGRES]
            defines = setting is not None and (not setting.paths or any(file == path or file.startswith(f"{path}/") for path in setting.paths))
            for dialect in dialects:
                self._file(name, file, text, dialect, defines)

    def _file(self, source: str, file: str, text: str, dialect: str, defines: bool) -> None:
        lines, made = text.splitlines(), False
        if not defines and _is_dbt_model(file, self.table) and text.strip():
            self.others.add(f"{source}:{file}:1")
        for statement in self.reader.read(source, file, text, dialect).statements:
            at = statement.place
            said, place = "\n".join(lines[at.line - 1:at.line_end]), f"{source}:{file}:{at.line}"
            if statement.action in ("alter", "rename") and statement.table is not None:
                if any(isinstance(c, RenameTo) and c.table.name.lower() == self.table.lower() for c in statement.changes):
                    if statement.table.name.lower() != self.table.lower():
                        self.former.add(statement.table.name)
            ours = statement.table is not None and statement.table.name.lower() == self.table.lower()
            if _may_write(self.table, statement, said) or not defines and statement.action in _DEFINES and (ours or names(self.table, said)):
                self.others.add(place)
            elif defines and statement.action not in ("skipped", "unread"):
                self.read.setdefault((source, file), []).append((at.line, at.line_end))
            made |= ours and statement.action in ("create", "like")
            if ours and statement.action in _DEFINES and names("check", said) or "DOMAIN" in statement.kind.split() and names(self.kind, said):
                self.limits.add(place)
            if ours and not made and statement.action == "alter" and any(self._leaves_empty(change) for change in statement.changes):
                self.added.add(place)

    def _leaves_empty(self, change: object) -> bool:
        """The rows that are there already get no value for the new column."""
        if not isinstance(change, AddColumn) or change.column.name.lower() != self.column:
            return False
        return change.column.nullable is not False and not (change.column.has_default or change.column.auto_increment or change.column.generated)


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
    return not _RUNS.isdisjoint(words) or names(table, text)


__all__ = ["Beside", "DecidedWriters", "SqlReading", "by_tool", "can_column_be", "facts_of", "look_beside", "nobody_decided", "why_not"]

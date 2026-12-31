"""Write what was read about databases into the KB: tables, their use by code, and what is unknown.

Owned here: tool rows of the types and relations below, and gaps of the kinds in `GAP_KINDS`.
Functions belong to the map; one is added only when it is missing or no longer where it was.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from gungye_wiki.application.follow_renames_uc import follow_renames, write_renamed
from gungye_wiki.application.gateway import apply_gateway_changes
from gungye_wiki.application.index_uc import INDEX, index_row
from gungye_wiki.application.keep_anchors import keep_stored_anchors
from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.code_facts import SymbolFact
from gungye_wiki.domain.code_map import CodePlace
from gungye_wiki.domain.db_schema import Column, Place, Reference, Statement, Table, database_id, schema_id, table_id
from gungye_wiki.domain.earlier_answers import Place as AnsweredPlace
from gungye_wiki.domain.earlier_answers import still_answered
from gungye_wiki.domain.grouping import holds_nothing
from gungye_wiki.domain.model import TOOL_CHECKED, Anchor, Change, DriftStatus, DumpState, Locator, Rows, Source, canonical_json
from gungye_wiki.domain.node_id import NODE_REFERENCES, evidence_by_key, gap_id, new_id, place_of
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.qualified_name import types_of
from gungye_wiki.domain.redaction import Refusal
from gungye_wiki.domain.relation_values import COLUMN as VALUES
from gungye_wiki.domain.relation_values import MOVE, VALUES_OF_RELATIONS
from gungye_wiki.domain.renamed import Renames, take_along
from gungye_wiki.domain.row_hash import compute_row_sha256, confirmed_problems, format_row_key, latest_verdicts, row_key_for_row
from gungye_wiki.domain.same_value import is_edge_of_items
from gungye_wiki.domain.signatures import one_per_name
from gungye_wiki.domain.table_access import (
    CREATE,
    DELETE,
    READ,
    UNKNOWN,
    UPDATE,
    WRITE,
    WRITES,
    AccessGap,
    CodeTable,
    Spot,
    TableLink,
    apart,
    asks_for,
    is_code_row,
    says_the_same,
)
from gungye_wiki.domain.value_use import NOT_NAMED_AT, VALUE_RELS, NotNamed, ValueLink, together
from gungye_wiki.domain.writer_rules import CALLER_UNKNOWN, CONTRADICTED, FILLED, GAP, OPEN, VOID, attrs_of
from gungye_wiki.ports.protocols import DumpCodec, EvidenceAdapter, RowChecker, VersionControl, WorkspaceFS

DB_TYPES = frozenset({"database", "schema", "table", "column"})
ROUTINE_TYPES = frozenset({"procedure", "trigger"})
_ROUTINE_RELS = frozenset({"reads", "writes", "calls", "references"})
USE_RELS = frozenset({READ, *WRITES})
SETTING = WRITES - {DELETE}  # a deleted row holds no value
WHICH_CHANGE = (CREATE, UPDATE, DELETE)
DB_RELS = frozenset({"has", "references", *USE_RELS, *VALUE_RELS})
DDL, TABLE, DB = "ddl", "table", "db"
GAP_KINDS = frozenset({DDL, TABLE, DB})
_NOT_CURRENT = (DriftStatus.CHANGED, DriftStatus.GONE, DriftStatus.UNCHECKED)
_KEY_ORDER = ("primary", "unique", "index", "fulltext", "spatial")
# What the reader of TypeScript says of a client it could not follow to its making, with the place.
_NOT_FOLLOWED = re.compile(r" on a client whose making was not followed: .*$")


@dataclass(frozen=True)
class DdlGap:
    source: str
    path: str
    line: int
    line_end: int
    reason: str
    raw: str  # names only


@dataclass(frozen=True)
class ReadSource:
    """One source at one commit, and which of its files keep their rows because they were not read."""

    commit: str
    analyzers: Mapping[str, str]
    coverage: Mapping[str, str]
    inputs: Mapping[str, str]
    ddl: bool = False  # its rows about tables may be deleted
    uses: bool = False  # its rows about the use of tables may be deleted
    unread: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Routine:
    statement: Statement
    database: str
    schema: str
    name: str

    @property
    def kind(self) -> str:
        return "trigger" if self.statement.kind == "TRIGGER" else "procedure"

    @property
    def id(self) -> str:
        at = self.statement.place
        return new_id(self.kind, at.source, at.file, self.statement.name)

    @property
    def key(self) -> tuple[str, str, str]:
        return self.database, self.schema, self.name


@dataclass
class DbFacts:
    tables: Sequence[Table] = ()
    schemas: Mapping[tuple[str, str], Place] = field(default_factory=dict)
    references: Sequence[Reference] = ()
    ddl_gaps: Sequence[DdlGap] = ()
    links: Mapping[str, Sequence[TableLink]] = field(default_factory=dict)  # source -> links
    gaps: Mapping[str, Sequence[AccessGap]] = field(default_factory=dict)
    sources: Mapping[str, ReadSource] = field(default_factory=dict)
    code_tables: Sequence[CodeTable] = ()
    values: Mapping[str, Sequence[ValueLink]] = field(default_factory=dict)  # source -> what its statements do with followed columns
    routines: Sequence[Routine] = ()
    not_named: dict[str, NotNamed] = field(default_factory=dict)  # source -> its statements on the tables of followed columns


@dataclass(frozen=True)
class DbOutcome:
    ok: bool
    errors: tuple[str, ...] = ()
    counts: Mapping[str, int] = field(default_factory=dict)  # type, relation or `open gaps` -> rows
    deleted: tuple[str, ...] = ()
    lowered: tuple[str, ...] = ()
    contradicted: tuple[str, ...] = ()
    refuted: tuple[str, ...] = ()  # read from the code, but refuted as `writes` before: not stored
    refused: tuple[Refusal, ...] = ()
    renamed: Mapping[str, str] = field(default_factory=dict)  # id of a function -> the one it has now
    again: Mapping[str, str] = field(default_factory=dict)  # those of them whose review no longer holds
    unclear: tuple[str, ...] = ()  # rows that no one can link to a function of today
    reassigned: Mapping[str, int] = field(default_factory=dict)


Definitions = Callable[[Source, str, str], Sequence[SymbolFact]]  # (source, commit, path) -> what the map finds defined there
Drawn = tuple[str, dict[str, Any], list[dict[str, Any]]]


def stored_counts(rows: Rows) -> dict[str, int]:
    counts = dict.fromkeys(("table", "column", "references", READ, *WHICH_CHANGE, WRITE, "open gaps"), 0)
    for node in rows.table("node"):
        if node["type"] in counts:
            counts[node["type"]] += 1
        elif node["type"] == GAP and (attrs := attrs_of(node))["kind"] in GAP_KINDS and attrs["state"] == OPEN:
            counts["open gaps"] += 1
    for edge in rows.table("edge"):
        if edge["rel"] in counts:
            counts[edge["rel"]] += 1
        elif edge["rel"] in VALUE_RELS:  # named only where somebody follows a column
            counts[edge["rel"]] = counts.get(edge["rel"], 0) + 1
    return counts


def _hash(evidence: dict[str, Any]) -> str:
    return str(json.loads(evidence["anchor_json"]).get("sha256", ""))


class _Drawer:
    def __init__(self, sources: dict[str, Source], facts: DbFacts, adapter: EvidenceAdapter, pack: Pack) -> None:
        self.sources, self.facts, self.adapter, self.pack = sources, facts, adapter, pack
        self.unnamed: set[str] = set()  # what the pack has no relation for: stored as `writes`
        self.statements: dict[str, dict[str, list[dict[str, Any]]]] = {}  # relation -> each statement that shows it
        self.cited: dict[str, dict[tuple[str, str], dict[str, Any]]] = {}  # relation -> each statement on the table of a followed column
        self.rows: dict[str, Drawn] = {}
        self.functions: dict[str, Drawn] = {}
        self.joined: dict[tuple[str, str, str], set[str]] = {}  # (function, relation, statement) -> tables

    def _evidence(self, source: str, path: str, line: int, line_end: int, symbol: str = "") -> dict[str, Any]:
        data: dict[str, Any] = {"path": path, "line": line, "line_end": line_end, **({"symbol": symbol} if symbol else {})}
        src = self.sources[source]
        anchor = self.adapter.anchor(src, Locator("code", {**data, "commit": self.facts.sources[source].commit}))
        return {"kind": src.kind, "source": source, "locator_json": canonical_json(data), "anchor_json": anchor.to_json()}

    def _put(self, table: str, row: dict[str, Any], evidence: list[dict[str, Any]], exact: bool = True) -> str:
        row = {**row, "origin": "extract", "confidence": TOOL_CHECKED if exact else "heuristic"}
        key = row_key_for_row(table, row)
        if key not in self.rows or (exact and self.rows[key][1]["confidence"] != TOOL_CHECKED):
            self.rows[key] = (table, row, evidence)
        return key

    def _node(self, node_id: str, kind: str, label: str, summary: str, attrs: dict[str, Any], evidence: list[dict[str, Any]]) -> None:
        self._put("node", {
            "id": node_id, "type": kind, "label": label, "summary": summary, "attrs_json": canonical_json(attrs)}, evidence)

    def _add_proof(self, key: str, evidence: list[dict[str, Any]]) -> None:
        stored = self.rows[key][2]
        stored.extend(e for e in evidence if e not in stored)

    def _has(self, src: str, dst: str, evidence: list[dict[str, Any]]) -> None:
        self._put("edge", {"src": src, "rel": "has", "dst": dst}, evidence)

    def _at(self, place: Place) -> dict[str, Any]:
        return self._evidence(place.source, place.file, place.line, place.line_end)

    def database(self) -> None:
        for (group, schema), place in sorted(self.facts.schemas.items()):
            proof = [self._at(place)]
            self._node(database_id(group), "database", group, f"Database server {group}", {}, proof)
            self._node(schema_id(group, schema), "schema", schema, f"Schema {schema} of {group}", {"database": group}, proof)
            self._has(database_id(group), schema_id(group, schema), proof)
        for table in self.facts.tables:
            self._table(table)
        defined = {t.key: t for t in self.facts.tables}
        for shown in self.facts.code_tables:
            if shown.ref in defined:
                self._extra_columns(defined[shown.ref], shown)
            else:
                self._code_table(shown)
        for ref in self.facts.references:
            self._put("edge", {"src": ref.src, "rel": "references", "dst": ref.dst}, [self._at(ref.place)])

    def routines(self) -> None:
        routines = [r for r in self.facts.routines if r.kind in self.pack.node_types]
        procedures: dict[tuple[str, str, str], set[str]] = {}
        for routine in routines:
            if routine.kind == "procedure":
                procedures.setdefault(routine.key, set()).add(routine.id)
        tables = {t.key: t.id for t in self.facts.tables}
        for routine in routines:
            statement = routine.statement
            attrs = {"database": routine.database, "schema": routine.schema}
            if routine.kind == "trigger":
                if statement.table is None:
                    continue
                attrs["table"] = statement.table.name
                if statement.timing:
                    attrs["timing"] = statement.timing
            proof = [self._at(statement.place)]
            self._node(routine.id, routine.kind, routine.name, f"{statement.kind} {statement.name}", attrs, proof)
            for rel, names, target_type in (("reads", statement.reads, "table"),
                                            ("writes", statement.writes, "table"),
                                            ("calls", statement.calls, "procedure")):
                spec = self.pack.rels.get(rel)
                if spec is None or not spec.allows(routine.kind, target_type):
                    continue
                for name in sorted(names):
                    schema, _, label = name.rpartition(".")
                    key = routine.database, schema or routine.schema, label
                    matches = procedures.get(key, set()) if rel == "calls" else {tables[key]} if key in tables else set()
                    if len(matches) == 1:
                        self._put("edge", {"src": routine.id, "rel": rel, "dst": next(iter(matches))}, proof)

    def _table(self, table: Table) -> None:
        proof = [self._at(p) for p in dict.fromkeys([table.place, *table.changed_at])]
        keys = "; ".join(
            f"{k.kind}{f' {k.name}' if k.name and k.kind != 'primary' else ''}({','.join(k.columns)}{',<expression>' if k.has_expression else ''})"
            for k in table.keys
        )
        attrs = {
            "database": table.group, "schema": table.schema,
            **{k: v for k, v in table.options.items() if v}, **({"indexes": keys} if keys else {}),
            **({"incomplete": True} if table.incomplete else {}),
        }
        comment = table.options.get("comment", "")
        summary = f"Table {table.schema}.{table.name}" + (f": {comment}" if comment else "")
        self._node(table.id, "table", table.name, summary, attrs, proof)
        self._has(schema_id(table.group, table.schema), table.id, proof[:1])
        for column in table.columns:
            self._column(table, column)

    def _code_table(self, table: CodeTable) -> None:
        """The name stays bare, so that a search for it finds the table; the description says what was not seen."""
        group, schema, name = table.ref
        node_id = table_id(table.ref)
        said = "코드에 이름이 있고, 정의는 보지 못함"
        if table.among:
            said += f"; {', '.join('/'.join(k[:2]) for k in table.among)} 중 어느 쪽인지 모름"
        proof = [self._evidence(table.source, p.file, p.line, p.line_end) for p in dict.fromkeys(table.places)]
        summary, attrs = f"Table {name}: {said}", {"database": UNKNOWN, "schema": schema}
        if table.engine:
            summary = f"Collection {name}: {table.engine} 컬렉션, 이름은 코드에 적힌 것"
            attrs = {"database": UNKNOWN, "schema": UNKNOWN, "engine": table.engine}
        self._node(node_id, "table", name, summary, attrs, proof)
        self._add_proof(f"node:{node_id}", proof)
        for column, at in table.columns.items():
            proof = [self._evidence(table.source, at.file, at.line, at.line_end)]
            column_id = new_id("column", group, f"{schema}/{name}", column)
            self._node(column_id, "column", f"{name}.{column}", f"Column {name}.{column}: {said}", {"type": UNKNOWN}, proof)
            self._add_proof(f"node:{column_id}", proof)
            self._has(node_id, column_id, proof)

    def _extra_columns(self, table: Table, shown: CodeTable) -> None:
        for column, at in shown.columns.items():
            proof = [self._evidence(shown.source, at.file, at.line, at.line_end)]
            node_id = table.column_id(column)
            summary = f"Column {table.schema}.{table.name}.{column}: 코드에 이름이 있고, 정의에는 없음"
            self._node(node_id, "column", f"{table.name}.{column}", summary, {"type": UNKNOWN}, proof)
            self._has(table.id, node_id, proof)

    def _column(self, table: Table, column: Column) -> None:
        kinds = {k.kind for k in table.keys for c in k.columns if c.casefold() == column.name.casefold()}
        flags = {k: True for k in ("has_default", "auto_increment", "generated") if getattr(column, k)}
        texts = {k: v for k in ("charset", "collation", "comment") if (v := getattr(column, k))}
        attrs = {
            "type": column.type, **({} if column.nullable is None else {"nullable": column.nullable}), **flags, **texts,
            **({"key": next(k for k in _KEY_ORDER if k in kinds)} if kinds & set(_KEY_ORDER) else {}),
        }
        summary = f"Column {table.schema}.{table.name}.{column.name} {column.type}" + (f": {column.comment}" if column.comment else "")
        proof, node_id = [self._at(column.place)], table.column_id(column.name)
        self._node(node_id, "column", f"{table.name}.{column.name}", summary, attrs, proof)
        self._has(table.id, node_id, proof)

    def _function(self, source: str, spot: Spot) -> str:
        kind = spot.kind if spot.qualname else "module"
        node_id = new_id(kind, source, spot.file, spot.qualname)
        if node_id not in self.functions:
            row = {
                "id": node_id, "type": kind, "label": spot.qualname or spot.file.rsplit("/", 1)[-1],
                "summary": f"{kind} {spot.qualname} in {spot.file}" if spot.qualname else f"Module {spot.file}",
                "attrs_json": canonical_json({"path": spot.file, **({"symbol": spot.qualname} if spot.qualname else {})}),
                "origin": "extract", "confidence": TOOL_CHECKED,
            }
            self.functions[node_id] = ("node", row, [self._evidence(source, spot.file, *spot.lines, spot.qualname)])
        return node_id

    def _statement(self, source: str, spot: Spot) -> dict[str, Any]:
        return self._evidence(source, spot.at_file or spot.file, spot.line, spot.line_end, "" if spot.at_file else spot.qualname)

    def uses(self) -> None:
        for source, links in self.facts.links.items():
            followed = self.facts.not_named.get(source, {})
            for link in links:
                src, dst = self._function(source, link.access.spot), table_id(link.table)
                rel, kind = link.access.rel, apart(link.access.said)
                if rel not in self.pack.rels:
                    self.unnamed.add(rel)
                    rel = WRITE
                proof = self._statement(source, link.access.spot)
                if said := {k: v for k, v in (("said", link.access.said), ("why", link.access.why)) if v}:
                    proof["locator_json"] = canonical_json({**json.loads(proof["locator_json"]), **said})
                at = link.access.named
                # Of a table with a followed column every statement that writes it is cited, with those of these columns that it does not set.
                each = rel in SETTING and at is None and (link.access.spot, link.table) in followed
                if each and (left := followed[link.access.spot, link.table]):
                    proof["locator_json"] = canonical_json({**json.loads(proof["locator_json"]), NOT_NAMED_AT: canonical_json(sorted(left))})
                # A cited class name says that the table has the framework's default name for it.
                why = [self._evidence(source, at.file, at.line, at.line_end, at.by_default)] if at else []
                key = self._put("edge", {"src": src, "rel": rel, "dst": dst}, [proof, *why], link.exact)
                if at and not at.by_default and link.access.spot.file != at.file:
                    self._add_proof(key, [proof, *why])
                # Marking a row as deleted and restoring it are told apart from other changes: each has its line.
                seen = self.statements.setdefault(key, {})
                if seen and not any(apart(json.loads(p[0]["locator_json"]).get("said", "")) == kind for p in seen.values()):
                    self._add_proof(key, [proof])
                seen.setdefault(_hash(proof), [proof, *why])
                if each:
                    cited = self.cited.setdefault(key, {})
                    cited.setdefault((_hash(proof), json.loads(proof["locator_json"]).get(NOT_NAMED_AT, "")), proof)
                    self.rows[key][2].extend(p for p in cited.values() if p not in self.rows[key][2])
                self.joined.setdefault((src, rel, _hash(proof)), set()).add(dst)

    def values(self) -> None:
        """One row for a function and a column, whatever number of statements: each of them is cited with its own word."""
        for source, links in self.facts.values.items():
            rows: dict[tuple[str, str, str], list[ValueLink]] = {}
            for link in links:
                rows.setdefault((self._function(source, link.spot), link.rel, link.column), []).append(link)
            for (src, rel, dst), places in rows.items():
                proofs: dict[tuple[str, str], dict[str, Any]] = {}
                made_from = sorted({i for one in places for i in one.sources})
                alike = len({one.sources for one in places}) == 1  # then the relation says it for all of them
                for one in places:
                    proof = self._statement(source, one.spot)
                    apart_said = {} if alike else {"from": canonical_json(list(one.sources))}
                    proof["locator_json"] = canonical_json({**json.loads(proof["locator_json"]), "said": one.if_empty, **apart_said})
                    proofs.setdefault((_hash(proof), one.if_empty), proof)
                says = {"if_empty": together(one.if_empty for one in places), **({"from": canonical_json(made_from)} if made_from else {})}
                self._put("edge", {"src": src, "rel": rel, "dst": dst, VALUES: canonical_json(says)}, list(proofs.values()), all(p.exact for p in places))

    def gaps(self) -> None:
        found: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
        for item in self.facts.ddl_gaps:
            attrs = {"kind": DDL, "reason": item.reason, "rel": "table", "waits": 1, "raw": item.raw}
            node_id = gap_id(item.source, item.path, "", DDL, {"raw": item.raw})
            found.append((node_id, attrs, self._evidence(item.source, item.path, item.line, item.line_end)))
        for source, gaps in self.facts.gaps.items():
            for gap in gaps:
                proof = self._statement(source, gap.spot)
                attrs = {"kind": DB if gap.base else TABLE, "reason": gap.reason, "rel": gap.rel, "waits": gap.waits}
                if gap.base:
                    attrs["base"] = gap.base
                    node_id = gap_id(source, "", "", DB, {"base": gap.base})
                else:
                    attrs |= {"raw": gap.raw, "from": self._function(source, gap.spot)}
                    # The place in such a reason moves with the lines and must not change the id.
                    known = _NOT_FOLLOWED.sub(" on an object of unknown type", gap.raw)
                    node_id = gap_id(source, gap.spot.file, gap.spot.qualname, TABLE, {"rel": gap.rel, "raw": known})
                if gap.candidates:
                    ids = [schema_id(*c) if len(c) == 2 else table_id((c[0], c[1], c[2])) if len(c) == 3 else new_id("column", c[0], f"{c[1]}/{c[2]}", c[3])
                           for c in gap.candidates]
                    attrs["candidates"] = canonical_json(sorted(ids))
                found.append((node_id, attrs, proof))
        statements: dict[str, set[str]] = {}
        for node_id, _, proof in found:
            statements.setdefault(node_id, set()).add(_hash(proof))
        for node_id, attrs, proof in found:
            if len(statements[node_id]) > 1:  # other statements that miss the same thing
                node_id = f"{node_id}~{_hash(proof)[:8]}"
            label = f"{attrs['reason']} {attrs.get('raw') or attrs.get('base', '')}".strip()
            tool = self.facts.sources[proof["source"]].analyzers
            attrs = {**attrs, "tool": " ".join(f"{k}@{v}" for k, v in sorted(tool.items()) if v), "state": OPEN}
            if (earlier := self.rows.get(f"node:{node_id}")) is not None:  # the same statement again
                attrs = {**attrs_of(earlier[1]), "waits": attrs_of(earlier[1])["waits"] + attrs["waits"]}
                proof = earlier[2][0]
                del self.rows[f"node:{node_id}"]
            self._node(node_id, GAP, label, "", attrs, [proof])


class _Merge:
    def __init__(self, rows: Rows, drawer: _Drawer, sources: dict[str, Source], adapter: EvidenceAdapter, pack: Pack) -> None:
        self.pack = pack
        self.rows, self.drawer, self.drawn = rows, drawer, drawer.rows
        self.read, self.sources, self.adapter = drawer.facts.sources, sources, adapter
        self.evidence = evidence_by_key(rows)
        self.stored = {row_key_for_row(t, r): (t, r) for t in ("node", "edge") for r in rows.table(t)}
        self.reviewed = {str(r["row_key"]) for r in rows.table("review")}
        self.unbacked = confirmed_problems(rows)
        self.changes: list[Change] = []
        self.deleted: list[str] = []
        self.lowered: list[str] = []
        self.contradicted: list[str] = []
        self.taken: set[str] = set()
        self.kept: set[str] = set()  # not read again, but what a person said of them still holds
        self.refuted: list[str] = []

    def _current(self, key: str) -> bool:
        items = self.evidence.get(key, [])
        return bool(items) and all(
            (src := self.sources.get(str(e["source"]))) is not None
            and self.adapter.is_current(
                src, Locator("code", json.loads(e["locator_json"])), Anchor("code", json.loads(e["anchor_json"]))
            ).status not in _NOT_CURRENT
            for e in items if e["source"] in self.read
        )

    def _write(self, key: str, table: str, row: dict[str, Any], evidence: list[dict[str, Any]]) -> None:
        for old in self.evidence.get(key, [])[len(evidence):]:
            self.changes.append(Change("delete", "evidence", old))
        self.changes.append(Change("upsert", table, row))
        self.changes += [Change("upsert", "evidence", {"row_key": key, "seq": n, **e}) for n, e in enumerate(evidence, 1)]

    def _lower(self, key: str) -> None:
        table, row = self.stored[key]
        if row["confidence"] != "heuristic":
            self.changes.append(Change("upsert", table, {**row, "confidence": "heuristic"}))
            self.lowered.append(key)

    def keep_answers(self) -> None:
        """A statement that was answered keeps its open place, also when the reader now describes it in other words."""
        def place(key: str, row: dict[str, Any], proof: dict[str, Any]) -> AnsweredPlace:
            attrs = attrs_of(row)
            table, filler = self.stored.get(str(attrs.get("filled_by", "")), ("", {}))
            return AnsweredPlace(key, (str(attrs.get("from")), _hash(proof)), str(attrs["rel"]), str(filler["rel"]) if table == "edge" else "")

        def is_table(row: dict[str, Any]) -> bool:
            return row.get("type") == GAP and attrs_of(row)["kind"] == TABLE

        before = [
            place(key, row, self.evidence[key][0]) for key, (_, row) in self.stored.items()
            if key not in self.drawn and is_table(row) and attrs_of(row)["state"] in (OPEN, FILLED) and self.evidence.get(key)
        ]
        now = [place(key, row, proof[0]) for key, (_, row, proof) in self.drawn.items() if key not in self.stored and is_table(row)]
        for new, old in still_answered(before, now).items():
            table, row, evidence = self.drawn.pop(new)
            self.drawn[old] = (table, {**row, "id": self.stored[old][1]["id"]}, evidence)

    def keep_verdicts(self) -> None:
        """What was said of a `writes` also holds for the relation that now tells which change the same statement makes."""
        verdicts = latest_verdicts(self.rows)
        drawn: dict[tuple[str, str], list[str]] = {}
        for key, (table, row, _) in self.drawn.items():
            if table == "edge" and row["rel"] in WRITES:
                drawn.setdefault((row["src"], row["dst"]), []).append(key)
        for key, (table, row) in self.stored.items():
            if table != "edge" or row["rel"] not in WRITES or not self.evidence.get(key):
                continue
            near = [k for k in drawn.get((row["src"], row["dst"]), ())
                    if k != key and k in self.drawn and says_the_same(self.drawn[k][1]["rel"], row["rel"])]
            if key in verdicts and verdicts[key]["verdict"] == "refuted":
                if row["rel"] == WRITE and self._refute(near, _hash(self.evidence[key][0]), verdicts):
                    self.kept.add(key)
            elif near and row["confidence"] == "confirmed" and key not in self.unbacked and self._current(key):
                self.kept.add(key)

    def _refute(self, near: list[str], statement: str, verdicts: Mapping[str, Any]) -> bool:
        """Take out what only this statement shows; another statement of the function that shows it too stays its proof."""
        found = [k for k in near if statement in self.drawer.statements[k] and k not in verdicts]
        for key in found:
            others = [proofs for sha, proofs in self.drawer.statements[key].items() if sha != statement]
            table, row, _ = self.drawn.pop(key)
            if others:
                self.drawn[key] = (table, row, others[0])
            else:
                self.refuted.append(key)
        return bool(found)

    def draw(self) -> None:
        self.keep_answers()
        self.keep_verdicts()
        for key, (table, row, evidence) in self.drawn.items():
            old = self.stored.get(key)
            if row.get("type") == GAP:
                by = attrs_of(old[1]).get("filled_by", "") if old else ""
                if by and by in self.stored and by not in self.drawn:
                    row = {**row, "attrs_json": canonical_json({**attrs_of(row), "state": FILLED, "filled_by": by})}
            elif old is not None:
                if (old[1]["confidence"] == "confirmed" and key not in self.unbacked
                        and compute_row_sha256(table, old[1], []) == compute_row_sha256(table, row, []) and self._current(key)):
                    continue
                if old[1]["origin"] != "extract":
                    self.taken.add(key)
            self._write(key, table, row, evidence)
        for node_id, (table, row, evidence) in self.drawer.functions.items():
            key = f"node:{node_id}"
            old = self.stored.get(key)
            tool_row = old is not None and old[1]["origin"] == "extract" and old[1]["confidence"] == TOOL_CHECKED
            if old is None:
                self._write(key, table, row, evidence)
            elif tool_row and not self._current(key):  # only the map reads the comment above a function
                self._write(key, table, {**row, "summary": old[1]["summary"]}, evidence)

    def _in_scope(self, key: str, uses: bool) -> bool:
        """All of its files were read this time; for the use of a table, also the file of the function
        when the statement is in another one."""
        items, row = self.evidence.get(key, []), self.stored[key][1]
        # A field attached to a DDL table shares its id prefix, but only rereading code can retire it.
        if not uses and (row.get("type") == "column" or row.get("rel") == "has"):
            column = self.stored.get(f"node:{row.get('dst')}") if row.get("rel") == "has" else self.stored[key]
            uses = bool(column and column[1].get("type") == "column" and attrs_of(column[1]).get("type") == UNKNOWN)
        function = self.stored.get(f"node:{row.get('src') or attrs_of(row).get('from')}") if uses else None
        if function and items and (read := self.read.get(items[0]["source"])) and attrs_of(function[1]).get("path") in read.unread:
            return False
        return bool(items) and all(
            (read := self.read.get(e["source"])) is not None
            and (read.uses if uses else read.ddl)
            and json.loads(e["locator_json"]).get("path") not in read.unread
            for e in items
        )

    def _old_gaps(self) -> set[str]:
        """Decide about the gaps that were not found again; return the ones to delete."""
        gone: set[str] = set()
        for key, (_, row) in self.stored.items():
            if row.get("type") != GAP or key in self.drawn:
                continue
            attrs = attrs_of(row)
            if attrs["kind"] not in GAP_KINDS or not self._in_scope(key, attrs["kind"] != DDL):
                continue
            by = attrs.get("filled_by", "")
            if by not in self.stored or by in self.taken:
                gone.add(key)
                continue
            table, filler = self.stored[by]
            if table != "edge":
                continue  # a binding stays in force; its gap is the proof of why it was written
            place, sha = str(attrs.get("from")), _hash(self.evidence[key][0])
            joined = {(rel, dst) for rel in sorted(USE_RELS) if asks_for(attrs["rel"], rel) for dst in self.drawer.joined.get((place, rel, sha), ())}
            fits = any(dst == filler["dst"] and says_the_same(rel, filler["rel"]) for rel, dst in joined)
            state = FILLED if fits else CONTRADICTED if joined or attrs["state"] == CONTRADICTED else VOID
            if joined and state == CONTRADICTED:
                self._lower(by)
                self.contradicted.append(by)
            if state != attrs["state"]:
                self.changes.append(Change("upsert", "node", {**row, "attrs_json": canonical_json({**attrs, "state": state})}))
        return gone

    def _definition_scope(self, key: str, table: str, row: dict[str, Any]) -> bool:
        if table == "node":
            return row["type"] in DB_TYPES | ROUTINE_TYPES and self._in_scope(
                key, is_code_row(row) or attrs_of(row).get("database") == UNKNOWN)
        start = self.stored.get(f"node:{row['src']}")
        if start and start[1]["type"] in ROUTINE_TYPES:
            return row["rel"] in _ROUTINE_RELS and self._in_scope(key, False)
        return row["rel"] in DB_RELS and self._in_scope(key, row["rel"] in USE_RELS | VALUE_RELS)

    def clear(self) -> None:
        """Delete rows that were not found again, unless a review or another row needs them."""
        gone = self._old_gaps()
        old = {
            key for key, (table, row) in self.stored.items()
            if key not in self.drawn and key not in self.kept and row["origin"] == "extract" and not (table == "edge" and is_edge_of_items(row))
            and self._definition_scope(key, table, row)
        }
        kept = old & self.reviewed
        used = {
            str(row[c]) for table, columns in NODE_REFERENCES.items() for row in self.rows.table(table)
            if (key := row_key_for_row(table, row)) not in old - kept and (key in self.reviewed or not holds_nothing(self.pack, table, row)) for c in columns
        }
        kept |= {k for k in old if self.stored[k][0] == "node" and self.stored[k][1]["id"] in used}
        for key in sorted(kept):
            self._lower(key)
        for key in sorted((old - kept) | gone):
            table, row = self.stored[key]
            self.changes.append(Change("delete", table, row))
            self.changes += [Change("delete", "evidence", e) for e in self.evidence.get(key, [])]
            self.deleted.append(key)


def _group_moves(rows: Rows, drawn: Mapping[str, Drawn]) -> Renames:
    """Match table and column identities by their name and original source file."""
    by_file: dict[tuple[str, str, str, str], list[tuple[str, str]]] = {}
    for _, row, proof in drawn.values():
        if row.get("type") not in ("table", "column") or not (place := place_of(row["id"])):
            continue
        schema = place[2].partition("/")[0]
        for item in proof:
            if path := json.loads(item["locator_json"]).get("path"):
                key = row["type"], row["label"], item["source"], path
                by_file.setdefault(key, []).append((schema, row["id"]))
    evidence = evidence_by_key(rows)
    nodes: dict[str, str] = {}
    by_source: dict[tuple[str, str], str] = {}
    for row in rows.table("node"):
        if row["type"] not in ("table", "column") or not (place := place_of(row["id"])):
            continue
        old, schema = str(row["id"]), place[2].partition("/")[0]
        choices: dict[str, set[str]] = {}
        for item in evidence.get(f"node:{old}", []):
            if not (path := json.loads(item["locator_json"]).get("path")):
                continue
            key = row["type"], row["label"], item["source"], path
            choices.setdefault(item["source"], set()).update(
                new for actual, new in by_file.get(key, ()) if schema == actual or UNKNOWN in (schema, actual)
            )
        matches = set().union(*choices.values())
        if f"node:{old}" not in drawn and len(matches) == 1 and all(choices.values()):
            new = next(iter(matches))
            if (destination := place_of(new)) and destination[1] != place[1]:
                nodes[old] = new
        for source, candidates in choices.items():
            if len(candidates) == 1:
                by_source[old, source] = next(iter(candidates))
    edges: dict[str, str] = {}
    for row in rows.table("edge"):
        edge_key = row_key_for_row("edge", row)
        src, rel, dst = str(row["src"]), str(row["rel"]), str(row["dst"])
        if rel == "has" or edge_key in drawn:
            continue
        sources = {str(e["source"]) for e in evidence.get(edge_key, ())}
        endpoints = tuple({nodes.get(end) or by_source.get((end, source), end) for source in sources} for end in (src, dst))
        if all(len(one) == 1 for one in endpoints):
            a, b = (one.pop() for one in endpoints)
            if (a, b) != (nodes.get(src, src), nodes.get(dst, dst)):
                edges[edge_key] = format_row_key("edge", (a, rel, b))
    return Renames(nodes=nodes, edges=edges)


def _reassign(rows: Rows, drawn: Mapping[str, Drawn]) -> tuple[Rows, dict[str, list[str]], dict[str, str], dict[str, int]]:
    changes = _group_moves(rows, drawn)
    if not changes.nodes and not changes.edges:
        return rows, {}, {}, {}
    updated, moved = take_along(rows, changes)
    keys = {old for olds in moved.values() for old in olds}
    existing = {n["id"] for n in rows.table("node") if n["type"] == "table"}
    tables = {old: new for old, new in changes.nodes.items() if old in existing}
    counts = {
        "reassigned_tables": len(tables),
        "merged_tables": len(tables) - len(set(tables.values()) - existing),
        "moved_relations": sum(key.startswith("edge:") for key in keys),
        "moved_reviews": sum(r["row_key"] in keys for r in rows.table("review")),
    }
    return updated, moved, changes.nodes, counts


def _to_tell(before: Rows, after: Rows, pack: Pack, unnamed: set[str]) -> list[str]:
    old, new = ({str(e["rel"]) for e in rows.table("edge") if e["origin"] == "extract"} for rows in (before, after))
    out = []
    if old & {READ, WRITE} and not old & set(WHICH_CHANGE) and new & set(WHICH_CHANGE):
        out.append(f"this knowledge base now tells {', '.join(WHICH_CHANGE)} apart: a program before Gungye Wiki 0.8.0 can no longer check it, "
                   "build it or answer from it, so update every place that uses it")
    if unnamed:
        names = ", ".join(sorted(unnamed))
        out.append(f"pack {pack.name!r} has no relation {names}: stored as {WRITE!r}. To tell them apart, copy [rels.{WRITE}] in its "
                   f"types.toml once for each, with that name and a label of its own")
    return out


def _defined(
    rows: Rows, drawer: _Drawer, sources: Mapping[str, Source], definitions: Definitions
) -> dict[tuple[str, str], tuple[CodePlace, ...]]:
    """The definitions of the Java files where a function is new, or is stored without the types of its parameters."""
    stored = {str(n["id"]) for n in rows.table("node") if n["type"] == "function"}
    places = [(place_of(i), i in stored) for i in stored | {i for i, (_, row, _) in drawer.functions.items() if row["type"] == "function"}]
    asked = {(p[1], p[2]) for p, known in places if p and p[2].endswith(".java") and (not known or types_of(p[3]) is None)}
    found = {}
    for source, path in sorted(asked):
        read = drawer.facts.sources.get(source)
        if read is None or not read.uses or path in read.unread:
            continue
        try:
            symbols = one_per_name(definitions(sources[source], read.commit, path))
        except FileNotFoundError:
            continue
        if symbols:
            found[source, path] = tuple(CodePlace(source, path, s.qualname, s.line, s.line_end, s.kind) for s in symbols)
    return found


def misnamed(functions: Iterable[str], defined: Mapping[tuple[str, str], Sequence[CodePlace]]) -> list[str]:
    """Ids of functions that the map would not give: nothing in their file has this name. A file that is not in `defined` tells nothing."""
    names = {file: {p.node_id for p in places} for file, places in defined.items()}
    return sorted(i for i in functions if (p := place_of(i)) and p[3] and i not in names.get((p[1], p[2]), {i}))


@locks_dumps
def write_db(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack, check_rows: RowChecker,
    vcs: VersionControl,
    adapter: EvidenceAdapter,
    facts: DbFacts,
    definitions: Definitions,
    *,
    kb_dir: str,
    dump_dir: str,
    dry_run: bool = False,
    tell: Callable[[str], None] = lambda line: None,
) -> DbOutcome:
    """Store `facts` in one write; an error writes nothing. Rows of files that were not read stay.
    `tell` gets what the user must know before anything is written."""
    with codec.look(dump_dir) as look:
        state = DumpState(look.everything(), look.mark(), [], deletions=look.deletions())
    rows = state.rows
    if CALLER_UNKNOWN not in pack.gap_reasons:  # as in the map: such a place is counted among the calls that are not known
        facts = replace(facts, gaps={
            source: [replace(g, reason="call-unresolved") if g.reason == CALLER_UNKNOWN else g for g in gaps] for source, gaps in facts.gaps.items()})
    reasons = {g.reason for g in facts.ddl_gaps} | {g.reason for gaps in facts.gaps.values() for g in gaps}
    missing = [
        *sorted({*DB_TYPES, GAP, INDEX} - set(pack.node_types)), *sorted(DB_RELS - set(WHICH_CHANGE) - set(pack.rels) - (frozenset() if any(facts.values.values()) else VALUE_RELS)),
        *sorted(reasons - set(pack.gap_reasons)),
    ]
    if missing:
        return DbOutcome(False, (f"pack {pack.name!r} cannot hold tables; types.toml lacks {missing}",))
    if any(facts.values.values()) and codec.dump_format not in VALUES_OF_RELATIONS:
        return DbOutcome(False, (MOVE,))
    sources = {str(raw["name"]): resolve_source(raw, kb_dir, fs) for raw in own_sources(rows.table("source"))}
    cited: dict[str, set[str]] = {}
    for place in [*facts.schemas.values(), *(r.statement.place for r in facts.routines), *(p for t in facts.tables for p in (t.place, *t.changed_at, *(c.place for c in t.columns)))]:
        cited.setdefault(place.source, set()).add(place.file)
    for source in facts.sources:
        spots = [x.access.spot for x in facts.links.get(source, ())] + [g.spot for g in facts.gaps.get(source, ())]
        paths = {f for s in spots for f in (s.file, s.at_file) if f} | cited.get(source, set())
        paths |= {p.file for t in facts.code_tables if t.source == source for p in (*t.places, *t.columns.values())}
        paths |= {x.access.named.file for x in facts.links.get(source, ()) if x.access.named}
        vcs.prefetch(sources[source], facts.sources[source].commit, sorted(paths))
    drawer = _Drawer(sources, facts, adapter, pack)
    try:
        drawer.database()
        drawer.routines()
        drawer.uses()
        drawer.values()
        drawer.gaps()
        commits = {n: r.commit for n, r in facts.sources.items()}
        functions = {f"node:{i}": row for i, row in drawer.functions.items()}
        defined = _defined(rows, drawer, sources, definitions)
        if wrong := misnamed(drawer.functions, defined):
            return DbOutcome(False, (f"nothing was written, the map has no function of these names: {', '.join(wrong[:5])}",))
        rows, moved, renames = follow_renames(
            state, defined, {**functions, **drawer.rows}, {}, adapter, sources, commits)
        indexes = [index_row(rows, vcs, sources[n], r.commit, r.analyzers, r.coverage, None, r.inputs) for n, r in facts.sources.items()]
    except (RuntimeError, OSError, ValueError) as exc:
        return DbOutcome(False, (str(exc),))
    rows, group_moved, table_renames, reassigned = _reassign(rows, drawer.rows)
    moved = {**moved, **{new: [*moved.get(new, []), *old] for new, old in group_moved.items()}}
    merge = _Merge(rows, drawer, sources, adapter, pack)
    merge.draw()
    merge.clear()
    merge.changes += [Change("upsert", "node", row) for row in indexes]
    updated, result = apply_gateway_changes(rows, merge.changes, pack, check_rows, by_tool=True)
    if not result.ok:
        return DbOutcome(False, (result.error,))
    updated = keep_stored_anchors(rows, updated, sources, vcs)
    for line in _to_tell(rows, updated, pack, drawer.unnamed):
        tell(line)
    refused = () if dry_run else write_renamed(
        fs, codec, kb_dir, dump_dir, updated, {**renames.nodes, **table_renames}, moved, state.fingerprint)
    return DbOutcome(
        True, (), stored_counts(updated), tuple(merge.deleted), tuple(merge.lowered), tuple(merge.contradicted),
        tuple(merge.refuted), refused,
        {old: new for old, new in renames.nodes.items() if not old.startswith(f"{GAP}.")}, renames.again, tuple(renames.unclear),
        reassigned)

"""The facts for "can this column be empty?" out of the rows of a wiki: what is not stored or not decided never reads as "cannot"."""

from __future__ import annotations

import json
import unittest
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.application.can_it_be_uc import SqlReading, can_column_be, facts_of
from gungye_wiki.domain.can_it_be import NO_WAY_FOUND, DEFINITION_READ, NO_OPEN_PLACE, NOT_NAMED, SOURCES_READ, UNKNOWN, WRITERS_KNOWN, Facts, Verdict, Writer
from gungye_wiki.domain.value_use import ROW_LEFT_OUT
from gungye_wiki.domain.db_schema import Inherit, Place, Statement, TableName
from gungye_wiki.domain.model import SourceUnreachableError
from gungye_wiki.domain.reach import BEHIND, NEVER_READ, NO_READER, NOT_ASKED, READ_FAILED
from gungye_wiki.ports.ddl import FileDdl
from gungye_wiki.ports.route_map import SourceFiles
from tests.test_how_far_it_looked import Git, Wiki
from tests.test_look_before_a_change import PACK, Known

TABLE, COLUMN, FILL, CLEAN = "table.main/app/score", "column.main/app/score.name", "function.shop/fill.py::fill", "function.shop/fill.py::clean"
TYPES = {TABLE: "table", COLUMN: "column", "column.main/app/customer.id": "column", FILL: "function", CLEAN: "function", "table.unknown/other/score": "table",
         "function.shop/x.py::other": "function"}
LINKS = [(TABLE, "has", COLUMN), (FILL, "creates", TABLE), (FILL, "reads", TABLE), (CLEAN, "deletes", TABLE)]
READ = {"coverage": "tables=full ddl=full"}
ROW = f"edge:{FILL}|creates|{TABLE}"


class Rows(Wiki):
    def __init__(self, read: dict[str, dict[str, str]], gaps: list[dict[str, Any]], links: list[tuple[str, str, str]], attrs: dict[str, dict[str, Any]],
                 grades: dict[str, dict[str, str]]) -> None:
        super().__init__(read, gaps)
        self.edges, self.grades = links, grades
        for one, kind in TYPES.items():
            has = {"database": "main", "schema": "app"} if one == TABLE else {"nullable": True, "type": "varchar(40)"} if one == COLUMN else {}
            self.nodes[one] = {"id": one, "type": kind, "label": "score" if kind == "table" else one.rpartition("/")[2], "origin": "extract",
                               "confidence": "tool-checked", "attrs_json": json.dumps(has | attrs.get(one, {}))}

    def neighbours(self, ids: Any, rel: Any = None, direction: str = "both", depth: int = 1) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        nodes, edges = super().neighbours(ids, rel, direction, depth)
        return nodes, [{**e, **self.grades.get(f"edge:{e['src']}|{e['rel']}|{e['dst']}", {})} for e in edges]

    def under_names(self, names: Any) -> list[dict[str, Any]]:
        return [node for node in self.nodes.values() if node["label"] in names]


class Tree:
    def __init__(self, statements: Sequence[Statement], text: str) -> None:
        self.statements, self.text, self.name = tuple(statements), text, "reader/1"

    def load(self, repo: str, root: str, readers: Any) -> SourceFiles:
        return SourceFiles({"schema.sql": self.text} if repo == "shop" else {})

    def naming(self, repo: str, words: Sequence[str]) -> dict[str, str]:
        return {}

    def dialects(self, file: str, text: str) -> frozenset[str]:
        return frozenset()

    def read(self, source: str, file: str, text: str, dialect: str = "") -> FileDdl:
        return FileDdl(self.statements, 1)


def fill(word: str = ROW_LEFT_OUT, **more: Any) -> Writer:
    return Writer(**{"id": FILL, "rel": "creates", "if_empty": word, "where": "shop:fill.py:12", "tool": True, **more})


def gather(*, said: Sequence[Writer] = (fill(),), read: dict[str, dict[str, str]] | None = None, gaps: list[dict[str, Any]] | None = None, git: Any = None,
           more_links: Sequence[tuple[str, str, str]] = (), attrs: dict[str, dict[str, Any]] | None = None, grades: dict[str, dict[str, str]] | None = None,
           stale: dict[str, Any] | None = None, refuted_at: dict[str, Any] | None = None, downgraded: dict[str, Any] | None = None, wikis: tuple[str, ...] = (),
           statements: Sequence[Statement] = (), text: str = "", sql: bool = True, away: bool = False, facts: bool = False, column: str = COLUMN) -> Any:
    store = Rows({"shop": READ, "web": {"coverage": "tables=none"}} if read is None else read, gaps or [], [*LINKS, *more_links], attrs or {}, grades or {})
    view = SimpleNamespace(full=store, current=store, stale=Known(stale or {}), refuted=Known({}), refuted_at=Known(refuted_at or {}),
                           downgraded=Known(downgraded or {}), links=[SimpleNamespace(kb=kb) for kb in wikis])
    sources = [{"name": name, "kind": "code", "location": name, "main_branch": "main", "settings_json": "{}"} for name in ("shop", "web")]
    fs, tree = SimpleNamespace(resolve_path=lambda base, path: f"{base}/{path}", join_path=lambda *parts: "/".join(parts), exists=lambda path: False), Tree(statements, text)
    given = (view, PACK, column, sources, None if away else git or Git(), fs, "kb")
    how: dict[str, Any] = {"sql": SqlReading(lambda pinned: tree, lambda: tree, lambda path, text: None) if sql else None, "decided": lambda view, column, functions: said}
    return facts_of(*given, **how) if facts else can_column_be(*given, **how)


class FromRowsTest(unittest.TestCase):
    def missing(self, **how: Any) -> tuple[str, tuple[str, ...]]:
        found: Verdict = gather(**how)
        self.assertEqual(found.said, UNKNOWN)
        assert found.first_missing is not None
        return found.first_missing.condition, found.first_missing.names

    def test_a_table_with_one_writer_that_leaves_the_row_out(self) -> None:
        found = gather()
        self.assertEqual((found.said, found.missing), (NO_WAY_FOUND, ()))
        self.assertEqual([line.where for line in found.lines], ["shop:fill.py:12"])
        self.assertEqual(found.commits, {"shop": "c1", "web": "c1"})

    def test_a_column_that_no_table_has(self) -> None:
        for column in ("column.main/app/customer.id", "column.main/app/score.nmae", TABLE):
            self.assertIsNone(gather(column=column))

    def test_without_what_the_writers_do_it_is_unknown(self) -> None:
        self.assertEqual(self.missing(said=()), (WRITERS_KNOWN, ("shop:a.py:3-4",)))
        self.assertEqual([w.rel for w in gather(facts=True).writers], ["creates"])  # neither who reads it nor who deletes
        self.assertEqual(self.missing(more_links=[(FILL, "updates", TABLE)])[0], WRITERS_KNOWN)  # its other statement was not decided

    def test_a_writer_holds_no_better_than_its_relation(self) -> None:
        changed = [{"status": "changed"}]
        for how in ({"stale": {ROW: changed}}, {"stale": {f"node:{FILL}": changed}}, {"stale": {f"node:{TABLE}": changed}}, {"downgraded": {ROW: True}},
                    {"grades": {ROW: {"confidence": "heuristic"}}}, {"grades": {ROW: {"origin": "agent"}}}, {"said": (fill(tool=False),)}):
            self.assertEqual(self.missing(**how), (WRITERS_KNOWN, ("shop:fill.py:12",)), how)
        refuted = {TABLE: [f"edge:{CLEAN}|updates|{TABLE}", f"edge:{CLEAN}|reads|{TABLE}"]}
        self.assertEqual(self.missing(refuted_at=refuted), (WRITERS_KNOWN, (CLEAN,)))
        self.assertEqual(self.missing(said=(fill(), fill(id="function.shop/new.py::f", where="shop:new.py:1"))), (WRITERS_KNOWN, ("shop:new.py:1",)))

    def test_a_source_that_was_not_read_whole(self) -> None:
        for how, why in (({"read": {"shop": READ}}, NEVER_READ), ({"read": {"shop": READ, "web": {"coverage": "calls=full"}}}, NEVER_READ),
                         ({"read": {"shop": READ, "web": {"coverage": "tables=partial"}}}, "read-in-part"),
                         ({"read": {"shop": READ, "web": {"coverage": "tables=stale"}}}, BEHIND), ({"git": Git(tree="t2")}, BEHIND),
                         ({"git": Git(away="web", fault=SourceUnreachableError("web"))}, READ_FAILED), ({"away": True}, READ_FAILED),
                         ({"git": Git(files=("job.rb",))}, NO_READER)):
            self.assertEqual({s.name: s.why for s in gather(facts=True, **how).sources}["web"], why, how)
            condition, names = self.missing(**how)
            self.assertEqual((condition, "web" in names), (SOURCES_READ, True))
        self.assertEqual(self.missing(wikis=("payments",)), (SOURCES_READ, ("payments",)))
        self.assertEqual(gather(facts=True, wikis=("payments",)).sources[-1].why, NOT_ASKED)

    def test_places_that_may_write_the_table(self) -> None:
        other = json.dumps(["table.main/app/orders"])
        dynamic = {"kind": "table", "rel": "writes", "reason": "table-dynamic", "from": FILL}
        for gap in (dynamic, {**dynamic, "rel": "reads or writes"}, {**dynamic, "candidates": json.dumps([TABLE])}, {**dynamic, "candidates": json.dumps(["t"] * 20)},
                    {**dynamic, "state": "none"}, {**dynamic, "state": "filled", "filled_by": f"edge:{FILL}|creates|table.main/app/orders"},
                    {"kind": "db", "rel": "binding", "reason": "base-unbound", "base": "db:main", "candidates": json.dumps(["schema.main/app"])}):
            self.assertEqual(self.missing(gaps=[dict(gap)]), (NO_OPEN_PLACE, ("shop:a.py:3-4",)), gap)
        for gap in ({**dynamic, "rel": "reads"}, {**dynamic, "candidates": other}, {**dynamic, "state": "void"}, {"rel": "calls", "reason": "call-ambiguous"},
                    {"kind": "db", "rel": "binding", "reason": "base-unbound", "base": "http://pay"}):
            self.assertEqual(gather(gaps=[dict(gap)]).said, NO_WAY_FOUND, gap)
        written = f"edge:{FILL}|updates|table.main/app/orders"
        self.assertEqual(gather(gaps=[{**dynamic, "state": "filled", "filled_by": written}], more_links=[(FILL, "updates", "table.main/app/orders")],
                                grades={written: {"confidence": "confirmed"}}).said, NO_WAY_FOUND)

    def test_code_that_names_a_table_like_it_in_no_known_database(self) -> None:
        unknown = {"table.unknown/other/score": {"database": "unknown"}}
        written = [("function.shop/x.py::other", "writes", "table.unknown/other/score")]
        self.assertEqual(self.missing(attrs=unknown, more_links=written), (NO_OPEN_PLACE, ("shop:a.py:3-4",)))
        self.assertEqual(gather(attrs={"table.unknown/other/score": {"database": "main"}}, more_links=written).said, NO_WAY_FOUND)

    def test_a_definition_that_is_not_known_whole(self) -> None:
        for how in ({"attrs": {TABLE: {"incomplete": True}}}, {"attrs": {TABLE: {"database": "unknown"}}}, {"attrs": {COLUMN: {"nullable": None}}},
                    {"attrs": {COLUMN: {"generated": True}}}, {"stale": {f"node:{COLUMN}": [{"status": "changed"}]}}):
            self.assertEqual(self.missing(**how), (DEFINITION_READ, ("shop:a.py:3-4",)), how)
        key = [(COLUMN, "references", "column.main/app/customer.id")]
        self.assertEqual(self.missing(more_links=key), (DEFINITION_READ, ("shop:a.py:3-4",)))
        self.assertEqual(gather(more_links=key, attrs={COLUMN: {"nullable": False}}).said, NO_WAY_FOUND)  # it is never set to what it refuses
        self.assertEqual(gather(more_links=[("column.main/app/customer.id", "references", COLUMN)]).said, NO_WAY_FOUND)

    def test_what_the_definition_files_run_beside_the_tables(self) -> None:
        def said(kind: str, text: str = "", action: str = "skipped", **more: Any) -> Facts:
            return gather(facts=True, statements=[Statement(action, Place("schema.sql", 2, 2, "shop"), kind, **more)], text=f"-- score\n{text}\n")
        place = ("shop:schema.sql:2",)
        for kind in ("CREATE TRIGGER", "CREATE PROCEDURE", "ALTER EVENT", "DO", "CALL"):
            self.assertEqual(said(kind).definition.others, place, kind)
        self.assertEqual(said("CREATE FUNCTION", action="defines").definition.others, place)
        for text, found in (("INSERT INTO `Score` VALUES (NULL)", place), ("INSERT INTO score_history VALUES (1)", ()), ("INSERT INTO app.score SELECT 1", place)):
            self.assertEqual(said("INSERT", text).definition.others, found, text)
        self.assertEqual(said("CREATE VIEW", "CREATE VIEW v AS SELECT * FROM score", action="view").definition.others, place)
        for kind in ("DELETE", "DROP TRIGGER", "GRANT ALL"):
            self.assertEqual(said(kind, "x score").definition.others, (), kind)
        part = said("CREATE TABLE", action="create", table=TableName("", "score_2026"), changes=(Inherit(TableName("app", "Score"), True),))
        self.assertEqual(part.definition.others, place)
        self.assertEqual(self.missing(sql=False), (DEFINITION_READ, ()))

    def test_an_insert_that_does_not_name_the_column(self) -> None:
        self.assertEqual(gather(said=(fill(NOT_NAMED),)).said, "can come to be")
        self.assertEqual(gather(said=(fill(NOT_NAMED),), attrs={COLUMN: {"has_default": True}}).said, UNKNOWN)


if __name__ == "__main__":
    unittest.main()

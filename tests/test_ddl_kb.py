"""`ddl.py --kb` on invented repositories: tables, who uses them, and one path from a screen to a table."""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from tests import sourced  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from tests.living_codec import WikiCodec, write_rows  # noqa: E402
from gungye_wiki.adapters.table_access.java import JavaTableReader  # noqa: E402
from gungye_wiki.adapters.table_access.java_types import JavaType  # noqa: E402
from gungye_wiki.application import db_write_uc  # noqa: E402
from gungye_wiki.application.group_uc import run_grouping  # noqa: E402
from gungye_wiki.domain.grouping import Group  # noqa: E402
from gungye_wiki.domain.pack_schema import FieldSpec, NodeTypeSpec, Pack  # noqa: E402
from gungye_wiki.domain.qualified_name import without_types  # noqa: E402
from gungye_wiki.domain.table_access import direction  # noqa: E402
from gungye_wiki.domain.table_paths import reach  # noqa: E402
from gungye_wiki.domain.writer_rules import attrs_of  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict, promote_row  # noqa: E402
from gungye_wiki.domain.design_unit import DesignUnitSpec, render_unit_markdown  # noqa: E402
from scripts import add_source, answer, build, check, ddl, extract, fetch, ingest, init, query, record, review, update  # noqa: E402
from scripts import pack as pack_script  # noqa: E402
from scripts import map as map_cli  # noqa: E402
from tests.test_map_kb import CLOCK, run  # noqa: E402
from tests.test_map_write import commit, git  # noqa: E402
from tests.test_table_access import needs_parsers  # noqa: E402
from tests.hashes import sha_of  # noqa: E402
from tests.test_lookups_use_an_index import Watch  # noqa: E402
from tests.test_what_breaks import Near  # noqa: E402

DDL = """CREATE TABLE orders (
  id BIGINT NOT NULL AUTO_INCREMENT,
  state VARCHAR(10) COMMENT 'progress',
  PRIMARY KEY (id)
) ENGINE=InnoDB COMMENT='what was ordered';
CREATE TABLE order_item (
  order_id BIGINT NOT NULL,
  CONSTRAINT fk_order FOREIGN KEY (order_id) REFERENCES orders (id)
);
CREATE TABLE old.orders (id INT);
"""
WEB = "export function showOrder(id: string) {\n  return fetch(`${API_URL}/orders/${id}`);\n}\n"
CONTROLLER = """package shop;
import org.springframework.web.bind.annotation.*;
@RestController
class OrderController {
  private final OrderService service;
  @GetMapping("/orders/{id}")
  Object one(Long id) { return service.load(id); }
}
"""
SERVICE = """package shop;
class OrderService {
  private final OrderMapper mapper;
  private final org.springframework.jdbc.core.JdbcTemplate jdbc;
  Object load(Long id) { return mapper.find(id); }
  void any(String table) { jdbc.update("DELETE FROM " + table); }
  void none() { jdbc.update("DELETE FROM missing_table"); }
}
"""
MAPPER = "package shop;\ninterface OrderMapper {\n  Object find(Long id);\n}\n"
XML = """<mapper namespace="shop.OrderMapper">
  <select id="find">
    SELECT * FROM orders WHERE id = #{id}
  </select>
</mapper>
"""
USES = ("creates", "reads", "updates", "deletes", "writes")
ORDERS, OLD = "table.db/shop/orders", "table.db/old/orders"
MOVE, ITEM = "fn.api/src/OrderService.java::OrderService.move(Long)", "table.db/shop/order_item"
FIND = "fn.api/src/OrderMapper.java::OrderMapper.find(Long)"
SCREEN, ROUTE = "fn.web/src/order.ts::showOrder", "route.api/GET /orders/{}"
BINDINGS = "bind.web/API_URL", "bind.api/db%3Adefault"


class TestReach(unittest.TestCase):
    def test_it_follows_the_run_of_the_program_only(self) -> None:
        edges = [
            ("screen", "requests", "route"), ("route", "routes", "handler"), ("handler", "calls", "port"),
            ("adapter", "overrides", "port"), ("adapter", "reads", "a"), ("other", "calls", "handler"), ("other", "writes", "b"),
            ("port", "calls", "handler"), ("a", "references", "c"),
        ]
        found, visited = reach(["screen"], Near(edges))
        self.assertEqual({k: [h.dst for h in v] for k, v in found.items()}, {
            ("reads", "a"): ["route", "handler", "port", "adapter", "a"]})
        self.assertNotIn("other", visited)

    def test_it_does_not_ask_who_else_uses_a_table(self) -> None:
        near = Near([("a", "calls", "b"), ("b", "reads", "t"), *((f"other_{n}", "reads", "t") for n in range(50))])
        self.assertEqual([hop.dst for hop in reach(["a"], near)[0]["reads", "t"]], ["b", "t"])
        self.assertEqual(near.asked, [["a"], ["b"]])

    def test_of_two_paths_the_shorter_one_and_then_the_surer_one(self) -> None:
        edges = [("a", "calls", "b"), ("a", "calls", "c"), ("b", "reads", "t"), ("c", "reads", "t"), ("c", "calls", "d"), ("d", "creates", "t"), ("a", "creates", "t")]
        found, _ = reach(["a"], Near(edges, {edges[0]: ("heuristic", "")}))
        self.assertEqual({use: [hop.dst for hop in way] for use, way in found.items()}, {("reads", "t"): ["c", "t"], ("creates", "t"): ["t"]})

    def test_a_circle_ends(self) -> None:
        found, visited = reach(["a"], Near([("a", "calls", "b"), ("b", "calls", "a"), ("b", "calls", "b"), ("b", "updates", "t")]))
        self.assertEqual((list(found), visited), ([("updates", "t")], {"a", "b"}))


def _with_routines(pack: Pack) -> Pack:
    procedure = {"database": FieldSpec("database", "text"), "schema": FieldSpec("schema", "text")}
    trigger = {**procedure, "table": FieldSpec("table", "text"), "timing": FieldSpec("timing", "text", required=False)}
    nodes = {**pack.node_types, "procedure": NodeTypeSpec("procedure", "procedure", procedure, writer="tool"),
             "trigger": NodeTypeSpec("trigger", "trigger", trigger, writer="tool")}
    rels = {**pack.rels}
    for rel in ("reads", "writes", "calls"):
        spec = rels[rel]
        rels[rel] = replace(spec, src=(*spec.src, "procedure", "trigger"),
                            dst=(*spec.dst, "procedure") if rel == "calls" else spec.dst)
    code = pack.evidence_kinds["code"]
    kinds = {**pack.evidence_kinds, "code": replace(code, node_types=(*code.node_types, "procedure", "trigger"))}
    return replace(pack, node_types=nodes, rels=rels, evidence_kinds=kinds)


@needs_parsers
class TestTablesInKb(unittest.TestCase):
    template: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.template = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        kb = str(cls.template / "kb")
        assert run(init.main, "--kb", kb, "--pack", str(ROOT / "packs" / "code-repo"))[0] == 0
        for name, files, settings in (
            ("web", {"src/order.ts": WEB}, {}),
            ("api", {"src/OrderController.java": CONTROLLER, "src/OrderService.java": SERVICE,
                     "src/OrderMapper.java": MAPPER, "res/OrderMapper.xml": XML}, {}),
            ("db", {"V1__start.sql": DDL}, {"ddl": {"schema": "shop"}}),
        ):
            (cls.template / name).mkdir()
            git(cls.template / name, "init", "-b", "main")
            commit(cls.template / name, files)
            done = run(add_source.main, name, f"../{name}", "--kb", kb, "--kind", "code", "--branch", "main",
                       "--settings", json.dumps(settings))
            assert done[0] == 0, done

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(self.template, self.root, dirs_exist_ok=True)
        self.kb = self.root / "kb"
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as config:
            config.write('\n[fallback_ok]\nweb = "test"\napi = "test"\n')

    def ddl(self, *args: str, code: int = 0) -> str:
        done = run(ddl.main, "--kb", str(self.kb), *args)
        self.assertEqual(done[0], code, done)
        return done[1] + done[2]

    def rows(self):
        return WikiCodec().read(str(self.kb / "dumps"))

    def bytes(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in (self.kb / "dumps").iterdir()}

    def test_routines_validate_with_index_and_are_retired(self) -> None:
        self.ddl()
        baseline = self.bytes()
        sql = ("DELIMITER //\nCREATE PROCEDURE helper() BEGIN SELECT id FROM orders; END//\n"
               "CREATE PROCEDURE refresh_orders() BEGIN INSERT INTO orders (id) SELECT order_id "
               "FROM order_item; CALL helper(); END//\n"
               "CREATE TRIGGER orders_event AFTER INSERT ON orders FOR EACH ROW BEGIN CALL helper(); END//\n")
        commit(self.root / "db", {"V2__routines.sql": sql})
        load = ddl.load_kb_context

        def context(path: str, *, reject: bool):
            ctx = load(path)
            if "procedure" not in ctx.pack.node_types:
                pack = _with_routines(ctx.pack)
                ctx = replace(ctx, pack=pack, codec=WikiCodec(pack=pack))
            if reject:
                def check_rows(rows, pack):
                    faults = faults_of(rows, pack)
                    if any(node["type"] == "procedure" for node in rows.table("node")):
                        faults.append("routine rejected by test")
                    return faults
                ctx = replace(ctx, check_rows=check_rows)
            return ctx

        with mock.patch.object(ddl, "load_kb_context", side_effect=lambda path: context(path, reject=True)):
            variants: tuple[tuple[str, ...], ...] = (("--dry-run",), ())
            for args in variants:
                self.assertIn("routine rejected by test", self.ddl(*args, code=1))
                self.assertEqual(self.bytes(), baseline)
        with mock.patch.object(ddl, "load_kb_context", side_effect=lambda path: context(path, reject=False)):
            self.ddl()
            routines = {n["label"]: n for n in self.rows().table("node") if n["type"] in {"procedure", "trigger"}}
            self.assertEqual(set(routines), {"helper", "refresh_orders", "orders_event"})
            for label, node in routines.items():
                self.assertTrue(node["summary"])
                attrs = {"database": "db", "schema": "shop"}
                if label == "orders_event":
                    attrs.update(table="orders", timing="AFTER")
                self.assertEqual(attrs_of(node), attrs)
            ids = {n["id"] for n in routines.values()}
            edges = {(e["src"], e["rel"], e["dst"]) for e in self.rows().table("edge") if e["src"] in ids}
            helper, refresh, trigger = (routines[label]["id"] for label in ("helper", "refresh_orders", "orders_event"))
            self.assertEqual(edges, {(helper, "reads", "table.db/shop/orders"), (refresh, "writes", "table.db/shop/orders"),
                                     (refresh, "reads", "table.db/shop/order_item"),
                                     (refresh, "calls", helper), (trigger, "calls", helper)})
            git(self.root / "db", "rm", "V2__routines.sql")
            git(self.root / "db", "commit", "-m", "remove routines")
            self.ddl()
            self.assertFalse(any(n["id"] in ids for n in self.rows().table("node")))
            self.assertFalse(any(e["src"] in ids or e["dst"] in ids for e in self.rows().table("edge")))

    def edges(self, *rels: str) -> dict[tuple[str, str, str], str]:
        return {(e["src"], e["rel"], e["dst"]): e["confidence"] for e in self.rows().table("edge") if e["rel"] in rels}

    def gaps(self) -> dict[str, dict]:
        return {n["id"]: attrs_of(n) for n in self.rows().table("node") if n["type"] == "gap"}

    def gap(self, reason: str) -> tuple[str, dict]:
        found = [(i, a) for i, a in self.gaps().items() if a["reason"] == reason and a["state"] == "open"]
        self.assertEqual(len(found), 1, found)
        return found[0]

    def record(self, table: str, row: dict, gap: str) -> None:
        row = {"origin": "agent", "confidence": "heuristic", **row}
        done = run(record.main, table, "--kb", str(self.kb), "--json", json.dumps(row), "--gap", gap, *sourced.of_gap(self.kb, gap))
        self.assertEqual(done[0], 0, done)

    def bind(self, base: str = "db:default", server: str = "db", client: str = "api", **more: str) -> None:
        gap = next(i for i, a in self.gaps().items() if a.get("base") == base and a["state"] == "open")
        attrs = {"client": client, "base": base, "server": server, **more}
        row = {"id": f"bind.{client}/{base.replace(':', '%3A')}", "type": "binding", "label": base, "summary": "", "attrs_json": json.dumps(attrs)}
        self.record("node", row, gap)

    def test_an_unrelated_commit_rewrites_no_evidence(self) -> None:
        self.ddl()
        before = self.bytes()
        for name in ("db", "api"):
            commit(self.root / name, {"UNRELATED.txt": "x\n"})
        self.ddl()
        after = self.bytes()
        self.assertEqual({name for name in after if after[name] != before.get(name)}, {"node.sql", "node_source_index.sql", "node_source_index_entry.sql", "row_time.sql"})
        before_nodes = set(before["node.sql"].decode("utf-8").splitlines())
        after_nodes = set(after["node.sql"].decode("utf-8").splitlines())
        for line in before_nodes ^ after_nodes:
            self.assertIn("'source_index'", line, line)

    def test_the_definitions_are_stored_with_their_lines(self) -> None:
        self.ddl()
        rows = self.rows()
        self.assertEqual(faults_of(rows, map_cli.load_kb_context(str(self.kb)).pack), [])
        nodes = {n["id"]: n for n in rows.table("node")}
        self.assertEqual(attrs_of(nodes[ORDERS]), {
            "database": "db", "schema": "shop", "engine": "InnoDB", "comment": "what was ordered", "indexes": "primary(id)"})
        self.assertEqual(attrs_of(nodes["column.db/shop/orders::id"]), {
            "type": "bigint", "nullable": False, "auto_increment": True, "key": "primary"})
        self.assertIn(OLD, nodes)
        self.assertIn(("database.db/", "has", "schema.db/shop"), self.edges("has"))
        self.assertEqual(set(self.edges("references")), {("column.db/shop/order_item::order_id", "references", "column.db/shop/orders::id")})
        self.assertEqual(set(self.edges("references").values()), {"tool-checked"})
        proof = {e["row_key"]: json.loads(e["locator_json"]) for e in rows.table("evidence")}
        self.assertEqual(proof["node:column.db/shop/orders::state"], {"path": "V1__start.sql", "line": 3, "line_end": 3})

    def test_a_second_run_writes_nothing(self) -> None:
        self.ddl()
        before = self.bytes()
        self.assertIn("unchanged", self.ddl())
        self.assertEqual(self.bytes(), before)
        self.assertNotIn("unchanged", self.ddl("--full"))
        self.assertEqual(self.bytes(), before)

    def test_a_dry_run_writes_nothing(self) -> None:
        before = self.bytes()
        self.assertIn("dry run", self.ddl("--dry-run"))
        self.assertEqual(self.bytes(), before)

    def test_what_is_gone_is_deleted_and_what_is_unread_is_a_gap(self) -> None:
        self.ddl()
        commit(self.root / "db", {"V2__drop.sql": "DROP TABLE order_item;\nALTER TABLE orders DROP COLUMN state;\nALTER TABLE nowhere ADD x INT;\n"})
        self.ddl()
        ids = {n["id"] for n in self.rows().table("node")}
        self.assertFalse([i for i in ids if "order_item" in i or i.endswith("::state")])
        self.assertEqual(self.edges("references"), {})
        gap = self.gap("ddl-unsupported")[1]
        self.assertEqual((gap["kind"], gap["rel"]), ("ddl", "table"))
        self.assertIn("nowhere", gap["raw"])
        commit(self.root / "db", {"V2__drop.sql": "DROP TABLE order_item;\n"})
        self.ddl()
        self.assertFalse([a for a in self.gaps().values() if a["kind"] == "ddl"])

    def test_a_group_keeps_no_table_that_is_gone(self) -> None:
        self.ddl()
        codec, pack = WikiCodec(), map_cli.load_kb_context(str(self.kb)).pack
        done = run_grouping(codec, str(self.kb / "dumps"), pack, faults_of, "one", lambda nodes, edges, seed=0: ("one", "1", [Group("all", "all", tuple(n.id for n in nodes))]))
        self.assertTrue(done.ok, done.error)
        self.assertIn("table.db/shop/order_item", {dst for _, _, dst in self.edges("groups")})
        commit(self.root / "db", {"V2__drop.sql": "DROP TABLE order_item;\n"})
        self.ddl()
        self.assertNotIn("table.db/shop/order_item", {n["id"] for n in self.rows().table("node")})
        self.assertNotIn("table.db/shop/order_item", {dst for _, _, dst in self.edges("groups")})

    def test_no_link_without_a_binding(self) -> None:
        self.ddl()
        self.assertEqual(self.edges(*USES), {})
        gap = self.gap("base-unbound")[1]
        self.assertEqual((gap["base"], gap["waits"], gap["rel"]), ("db:default", 2, "binding"))

    def test_the_binding_links_one_of_two_tables_with_the_same_name(self) -> None:
        self.ddl()
        self.bind()
        self.ddl()
        self.assertEqual(self.edges(*USES), {(FIND, "reads", ORDERS): "heuristic"})
        self.assertIn("table-dynamic", {a["reason"] for a in self.gaps().values()})
        self.assertEqual(self.gap("no-table")[1]["raw"], "missing_table")
        before = self.bytes()
        self.ddl("--full")
        self.assertEqual(self.bytes(), before)

    def test_the_schema_of_the_binding_decides(self) -> None:
        self.ddl()
        self.bind(schema="old")
        self.ddl()
        self.assertEqual(set(self.edges(*USES)), {(FIND, "reads", OLD)})

    def test_a_model_fills_a_table_from_a_variable(self) -> None:
        self.ddl()
        self.bind()
        self.ddl()
        gap_id, gap = self.gap("table-dynamic")
        self.assertEqual(gap["rel"], "writes")
        self.record("edge", {"src": gap["from"], "rel": "writes", "dst": ORDERS}, gap_id)
        self.ddl("--full")
        self.assertEqual(self.gaps()[gap_id]["state"], "filled")
        self.assertIn((gap["from"], "writes", ORDERS), self.edges("writes"))
        code = SERVICE.replace('"DELETE FROM " + table', '"DELETE FROM order_item"')
        commit(self.root / "api", {"src/OrderService.java": code})
        self.ddl()
        self.assertEqual(self.gaps()[gap_id]["state"], "void")
        self.assertEqual(self.edges("deletes")[gap["from"], "deletes", "table.db/shop/order_item"], "heuristic")

    def test_an_answer_stays_when_the_reader_names_the_place_differently(self) -> None:
        """Each call: how another reader named the place, what was written there, what is asked now."""
        from gungye_wiki.adapters.table_access.java import JavaTableReader

        cases = (
            ("one", "execute(table)", "reads", "reads", "reads or writes", "filled"), ("two", "execute(table)", "reads or writes", "writes", "reads or writes", "filled"),
            ("three", 'queryForList("SELECT * FROM " + table)', "reads", "reads", "reads", "filled"), ("four", "update(table)", "reads", "reads", "writes", "open"),
        )
        methods = "".join(f"  void {name}(String table) {{ jdbc.{call}; }}\n" for name, call, *_ in cases)
        commit(self.root / "api", {"src/OrderService.java": SERVICE.replace("  void none()", methods + "  void none()")})
        said, read = {f"OrderService.{name}(String)": rel for name, _, rel, *_ in cases}, JavaTableReader.read

        def other_words(reader, *args, **more):
            use = read(reader, *args, **more)
            use.unsure = [replace(u, rel=said[u.spot.qualname], raw="other words") if u.spot.qualname in said else u for u in use.unsure]
            return use

        def of(name: str) -> dict[str, dict]:
            return {i: a for i, a in self.gaps().items() if a.get("from", "").endswith(f"OrderService.{name}(String)")}

        with mock.patch.object(JavaTableReader, "read", other_words):
            self.ddl()
            self.bind()
            self.ddl()
            ids = {name: next(iter(of(name))) for name, *_ in cases}
            for name, _, _, answer, *_ in cases:
                self.record("edge", {"src": of(name)[ids[name]]["from"], "rel": answer, "dst": ORDERS}, ids[name])
        self.ddl("--full")
        for name, call, _, answer, asked, state in cases:
            with self.subTest(call):
                live = {i: a for i, a in of(name).items() if a["state"] != "void"}
                self.assertEqual([(a["rel"], a["state"]) for a in live.values()], [(asked, state)])
                self.assertEqual(set(live) == {ids[name]}, state == "filled")
                self.assertIn((next(iter(live.values()))["from"], answer, ORDERS), self.edges(answer))
        told = run(map_cli.main, "--kb", str(self.kb), "--gaps")[1]
        self.assertEqual(told.count("answered before:"), 1)
        self.assertIn(f"answered before: reads {ORDERS}", told)
        before = self.bytes()
        self.ddl("--full")
        self.assertEqual(self.bytes(), before)

    def words(self, at: str = MOVE) -> dict[tuple[str, str], list[tuple[int, str]]]:
        """(relation, table) -> line and word of each statement in OrderService.move."""
        proofs: dict[str, list] = {}
        for e in self.rows().table("evidence"):
            proofs.setdefault(str(e["row_key"]), []).append(json.loads(e["locator_json"]))
        return {(rel, dst): [(w["line"], w.get("said", "")) for w in proofs[f"edge:{src}|{rel}|{dst}"]]
                for src, rel, dst in self.edges(*USES) if src == at}

    def service(self, *lines: str) -> None:
        body = "\n".join(f"    {line}" for line in lines)
        commit(self.root / "api", {"src/OrderService.java": SERVICE.replace("  void none()", f"  void move(Long id) {{\n{body}\n  }}\n  void none()")})

    def test_a_function_that_inserts_and_deletes_has_two_relations_with_a_line_each(self) -> None:
        self.service('jdbc.update("INSERT INTO orders (id) VALUES (?)", id);', 'jdbc.update("DELETE FROM orders WHERE id = ?", id);',
                     'jdbc.update("UPDATE old.orders SET deleted_at = now()");')
        self.ddl()
        self.bind()
        out = self.ddl()
        self.assertRegex(out, r"reads=\d+ creates=1 updates=1 deletes=1 writes=0")
        self.assertEqual(self.words(), {
            ("creates", ORDERS): [(8, "INSERT")], ("deletes", ORDERS): [(9, "DELETE")], ("updates", OLD): [(10, "UPDATE deleted_at")]})
        shown = self.ddl("--touched-by", MOVE)
        for line in (f"creates {ORDERS}", f"deletes {ORDERS}", f"updates {OLD}", "src/OrderService.java:8", "src/OrderService.java:9"):
            self.assertIn(line, shown)
        before = self.bytes()
        self.ddl("--full")
        self.assertEqual(self.bytes(), before)

    def old_rows(self) -> None:
        """A knowledge base as a program made it that knew only `writes`."""
        from gungye_wiki.adapters.table_access.java import JavaTableReader

        read = JavaTableReader.read

        def coarse(reader, *args, **more):
            use = read(reader, *args, **more)
            use.accesses = list(dict.fromkeys(replace(a, rel=direction(a.rel), said="", why="") for a in use.accesses))
            return use

        with mock.patch.object(JavaTableReader, "read", coarse):
            self.ddl()
            self.bind()
            self.ddl("--full")

    def verdict(self, key: str, verdict: str) -> None:
        ctx = map_cli.load_kb_context(str(self.kb))
        done = add_review_verdict(ctx.codec, CLOCK, str(ctx.dump_dir), ctx.pack, faults_of, row_key=key, verdict=verdict, reason="read it", by_person=True)
        self.assertTrue(done.ok, done.error)
        if verdict == "pass":
            done = promote_row(ctx.codec, str(ctx.dump_dir), ctx.pack, faults_of, key)
            self.assertTrue(done.ok, done.error)

    def test_what_a_person_said_of_a_writes_holds_for_the_change_that_is_now_told(self) -> None:
        self.service('jdbc.update("INSERT INTO orders (id) VALUES (?)", id);', 'jdbc.update("DELETE FROM order_item WHERE order_id = ?", id);',
                     'jdbc.update("UPDATE old.orders SET id = 1");')
        self.old_rows()
        self.assertEqual({k[1:] for k in self.edges(*USES) if k[0] == MOVE}, {("writes", ORDERS), ("writes", ITEM), ("writes", OLD)})
        gap_id, gap = self.gap("table-dynamic")
        self.record("edge", {"src": gap["from"], "rel": "writes", "dst": ORDERS}, gap_id)
        self.verdict(f"edge:{MOVE}|writes|{ORDERS}", "pass")
        self.verdict(f"edge:{MOVE}|writes|{ITEM}", "refuted")
        self.assertEqual(self.edges("writes")[MOVE, "writes", ORDERS], "confirmed")
        before = self.bytes()
        for args in (("--full", "--dry-run"), ("--full",)):
            with self.subTest(args):
                out = self.ddl(*args)
                self.assertEqual(out.count("a program before Gungye Wiki 0.8.0 can no longer check it"), 1, out)
                self.assertIn(f"refuted, not stored: edge:{MOVE}|deletes|{ITEM}", out)
                self.assertNotRegex(out, "lowered=[1-9]")
                if "--dry-run" in args:
                    self.assertEqual(self.bytes(), before)
        self.assertEqual({k[1:]: v for k, v in self.edges(*USES).items() if k[0] == MOVE}, {
            ("writes", ORDERS): "confirmed", ("creates", ORDERS): "heuristic", ("writes", ITEM): "heuristic", ("updates", OLD): "heuristic"})
        self.assertEqual(self.gaps()[gap_id]["state"], "filled")
        self.assertIn((gap["from"], "writes", ORDERS), self.edges("writes"))
        before = self.bytes()
        out = self.ddl("--full")
        self.assertNotIn("0.4", out)
        self.assertEqual(self.bytes(), before)
        # The table is found in the code now, and what it does there fits the answer.
        text = SERVICE.replace('"DELETE FROM " + table', '"DELETE FROM " + Texts.T').replace("  void none()", '  void move(Long id) {\n    jdbc.update("TRUNCATE orders");\n  }\n  void none()')
        commit(self.root / "api", {"src/Texts.java": "package shop;\nclass Texts { static final String T = \"orders\"; }\n", "src/OrderService.java": text})
        out = self.ddl()
        self.assertIn(f"lowered edge:{MOVE}|writes|{ORDERS}", out)
        self.assertEqual(self.edges("deletes"), {(MOVE, "deletes", ORDERS): "heuristic", (gap["from"], "deletes", ORDERS): "heuristic"})

    def test_a_filled_place_whose_table_is_found_later_stays_filled(self) -> None:
        self.old_rows()
        gap_id, gap = self.gap("table-dynamic")
        self.record("edge", {"src": gap["from"], "rel": "writes", "dst": ORDERS}, gap_id)
        commit(self.root / "api", {"src/OrderService.java": SERVICE.replace("String table) {", "String given) { String table = Texts.T;")})
        commit(self.root / "api", {"src/Texts.java": "package shop;\nclass Texts { static final String T = \"orders\"; }\n"})
        self.ddl()
        self.assertNotEqual(self.gaps().get(gap_id, {}).get("state"), "contradicted")

    def test_a_pack_without_the_new_relations_keeps_writes_and_is_told_what_to_add(self) -> None:
        from gungye_wiki.adapters.pack_toml import TomlPackLoader

        load = TomlPackLoader.load

        def older(loader, path, **more):
            pack = load(loader, path, **more)
            return replace(pack, rels={k: v for k, v in pack.rels.items() if k not in ("creates", "updates", "deletes")})

        self.service('jdbc.update("INSERT INTO orders (id) VALUES (?)", id);')
        with mock.patch.object(TomlPackLoader, "load", older):
            self.ddl()
            self.bind()
            out = self.ddl()
        self.assertIn("has no relation creates: stored as 'writes'", out)
        self.assertNotIn("before Gungye Wiki", out)
        self.assertEqual(self.words(), {("writes", ORDERS): [(8, "INSERT")]})

    def test_a_row_that_is_only_marked_as_deleted_has_its_own_line(self) -> None:
        jpa = "package shop;\nimport jakarta.persistence.*;\nimport org.hibernate.annotations.*;\n"
        commit(self.root / "api", {
            "src/Order.java": f'{jpa}@Entity @Table(name = "orders") @SoftDelete public class Order {{ @Id Long id; }}\n',
            "src/OrderService.java": f"{jpa}class OrderService {{\n  private final EntityManager em;\n  void move(Order o) {{\n"
            '    em.createQuery("update Order o set o.id = 1");\n    em.remove(o);\n  }\n}\n'})
        self.ddl()
        self.bind()
        self.ddl()
        move = MOVE.replace("Long", "Order")
        found = [w for w in self.words(move)["updates", ORDERS] if w[1]]
        self.assertEqual(found, [(7, "UPDATE"), (8, "soft delete")])
        self.assertIn("    marks as deleted\n", self.ddl("--touched-by", move))

    def test_a_file_that_breaks_keeps_its_rows(self) -> None:
        self.ddl()
        self.bind()
        self.ddl()
        commit(self.root / "api", {"res/OrderMapper.xml": XML.replace("</mapper>", "")})
        self.ddl()
        self.assertIn((FIND, "reads", ORDERS), self.edges("reads"))
        self.assertEqual(self.gap("parse-error")[1]["from"], "mod.api/res/OrderMapper.xml")
        commit(self.root / "api", {"res/OrderMapper.xml": XML, "src/OrderMapper.java": "interface {"})
        self.ddl()
        self.assertIn((FIND, "reads", ORDERS), self.edges("reads"))
        commit(self.root / "api", {"src/OrderMapper.java": MAPPER})
        self.ddl()
        self.assertNotIn("parse-error", {a["reason"] for a in self.gaps().values()})

    def test_odd_definition_files_are_gaps(self) -> None:
        (self.root / "db" / "V2__odd.sql").write_bytes(b"CREATE TABLE x (\xff\xfe\x80 INT);\n")
        (self.root / "db" / "V3__link.sql").symlink_to("V1__start.sql")
        commit(self.root / "db", {"V4__empty.sql": ""})
        self.ddl()
        self.assertEqual({(a["reason"], a["raw"]) for a in self.gaps().values() if a["kind"] == "ddl"}, {
            ("parse-error", "not_utf8"), ("parse-error", "symlink")})
        self.bind()
        self.ddl()
        self.assertNotIn("no-table", {a["reason"] for a in self.gaps().values()})  # it may be in the file that was not read

    def test_a_default_name_needs_an_existing_table_and_cites_its_class(self) -> None:
        up = "<?php\nuse Illuminate\\Database\\Migrations\\Migration;\nreturn new class extends Migration { public function up() {\n"
        php = "<?php\nnamespace App;\nuse Illuminate\\Database\\Eloquent\\Model;\nclass Parcel extends Model {}\nclass Ghost extends Model {}\n"
        commit(self.root / "db", {"database/migrations/2024_01_01_000000_a.php": up + "Schema::create('parcels', function ($t) { $t->id(); });\n} };\n"})
        commit(self.root / "api", {"app/M.php": php, "app/f.php": "<?php\nnamespace App;\nfunction all() { Parcel::all(); Ghost::all(); }\n"})
        self.ddl()
        self.bind()
        self.ddl()
        edge = ("fn.api/app/f.php::all", "reads", "table.db/shop/parcels")
        self.assertIn(edge, self.edges("reads"))
        self.assertIn("ghosts", {a.get("raw") for a in self.gaps().values() if a["reason"] == "no-table"})
        shown = self.ddl("--touched-by", "fn.api/app/f.php::all")
        self.assertIn("table named at api:app/M.php:4 (the framework's default name for Parcel)", shown)

    def test_postgres_tables_and_the_python_and_prisma_code_that_uses_them(self) -> None:
        commit(self.root / "db", {"V1__start.sql": """CREATE TABLE Orders (id bigserial PRIMARY KEY, note text);
CREATE TABLE "Tag" (id int, order_id bigint REFERENCES orders ON DELETE CASCADE);
COMMENT ON TABLE orders IS 'what was sold';
"""})
        done = run(add_source.main, "db", "../db", "--kb", str(self.kb), "--kind", "code", "--branch", "main",
                   "--settings", json.dumps({"ddl": {"dialect": "postgres"}}))
        self.assertEqual(done[0], 0, done)
        commit(self.root / "api", {
            "app/repo.py": "import psycopg\ndef put(c):\n    c.execute('INSERT INTO ORDERS (note) VALUES (%s)', ('a',))\n    c.execute('SELECT * FROM Tag')\n",
            "prisma/schema.prisma": "model Tag {\n  id Int @id\n}\nmodel Ghost {\n  id Int @id\n}\n",
            "web/tag.ts": 'import { PrismaClient } from "@prisma/client";\nconst db = new PrismaClient();\n'
                          "export function tags() { db.ghost.count(); return db.tag.findMany(); }\n"})
        self.ddl()
        self.assertEqual({k for k in self.edges(*USES) if "/app/" in k[0] or "/web/" in k[0]}, set())
        self.assertEqual(len(self.edges("references")), 1)
        self.bind()
        self.ddl()
        links = {k for k in self.edges(*USES) if "/app/" in k[0] or "/web/" in k[0]}
        self.assertEqual(links, {
            ("fn.api/app/repo.py::put", "creates", "table.db/public/orders"),
            ("fn.api/web/tag.ts::tags", "reads", "table.db/public/Tag")})
        # `Tag` without quotes is `tag` to PostgreSQL, and no such table exists; nor is there one for Ghost.
        self.assertLessEqual({"Tag", "Ghost"}, {a.get("raw") for a in self.gaps().values() if a["reason"] == "no-table"})
        self.assertIn("api:prisma/schema.prisma:1", self.ddl("--touched-by", "fn.api/web/tag.ts::tags"))

    def test_each_command_says_once_that_no_definitions_are_registered(self) -> None:
        line, hint = "tables not read: no definitions registered (docs/guide/connect-repositories.md)\n", "hold CREATE TABLE, but its settings have no"
        kb = self.root / "other"
        self.assertEqual(run(init.main, "--kb", str(kb), "--pack", str(ROOT / "packs" / "code-repo"))[0], 0)

        with (kb / "kb.toml").open("a", encoding="utf-8") as config:
            config.write('\n[fallback_ok]\napi = "test"\n')

        def add(name: str, settings: dict) -> None:
            done = run(add_source.main, name, f"../{name}", "--kb", str(kb), "--kind", "code", "--branch", "main", "--settings", json.dumps(settings))
            self.assertEqual(done[0], 0, done)

        def counts() -> list[tuple[int, int]]:
            found = []
            for main, *more in ((ddl.main,), (map_cli.main, "--servers", "off"), (update.main,)):
                code, out, err = run(main, "--kb", str(kb), *more)
                self.assertEqual(code, 0, out + err)
                found.append(((out + err).count(line), (out + err).count(hint)))
            return found

        add("api", {})
        self.assertEqual(counts(), [(1, 0)] * 3)
        commit(self.root / "api", {"src/Changed.java": "class Changed {}\n"})
        code, out, err = run(update.main, "--kb", str(kb), "--no-map")
        self.assertEqual((code, line in out + err), (0, False), out + err)
        shutil.copytree(self.root / "db", self.root / "later")
        add("later", {})
        self.assertEqual(counts(), [(0, 1)] * 3)
        commit(self.root / "later", {"V1__start.sql": "SELECT 1;\n"})
        add("db", {"ddl": {"schema": "shop"}})
        self.assertEqual(counts(), [(0, 0)] * 3)

    def test_without_definitions_nothing_happens(self) -> None:
        kb = self.root / "other"
        self.assertEqual(run(init.main, "--kb", str(kb), "--pack", str(ROOT / "packs" / "code-repo"))[0], 0)
        run(add_source.main, "db", "../db", "--kb", str(kb), "--kind", "code", "--branch", "main")
        before = {p.name: p.read_bytes() for p in (kb / "dumps").iterdir()}
        done = run(ddl.main, "--kb", str(kb))
        self.assertEqual(done[0], 0, done)
        self.assertIn("1 .sql files of db hold CREATE TABLE", done[1])
        self.assertEqual({p.name: p.read_bytes() for p in (kb / "dumps").iterdir()}, before)

    def confirm(self, binding: str) -> None:
        """As the gateway stores it after a review by a model that found the lines."""
        codec, dumps = WikiCodec(), str(self.kb / "dumps")
        ctx = map_cli.load_kb_context(str(self.kb))
        rows = codec.read(dumps)
        if not any(e["row_key"] == f"node:{binding}" for e in rows.table("evidence")):
            gap = next(n["id"] for n in rows.table("node") if attrs_of(n).get("filled_by") == f"node:{binding}")
            line = next(e for e in rows.table("evidence") if e["row_key"] == f"node:{gap}")
            rows.upsert("evidence", {**line, "row_key": f"node:{binding}", "seq": 1})
            codec.write(dumps, rows)
        done = add_review_verdict(codec, CLOCK, dumps, ctx.pack, faults_of, row_key=f"node:{binding}", expected_sha256=sha_of(dumps, f"node:{binding}"), verdict="pass", reason="read it")
        self.assertTrue(done.ok, done.error)
        done = promote_row(codec, dumps, ctx.pack, faults_of, f"node:{binding}")
        self.assertTrue(done.ok, done.error)

    def refute(self, key: str) -> None:
        done = run(review.main, "add", "--kb", str(self.kb), "--row-key", key, "--verdict", "refuted", "--reason", "read it")
        self.assertEqual(done[0], 0, done)

    def drawn(self) -> int:
        """How many relations of tools the map counts."""
        said = run(map_cli.main, "--status", "--kb", str(self.kb))[1]
        found = re.search(r"^relations drawn by tool=(\d+)", said, re.M)
        assert found is not None, said
        return int(found[1])

    def shown(self, src: str, dst: str) -> dict[str, str]:
        """The line of this relation in each command, "" where it is not shown."""
        plan = self.root / "plan.json"
        plan.write_text(json.dumps({"question": "q", "steps": [{"op": "Path", "args": {"a": src, "b": dst}, "out": "p"}]}), encoding="utf-8")
        said = {name: run(m.main, "--plan", str(plan), "--kb", str(self.kb))[1] for name, m in (("query", query), ("answer", answer))}
        said["ddl"] = self.ddl("--touched-by", src)
        return {name: next((x for x in out.splitlines() if src in x and dst in x), "") for name, out in said.items()}

    def draw(self) -> None:
        done = run(map_cli.main, "--kb", str(self.kb), "--servers", "off")
        self.assertEqual(done[0], 0, done)

    def join_screen_and_table(self, confirmed: bool = False) -> tuple[str, str]:
        self.draw()
        self.bind()
        self.bind("API_URL", "api", "web")
        if confirmed:
            for binding in BINDINGS:
                self.confirm(binding)
        self.draw()
        # The calls inside a source need its language server, which these tests do not start.
        controller, load = "fn.api/src/OrderController.java::OrderController.one(Long)", "fn.api/src/OrderService.java::OrderService.load(Long)"
        rows = self.rows()
        proof = {e["row_key"]: e for e in rows.table("evidence")}
        from gungye_wiki.domain.model import TOOL_CHECKED, Change
        from gungye_wiki.application.gateway import apply_gateway_changes

        ctx = map_cli.load_kb_context(str(self.kb))
        adapter = map_cli.make_evidence_adapters(ctx.kb_dir)["code"]
        source = next(s for n, s in ddl.code_sources(rows, ctx.pack, ctx.fs, str(ctx.kb_dir)).items() if n == "api")
        changes = []
        for src, dst, path, line in ((controller, load, "src/OrderController.java", 7), (load, FIND, "src/OrderService.java", 5)):
            if f"node:{load}" not in proof and dst == load:
                changes.append(Change("upsert", "node", {
                    "id": load, "type": "function", "label": "OrderService.load(Long)", "summary": "", "origin": "extract",
                    "attrs_json": json.dumps({"path": path, "symbol": "OrderService.load(Long)"}), "confidence": TOOL_CHECKED}))
            from gungye_wiki.domain.model import Locator

            where = {"path": path, "line": line, "line_end": line}
            anchor = adapter.anchor(source, Locator("code", where)).to_json()
            keys = [f"edge:{src}|calls|{dst}"] + ([f"node:{load}"] if dst == load else [])
            changes.append(Change("upsert", "edge", {"src": src, "rel": "calls", "dst": dst, "origin": "extract", "confidence": TOOL_CHECKED}))
            changes += [Change("upsert", "evidence", {
                "row_key": k, "seq": 1, "kind": "code", "source": "api", "locator_json": json.dumps(where), "anchor_json": anchor}) for k in keys]
        updated, result = apply_gateway_changes(rows, changes, ctx.pack, faults_of, by_tool=True)
        self.assertTrue(result.ok, result.error)
        write_rows(ctx.codec, str(ctx.dump_dir), updated)
        return controller, load

    def draw_a_design_of(self, code: str) -> str:
        """A design screen in this wiki, and the relation that says `code` draws it, with a proof of each end."""
        done = run(pack_script.main, "add", str(ROOT / "packs" / "ui-design"), "--kb", str(self.kb))
        self.assertEqual(done[0], 0, done)
        (self.root / "designs").mkdir()
        unit = DesignUnitSpec(
            unit_id="order", title="주문 상세", unit_kind="screen", connector="figma", file_key="abc", node_id="1:2",
            origin_url="https://www.figma.com/design/abc/x?node-id=1-2", body="## 주문 상세\n\n- 주문 상세\n")
        (self.root / "designs" / "order.unit.md").write_text(render_unit_markdown(unit), encoding="utf-8")
        for script, args in ((add_source, ("designs", "../designs", "--kind", "design")), (fetch, ()), (ingest, ()), (extract, ())):
            done = run(script.main, *args, "--kb", str(self.kb))
            self.assertEqual(done[0], 0, done)
        from gungye_wiki.application.gateway import apply_gateway_changes
        from gungye_wiki.domain.model import Change

        ctx, view = map_cli.load_kb_context(str(self.kb)), "screen.order"
        with ctx.codec.look(str(ctx.dump_dir)) as look:
            rows = look.everything()  # with the texts of the passages, which the files do not hold
        own = {e["row_key"]: e for e in rows.table("evidence")}
        key = f"edge:{code}|draws|{view}"
        changes = [Change("upsert", "edge", {"src": code, "rel": "draws", "dst": view, "origin": "extract", "confidence": "tool-checked"})]
        changes += [Change("upsert", "evidence", {**own[place], "row_key": key, "seq": n})
                    for n, place in enumerate((f"node:{code}", f"node:{view}"), 1)]
        updated, result = apply_gateway_changes(rows, changes, ctx.pack, faults_of, by_tool=True)
        self.assertTrue(result.ok, result.error)
        write_rows(ctx.codec, str(ctx.dump_dir), updated)
        return view

    def test_a_design_screen_reaches_its_table_through_its_code(self) -> None:
        self.join_screen_and_table()
        view = self.draw_a_design_of(SCREEN)
        found, watch = json.loads(self.ddl("--touched-by", "주문 상세", "--json")), Watch()  # the first run builds the view
        with watch.on():
            self.assertEqual(found, json.loads(self.ddl("--touched-by", "주문 상세", "--json")))
        self.assertEqual(watch.found, {})  # no table is read whole
        self.assertEqual(found, json.loads(self.ddl("--touched-by", view, "--json")))
        steps = found["touches"][0]["steps"]
        self.assertEqual([s["rel"] for s in steps], ["draws", "requests", "routes", "calls", "calls", "reads"])
        self.assertEqual((steps[0]["src"], steps[0]["dst"], steps[0]["current"]), (SCREEN, view, True))
        self.assertIn("design designs:order.unit.md", steps[0]["at"])
        done = run(review.main, "add", "--kb", str(self.kb), "--row-key", f"edge:{SCREEN}|draws|{view}", "--verdict", "refuted", "--reason", "read it")
        self.assertEqual(done[0], 0, done)
        self.assertIn("no code is linked to the screen", self.ddl("--touched-by", view, code=1))

    def test_a_screen_reaches_its_table_with_a_citation_at_each_step(self) -> None:
        controller, load = self.join_screen_and_table()
        found, watch = json.loads(self.ddl("--touched-by", "showOrder", "--json")), Watch()
        with watch.on():
            self.assertEqual(json.loads(self.ddl("--touched-by", "showOrder", "--json")), found)
        self.assertEqual(watch.found, {})  # no table is read whole
        self.assertEqual([(t["rel"], t["table"]) for t in found["touches"]], [("reads", ORDERS)])
        self.assertEqual([(s["rel"], s["at"], s["current"]) for s in found["touches"][0]["steps"]], [
            ("requests", "web:src/order.ts:2", True),
            ("routes", "api:src/OrderController.java:6", True),
            ("calls", "api:src/OrderController.java:7", True),
            ("calls", "api:src/OrderService.java:5", True),
            ("reads", "api:res/OrderMapper.xml:2", True),
        ])
        stored = self.bytes()
        for wrong in (f"edge:{controller}|calls|{load}", "node:bind.web/API_URL", f"node:{load}"):  # refuted: no way through
            done = run(review.main, "add", "--kb", str(self.kb), "--row-key", wrong, "--verdict", "refuted", "--reason", "read it")
            self.assertEqual(done[0], 0, done)
            self.assertEqual(json.loads(self.ddl("--touched-by", "showOrder", "--json"))["touches"], [], wrong)
            for name, data in stored.items():
                (self.kb / "dumps" / name).write_bytes(data)
        commit(self.root / "api", {"res/OrderMapper.xml": XML.replace("SELECT *", "SELECT id")})
        self.assertRegex(self.ddl("--touched-by", "showOrder"), re.compile(r"-reads->.*CHANGED since it was read"))
        self.ddl("--touched-by", "nobody", code=1)

    def without_types(self):
        """A knowledge base whose rows of tables name a Java function without the types of its parameters."""
        def plain(kind, routine) -> str:
            return without_types(named_with_types(kind, routine))

        named_with_types = JavaType.name_of
        for item in (mock.patch.object(JavaType, "name_of", plain), mock.patch.object(JavaTableReader, "version", "9"),
                     mock.patch.object(db_write_uc, "misnamed", lambda functions, defined: [])):
            item.start()
            self.addCleanup(item.stop)

    def functions(self) -> dict[str, str]:
        return {n["id"].rpartition("::")[2]: n["confidence"] for n in self.rows().table("node")
                if n["type"] == "function" and ".java" in n["id"]}

    def used(self) -> dict[tuple[str, str, str], str]:
        return {(src.rpartition("::")[2], rel, dst): grade for (src, rel, dst), grade in self.edges(*USES).items()}

    def deleting(self, *methods: str) -> None:
        """The handler of the route deletes orders itself, and stands beside `methods`."""
        body = "".join(f"  {m}\n" for m in methods)
        commit(self.root / "api", {"src/OrderController.java": CONTROLLER.replace(
            "return service.load(id); }", f'return jdbc.update("DELETE FROM orders"); }}\n{body}').replace(
            "OrderService service", "org.springframework.jdbc.core.JdbcTemplate jdbc")})

    def faults(self) -> set[str]:
        """The checks that fail, apart from those that miss what update.py and build.py make."""
        done = run(check.main, "--kb", str(self.kb))
        return {x.split()[1] for x in "".join(done[1:]).splitlines() if x.startswith("FAIL")} - {"C3_inputs_present", "C4_store_fresh"}

    def content(self) -> dict[str, list]:
        """All that a run draws, without what it notes about itself."""
        rows = self.rows()
        found = {t: [dict(r) for r in rows.table(t) if r.get("type") != "index"] for t in ("node", "edge")}
        for node in found["node"]:  # only the map reads signatures, of the functions that have a row by then
            node["attrs_json"] = {k: v for k, v in attrs_of(node).items() if k != "signature"}
        kept = {f"node:{n['id']}" for n in found["node"]} | {f"edge:{e['src']}|{e['rel']}|{e['dst']}" for e in found["edge"]}
        return found | {"evidence": [e for e in rows.table("evidence") if e["row_key"] in kept]}

    def test_the_map_and_the_tables_give_a_function_one_row_in_either_order(self) -> None:
        self.deleting()
        self.ddl()
        self.bind()
        fresh = self.bytes()
        self.ddl("--full")
        self.draw()
        one = self.content()
        for name in self.bytes().keys() - fresh.keys():
            (self.kb / "dumps" / name).unlink()  # a file of a type that only the map draws: going back takes it away
        for name, data in fresh.items():
            (self.kb / "dumps" / name).write_bytes(data)
        self.draw()
        self.ddl("--full")
        self.assertEqual(self.content(), one)
        self.assertEqual(sorted(n for n in self.functions() if ".one" in n or "find" in n), ["OrderController.one(Long)", "OrderMapper.find(Long)"])
        self.bind("API_URL", "api", "web")
        self.draw()
        found = json.loads(self.ddl("--touched-by", "showOrder", "--json"))
        self.assertEqual([(t["rel"], t["table"], [s["rel"] for s in t["steps"]]) for t in found["touches"]],
                         [("deletes", ORDERS, ["requests", "routes", "deletes"])])

    def test_a_name_that_the_map_does_not_give_is_not_written(self) -> None:
        before = self.bytes()
        with mock.patch.object(JavaType, "name_of", lambda kind, routine: f"{kind.qualname}.find"):
            self.assertIn("the map has no function of these names", self.ddl(code=1))
        self.assertEqual(self.bytes(), before)

    def test_a_statement_of_a_mapper_with_several_methods_of_its_name_is_an_open_place(self) -> None:
        commit(self.root / "api", {"src/OrderMapper.java": MAPPER.replace("}", "  Object find(String code);\n}")})
        self.ddl()
        self.bind()
        self.ddl()
        self.assertEqual([a["raw"] for a in self.gaps().values() if "find" in str(a.get("raw"))],
                         ["shop.OrderMapper.find is the name of several methods: find(Long), find(String)"])
        self.assertFalse([k for k in self.used() if "find" in k[0]])

    def test_the_rows_of_one_function_with_and_without_types_become_one_and_stay_confirmed(self) -> None:
        self.deleting()
        self.without_types()
        self.ddl()
        self.bind()
        self.draw()
        self.assertLessEqual({"OrderController.one", "OrderController.one(Long)"}, set(self.functions()))
        old = "fn.api/src/OrderController.java::OrderController.one"
        for key in (f"node:{old}", f"edge:{old}|deletes|{ORDERS}"):
            self.verdict(key, "pass")
        both = self.bytes()
        mock.patch.stopall()
        for run_it in (self.ddl, self.draw):
            with self.subTest(run_it.__name__):
                for name, data in both.items():
                    (self.kb / "dumps" / name).write_bytes(data)
                run_it()
                functions = self.functions()
                self.assertEqual({k: v for k, v in functions.items() if ".one" in k}, {"OrderController.one(Long)": "confirmed"})
                self.assertEqual(self.used()["OrderController.one(Long)", "deletes", ORDERS], "confirmed")
                self.assertNotIn("OrderService.any", functions)
                self.assertEqual({a["from"].rpartition("::")[2] for i, a in self.gaps().items() if "OrderService" in i},
                                 {"OrderService.any(String)", "OrderService.none()"})
                self.assertEqual(self.faults(), set())
                once = self.content()
                run_it()
                self.assertEqual(self.content(), once)

    def test_what_was_confirmed_of_two_methods_together_is_confirmed_of_neither(self) -> None:
        self.deleting('void one(String code) { jdbc.update("UPDATE old.orders SET id = 1"); }')
        self.without_types()
        self.ddl()
        self.bind()
        self.draw()
        old = "fn.api/src/OrderController.java::OrderController.one"
        for key in (f"node:{old}", f"edge:{old}|deletes|{ORDERS}", f"edge:{old}|updates|{OLD}"):
            self.verdict(key, "pass")
        both = self.bytes()
        mock.patch.stopall()
        for run_it in (self.ddl, self.draw):
            with self.subTest(run_it.__name__):
                for name, data in both.items():
                    (self.kb / "dumps" / name).write_bytes(data)
                run_it()
                self.assertEqual({k for k in self.used() if ".one" in k[0]}, {
                    ("OrderController.one(Long)", "deletes", ORDERS), ("OrderController.one(String)", "updates", OLD)})
                self.assertNotIn("confirmed", [v for k, v in self.used().items() if ".one" in k[0]])
                self.assertEqual({k for k in self.functions() if ".one" in k}, {"OrderController.one(Long)", "OrderController.one(String)"})
                self.assertNotIn("confirmed", [v for k, v in self.functions().items() if ".one" in k])
                self.assertEqual(self.faults(), {"C9_confirmed_reviewed"})  # it says that these reviews hold for nothing now

    def test_querydsl_code_leads_to_the_table_of_the_binding(self) -> None:
        commit(self.root / "api", {
            "src/Basket.java": 'package shop;\nimport jakarta.persistence.*;\n@Entity @Table(name = "orders")\nclass Basket { @Id Long id; }\n',
            "src/Shelf.java": """package shop;
import com.querydsl.jpa.impl.JPAQueryFactory;
import static shop.QBasket.basket;
class Shelf {
  private JPAQueryFactory queryFactory;
  Object all() { return queryFactory.selectFrom(basket).fetch(); }
  void empty() { queryFactory.delete(basket).execute(); }
}
"""})
        self.ddl()
        self.bind()
        self.ddl()
        found = {(src.rpartition("::")[2], rel, dst) for src, rel, dst in self.edges(*USES) if "Shelf" in src}
        self.assertEqual(found, {("Shelf.all()", "reads", ORDERS), ("Shelf.empty()", "deletes", ORDERS)})

    def test_two_connections_lead_to_two_tables_of_one_name(self) -> None:
        files = {"src/Desk.java": """package app;
import jakarta.persistence.EntityManager;
class Desk {
  private EntityManager em;
  void sell(now.Sale given) { em.persist(given); }
  void look(Long id) { em.find(past.Sale.class, id); }
  void lost(Long id) { em.find(other.Sale.class, id); }
}
"""}
        for package in ("now", "past", "other"):
            files[f"src/{package}/Sale.java"] = (
                f'package {package};\nimport jakarta.persistence.*;\n@Entity @Table(name = "orders")\npublic class Sale {{ @Id Long id; }}\n')
        for name, package in (("NowDb", "now"), ("PastDb", "past")):
            files[f"src/{name}.java"] = (
                "package app;\nimport org.springframework.data.jpa.repository.config.EnableJpaRepositories;\n"
                f'@EnableJpaRepositories(basePackages = "{package}")\nclass {name} {{\n'
                f'  Object factory(Builder builder) {{ return builder.packages("{package}").build(); }}\n}}\n')
        commit(self.root / "api", files)
        self.ddl()
        self.bind("db:NowDb", schema="shop")
        self.bind("db:PastDb", schema="old")
        self.ddl()
        found = {(src.rpartition("::")[2], rel, dst) for src, rel, dst in self.edges(*USES) if "Desk" in src}
        self.assertEqual(found, {("Desk.sell(Sale)", "creates", ORDERS), ("Desk.look(Long)", "reads", "table.db/old/orders")})
        waiting = [a for a in self.gaps().values() if str(a.get("from")).endswith("Desk.lost(Long)") and a["state"] == "open"]
        self.assertEqual([a["raw"] for a in waiting], ["one of several connections"])

    def test_who_changes_a_table_names_the_job_and_the_job_its_time(self) -> None:
        commit(self.root / "api", {"src/Nightly.java": """import org.springframework.scheduling.annotation.Scheduled;
class Nightly {
  private final org.springframework.jdbc.core.JdbcTemplate jdbc;
  @Scheduled(cron = "0 0 2 * * *")
  void close() { jdbc.update("UPDATE orders SET id = 1"); }
}
"""})
        self.ddl()
        self.bind()
        self.ddl()
        for command, *more in ((map_cli.main, "--servers", "off"), (fetch.main,), (build.main,)):
            done = run(command, "--kb", str(self.kb), *more)
            self.assertEqual(done[0], 0, done)
        for command in (query.main, answer.main):
            self.assertIn("Nightly.close", run(command, "--kb", str(self.kb), "orders 테이블은 누가 바꿔?")[1])
            self.assertIn("cron=0 0 2 * * *", run(command, "--kb", str(self.kb), "Nightly.close")[1])

    def test_every_command_marks_an_address_that_only_a_model_reviewed(self) -> None:
        controller, _ = self.join_screen_and_table(confirmed=True)
        for binding, src, dst in ((BINDINGS[0], SCREEN, ROUTE), (BINDINGS[1], FIND, ORDERS)):
            for name, line in self.shown(src, dst).items():
                with self.subTest(command=name, binding=binding):
                    self.assertIn("[tool-checked]", line)
                    self.assertIn(f"[address reviewed by a model only: {binding}]", line)
        steps = json.loads(self.ddl("--touched-by", "showOrder", "--json"))["touches"][0]["steps"]
        self.assertEqual({s["rel"]: s["rests_on"] for s in steps}, {
            "requests": [{"id": BINDINGS[0], "checked_by": "model"}], "routes": [], "calls": [],
            "reads": [{"id": BINDINGS[1], "checked_by": "model"}]})

    def test_a_relation_on_a_refuted_address_is_in_no_command(self) -> None:
        self.join_screen_and_table(confirmed=True)
        stored = self.bytes()
        for binding, src, dst in ((BINDINGS[0], SCREEN, ROUTE), (BINDINGS[1], FIND, ORDERS)):
            with self.subTest(binding):
                self.assertTrue(all(self.shown(src, dst).values()))
                drawn = self.drawn()
                self.refute(f"node:{binding}")
                self.assertEqual(self.shown(src, dst), {"query": "", "answer": "", "ddl": ""})
                self.assertEqual(self.drawn(), drawn - 1)
            for name, data in stored.items():
                (self.kb / "dumps" / name).write_bytes(data)

    def test_the_checks_pass(self) -> None:
        self.ddl()
        self.bind()
        self.ddl()
        self.assertEqual(run(build.main, "--kb", str(self.kb))[0], 0)
        done = run(check.main, "--kb", str(self.kb))
        failed = [x for x in done[1].splitlines() if x.startswith("FAIL")]
        self.assertFalse([x for x in failed if "empty input" not in x and "C15" not in x], done)


if __name__ == "__main__":
    unittest.main()

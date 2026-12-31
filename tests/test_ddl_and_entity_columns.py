"""Column evidence from overlapping DDL and Java sources, without a database."""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401
from gungye_wiki.application import db_kb_uc, db_write_uc  # noqa: E402
from gungye_wiki.application.db_schema_uc import DdlSource, read_db_schema  # noqa: E402
from gungye_wiki.domain.db_schema import Catalog  # noqa: E402
from gungye_wiki.domain.table_access import DEFAULT_BASE, UNKNOWN, Target  # noqa: E402
from gungye_wiki.ports.route_map import SourceFiles  # noqa: E402

ORDER = """package shop;
import jakarta.persistence.*;
@Entity @Table(name="orders")
class Order {
    @Column(name="ID") Long key;
    @Column(name="memo") String note;
    String extra;
    @Transient String ignored;
}
"""


@unittest.skipUnless(importlib.util.find_spec("sqlglot"), "needs ddl")
class TestColumns(unittest.TestCase):
    def catalog(self, *definitions: str, grouped: bool = True) -> Catalog:
        from gungye_wiki.adapters.ddl.sql_files import SqlDdlReader

        sources = [DdlSource(name, {"schema.sql": sql}, "shared" if grouped else "", "shop", "mysql")
                   for name, sql in zip(("one", "two"), definitions)]
        return read_db_schema(sources, SqlDdlReader()).catalog

    def test_duplicate_adds_columns_with_their_own_source(self) -> None:
        catalog = self.catalog("CREATE TABLE orders (id bigint, memo text);", "\nCREATE TABLE orders (ID int, coupon int);")
        table, = catalog.tables.values()
        self.assertTrue(table.incomplete)
        self.assertEqual([(c.name, c.place.source, c.place.line) for c in table.columns],
                         [("id", "one", 1), ("memo", "one", 1), ("coupon", "two", 2)])
        self.assertEqual({g.reason for g in catalog.gaps}, {"duplicate-table", "column-type-mismatch"})
        gap, = [g for g in catalog.gaps if g.reason == "duplicate-table"]
        self.assertIn("coupon", gap.detail)
        self.assertIn("id", gap.detail.lower())

    def test_if_not_exists_keeps_the_original(self) -> None:
        catalog = self.catalog("CREATE TABLE orders (id bigint);", "CREATE TABLE IF NOT EXISTS orders (coupon int);")
        table, = catalog.tables.values()
        self.assertEqual([c.name for c in table.columns], ["id"])
        self.assertFalse(catalog.gaps)

    def test_shared_database_518(self) -> None:
        catalog = self.catalog("CREATE TABLE orders (id bigint primary key, total int);",
                               "CREATE TABLE orders (id bigint primary key, total int, memo varchar(20));\n"
                               "CREATE TABLE coupons (id bigint primary key);")
        self.assertEqual(len(catalog.tables), 2)
        orders = catalog.tables["shared", "shop", "orders"]
        self.assertEqual({c.name: c.place.source for c in orders.columns}, {"id": "one", "total": "one", "memo": "two"})

    @unittest.skipUnless(importlib.util.find_spec("tree_sitter_java"), "needs map")
    def test_reviewed_binding_does_not_confirm_naming_or_cascade(self) -> None:
        from gungye_wiki.adapters.table_access.java import JavaTableReader

        catalog = self.catalog("CREATE TABLE orders (id int); CREATE TABLE order_line (id int); CREATE TABLE order_item (id int);")
        tree = Mock()
        tree.load.return_value = SourceFiles({"Orders.java": """package shop;
import jakarta.persistence.*;
import org.springframework.data.jpa.repository.JpaRepository;
class Naming implements PhysicalNamingStrategy {}
@Entity @Table(name="orders") class Order {
    @OneToOne(cascade=CascadeType.ALL) OrderLine line;
    @ManyToOne(cascade=CascadeType.PERSIST) OrderItem item;
}
@Entity @Table(name="order_line") class OrderLine {}
@Entity class OrderItem {}
interface Orders extends JpaRepository<Order,Long> {}
class Service { Orders repo; void submit(Order order) { repo.save(order); } }
"""})
        used = db_kb_uc._read_use(
            "svc", tree, (JavaTableReader(),), {DEFAULT_BASE: Target(("shared",), "shop", True, True)},
            Target(("svc",), "", True, True), db_kb_uc._Values(list(catalog.tables.values()), []), {"shared"}, False,
        )
        self.assertEqual({(link.table[2], link.exact) for link in used.links}, {("orders", False), ("order_line", False)})
        self.assertEqual([g.candidates for g in used.gaps if g.reason == "table-dynamic"], [(("shared", "shop", "order_item"),)])

    def drawn(self, catalog: Catalog, bound: bool) -> db_write_uc._Drawer:
        from gungye_wiki.adapters.table_access.java import JavaTableReader

        tables = list(catalog.tables.values())
        tree = Mock()
        tree.load.return_value = SourceFiles({"Order.java": ORDER})
        targets = {DEFAULT_BASE: Target(("one",), "shop", True, True)} if bound else {}
        available = {k[0] for k in catalog.tables}
        used = db_kb_uc._read_use(
            "svc", tree, (JavaTableReader(),), targets,
            Target(("svc",), "", True, True), db_kb_uc._Values(tables, []), available, False,
        )
        sources = {n: db_write_uc.ReadSource("commit", {}, {}, {}) for n in ("one", "two", "svc")}
        facts = db_write_uc.DbFacts(tables=tables, sources=sources, code_tables=used.code_tables)
        adapter = Mock()
        adapter.anchor.return_value.to_json.return_value = "{}"
        drawer = db_write_uc._Drawer({n: Mock(kind="code") for n in sources}, facts, adapter, Mock())
        drawer.database()
        return drawer

    @unittest.skipUnless(importlib.util.find_spec("tree_sitter_java"), "needs map")
    def test_entity_columns_and_evidence(self) -> None:
        for count, grouped, bound in ((2, False, False), (2, True, False), (1, False, False), (2, False, True)):
            with self.subTest(count=count, grouped=grouped, bound=bound):
                catalog = self.catalog(*(["CREATE TABLE orders (id bigint);"] * count), grouped=grouped)
                drawer = self.drawn(catalog, bound)
                rows = list(drawer.rows.values())
                (memo, proof), = [(row, p) for kind, row, p in rows if kind == "node" and row["label"] == "orders.memo"]
                self.assertEqual(proof[0]["source"], "svc")
                self.assertEqual(json.loads(proof[0]["locator_json"]), {"path": "Order.java", "line": 6, "line_end": 6})
                self.assertEqual(json.loads(memo["attrs_json"]), {"type": UNKNOWN})
                if count == 2 and not grouped and not bound:
                    self.assertTrue(memo["id"].startswith("column.code.svc/"))
                    continue
                table = next(iter(catalog.tables.values()))
                self.assertEqual(memo["summary"], "Column shop.orders.memo: 코드에 이름이 있고, 정의에는 없음")
                self.assertEqual(memo["id"], table.column_id("memo"))
                self.assertIn("node:" + table.column_id("extra"), drawer.rows)
                self.assertNotIn("node:" + table.column_id("ignored"), drawer.rows)
                self.assertNotIn("node:" + table.column_id("ID"), drawer.rows)
                self.assertTrue(any(kind == "edge" and row["src"] == table.id and row["rel"] == "has"
                                    and row["dst"] == memo["id"] and p == proof for kind, row, p in rows))

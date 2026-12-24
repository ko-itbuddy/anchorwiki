"""Tables that only the code names: shown with a mark, and one with the definition once that is there."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from scripts import add_source, answer, build, ddl, fetch, init, query  # noqa: E402
from test_map_kb import run  # noqa: E402
from test_map_write import commit, git  # noqa: E402
from test_table_access import needs_parsers  # noqa: E402

MARK = "코드에 이름이 있고, 정의는 보지 못함"
ENTITY = """package shop;
import jakarta.persistence.*;
import org.springframework.boot.SpringApplication;
@Entity
@Table(name = "orders")
class Order {
  @Id Long id;
  @Column(name = "rider_id") Long rider;
  String note;
}
"""
CODE = """package shop;
import org.springframework.data.jpa.repository.JpaRepository;
interface Orders extends JpaRepository<Order, Long> { }
class Desk {
  private final Orders orders;
  Desk(Orders orders) { this.orders = orders; }
  void take(Order order) { orders.save(order); }
  Order show(Long id) { return orders.findById(id).get(); }
}
"""
QUERYDSL = """package shop.q;
import com.querydsl.sql.ColumnMetadata;
public class QOrder extends com.querydsl.sql.RelationalPathBase<QOrder> {
  public QOrder(String variable) {
    super(QOrder.class, forVariable(variable), "null", "orders");
    addMetadata();
  }
  public QOrder(String variable, String schema, String table) {
    super(QOrder.class, forVariable(variable), schema, table);
  }
  public void addMetadata() {
    addMetadata(rider, ColumnMetadata.named("rider_id").withIndex(1));
  }
}
"""
OWN = "table.code.api/모름/orders"
TAKE, SHOW = "fn.api/src/Desk.java::Desk.take(Order)", "fn.api/src/Desk.java::Desk.show(Long)"


@needs_parsers
class TestTablesOfTheCode(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb = self.root / "kb"
        self.assertEqual(run(init.main, "--kb", str(self.kb), "--pack", str(ROOT / "packs" / "code-repo"))[0], 0)

    def source(self, name: str, files: dict[str, str], settings: dict | None = None) -> None:
        (self.root / name).mkdir()
        git(self.root / name, "init", "-b", "main")
        commit(self.root / name, files)
        done = run(add_source.main, name, f"../{name}", "--kb", str(self.kb), "--kind", "code", "--branch", "main",
                   "--settings", json.dumps(settings or {}))
        self.assertEqual(done[0], 0, done)

    def draw(self) -> str:
        done = run(ddl.main, "--kb", str(self.kb))
        self.assertEqual(done[0], 0, done)
        return done[1]

    def rows(self):
        return SqlDumpCodec("sqldump-4").read(str(self.kb / "dumps"))

    def nodes(self, kind: str) -> dict[str, str]:
        return {n["id"]: n["label"] for n in self.rows().table("node") if n["type"] == kind}

    def said(self) -> dict[str, str]:
        return {n["id"]: n["summary"] for n in self.rows().table("node") if n["type"] == "table"}

    def uses(self) -> dict[tuple[str, str, str], str]:
        return {(e["src"], e["rel"], e["dst"]): e["confidence"] for e in self.rows().table("edge") if e["rel"] in ("reads", "writes")}

    def test_an_entity_is_shown_with_its_users_and_the_mark(self) -> None:
        self.source("api", {"src/Order.java": ENTITY, "src/Desk.java": CODE})
        self.draw()
        self.assertEqual(self.said(), {OWN: f"Table orders: {MARK}"})
        self.assertEqual(list(self.nodes("column")), ["column.code.api/모름/orders::rider_id"])
        self.assertEqual(self.uses(), {(TAKE, "writes", OWN): "tool-checked", (SHOW, "reads", OWN): "tool-checked"})
        self.assertEqual([n for n in self.nodes("gap")], [])
        before = [p.read_bytes() for p in sorted((self.kb / "dumps").iterdir())]
        self.draw()
        self.assertEqual([p.read_bytes() for p in sorted((self.kb / "dumps").iterdir())], before)
        for command in (fetch.main, build.main):
            self.assertEqual(run(command, "--kb", str(self.kb))[0], 0)
        for command, mark in ((query.main, OWN), (answer.main, MARK)):
            shown = run(command, "--kb", str(self.kb), "orders 테이블은 어디에서 고치나?")[1]
            self.assertIn(mark, shown)
            self.assertIn("Desk.take", shown)

    def test_a_class_that_querydsl_made(self) -> None:
        self.source("api", {"src/QOrder.java": QUERYDSL})
        self.draw()
        self.assertEqual(self.said(), {OWN: f"Table orders: {MARK}"})
        self.assertEqual(list(self.nodes("column")), ["column.code.api/모름/orders::rider_id"])

    def test_the_schema_is_kept_when_the_code_says_it(self) -> None:
        self.source("api", {"src/Order.java": ENTITY.replace('"orders"', '"orders", schema = "shop"')})
        self.draw()
        self.assertEqual(list(self.nodes("table")), ["table.code.api/shop/orders"])

    def test_no_table_from_a_class_name_or_a_statement(self) -> None:
        plain = ENTITY.replace('@Table(name = "orders")\n', "")
        sql = "class A { org.springframework.jdbc.core.JdbcTemplate t; void f() { t.update(\"UPDATE orders SET id = 1\"); } }\n"
        self.source("api", {"src/Order.java": plain, "src/Desk.java": CODE, "src/A.java": sql})
        before = self.rows().table("node")
        self.draw()
        self.assertEqual(self.rows().table("node"), before)

    def test_two_sources_have_two_tables(self) -> None:
        for name in ("api", "back"):
            self.source(name, {"src/Order.java": ENTITY})
        self.draw()
        self.assertEqual(sorted(self.nodes("table")), [OWN, "table.code.back/모름/orders"])

    def test_the_definition_takes_its_place(self) -> None:
        self.source("api", {"src/Order.java": ENTITY, "src/Desk.java": CODE})
        self.draw()
        self.source("db", {"V1__a.sql": "CREATE TABLE orders (id INT, rider_id INT);\n"}, {"ddl": {"schema": "shop", "dialect": "mysql"}})
        self.draw()
        self.assertEqual(self.nodes("table"), {"table.db/shop/orders": "orders"})
        self.assertEqual({k[2] for k in self.uses()}, {"table.db/shop/orders"})
        self.assertEqual(set(self.uses().values()), {"heuristic"})  # by the name alone: a review decides
        self.assertNotIn(MARK, json.dumps([dict(n) for n in self.rows().table("node")], ensure_ascii=False))

    def test_two_definitions_of_the_name_are_not_chosen_from(self) -> None:
        self.source("api", {"src/Order.java": ENTITY, "src/Desk.java": CODE})
        sql = "CREATE TABLE shop.orders (id INT);\nCREATE TABLE old.orders (id INT);\n"
        self.source("db", {"V1__a.sql": sql}, {"ddl": {"dialect": "mysql"}})
        self.draw()
        self.assertEqual(self.said()[OWN], f"Table orders: {MARK}; db/old, db/shop 중 어느 쪽인지 모름")
        self.assertEqual({k[2] for k in self.uses()}, {OWN})

    def test_a_class_that_is_gone_takes_its_table_along(self) -> None:
        self.source("api", {"src/Order.java": ENTITY, "src/Desk.java": CODE})
        self.source("back", {"src/Order.java": ENTITY})
        self.draw()
        shutil.rmtree(self.root / "api" / "src")
        commit(self.root / "api", {"README.md": "empty\n"})
        self.draw()
        self.assertEqual(list(self.nodes("table")), ["table.code.back/모름/orders"])


if __name__ == "__main__":
    unittest.main()

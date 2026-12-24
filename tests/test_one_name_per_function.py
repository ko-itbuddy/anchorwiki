"""One small project through every reader of Java: a function has the same name whoever finds it."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from kagkit.adapters.call_graph.sites import parse_code
from kagkit.adapters.codec.sqldump import SqlDumpCodec
from kagkit.domain.node_id import place_of
from kagkit.domain.qualified_name import named_twice
from kagkit.domain.writer_rules import attrs_of
from scripts import add_source, ddl, init
from scripts import map as map_cli
from tests.test_map_kb import run
from tests.test_map_write import commit, git
from tests.test_table_access import needs_parsers

ROOT = Path(__file__).resolve().parents[1]
JPA = "package shop;\nimport jakarta.persistence.*;\nimport org.springframework.data.jpa.repository.*;\nimport java.util.*;\n"
FILES = {
    "src/Order.java": JPA + '@lombok.Getter\n@Entity @Table(name = "orders")\nclass Order { @Id Long id; String state; }\n',
    "src/Found.java": JPA + "interface Found<T> {\n  List<T> findByState(final String state);\n}\n",
    "src/Orders.java": JPA + 'interface Orders extends JpaRepository<Order, Long>, Found<Order> {\n'
                             '  @Query("select o from Order o where o.id = ?1") Order one(@Deprecated Long id);\n'
                             '  @Query("select o from Order o where o.state = ?1") Order one(String state);\n}\n',
    "src/Desk.java": """package shop;
import java.util.*;
import org.springframework.amqp.rabbit.annotation.RabbitListener;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.web.bind.annotation.*;
@RestController
class Desk {
  private JdbcTemplate jdbc;
  private Orders orders;
  @GetMapping("/orders/{id}") Object show(@PathVariable Long id) { return orders.findById(id); }
  @GetMapping("/orders") Object show(Map<String, List<Long>> given) { return jdbc.queryForList("SELECT * FROM orders"); }
  @Scheduled(cron = "0 0 2 * * *") void close() { jdbc.update("DELETE FROM orders"); }
  @RabbitListener(queues = "paid") void paid(String... ids) { jdbc.update("UPDATE orders SET state = 'paid'"); }
  @RestController static class Drawer {
    private JdbcTemplate jdbc;
    @PostMapping("/drawer") void put(int [] [] cells, java.util.Date day) { jdbc.update("INSERT INTO orders (id) VALUES (1)"); }
  }
}
""",
    "src/OrderMapper.java": "package shop;\ninterface OrderMapper {\n  Object find(Long id);\n"
                            "  default Object find(String id) { return find(Long.valueOf(id)); }\n  int drop(Long id);\n  int drop(String state);\n}\n",
    "res/OrderMapper.xml": '<mapper namespace="shop.OrderMapper">\n  <select id="find">SELECT * FROM orders</select>\n'
                           '  <delete id="drop">DELETE FROM orders</delete>\n</mapper>\n',
}
BY_ALL = {"Desk.show(Long)", "Desk.show(Map)", "Desk.close()", "Desk.paid(String[])", "Desk.Drawer.put(int[][],Date)"}
BY_TABLES = {"Orders.one(Long)", "Orders.one(String)", "Found.findByState(String)", "OrderMapper.find(Long)"}


@needs_parsers
class OneName(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb = str(root / "kb")
        self.assertEqual(run(init.main, "--kb", self.kb, "--pack", str(ROOT / "packs" / "code-repo"))[0], 0)
        with (root / "kb" / "kb.toml").open("a", encoding="utf-8") as config:
            config.write('\n[fallback_ok]\napi = "test"\n')
        for name, files, settings in (("api", FILES, {}), ("db", {"V1.sql": "CREATE TABLE orders (id BIGINT, state VARCHAR(9));"}, {"ddl": {"dialect": "mysql"}})):
            (root / name).mkdir()
            git(root / name, "init", "-b", "main")
            commit(root / name, files)
            done = run(add_source.main, name, f"../{name}", "--kb", self.kb, "--kind", "code", "--branch", "main", "--settings", json.dumps(settings))
            self.assertEqual(done[0], 0, done)

    def functions(self) -> set[str]:
        self.stored = SqlDumpCodec("sqldump-4").read(str(Path(self.kb) / "dumps"))
        ids = [n["id"] for n in self.stored.table("node") if n["type"] == "function"]
        self.assertEqual(named_twice(ids), [])
        for source, path, name in (place_of(i)[1:] for i in ids):
            self.assertIn(name, {d.symbol.qualname for d in parse_code(path, FILES[path], "java").definitions}, source)
        return {i.partition("::")[2] for i in ids}

    def test_every_reader_gives_a_function_the_same_name(self) -> None:
        done = run(ddl.main, "--kb", self.kb)
        self.assertEqual(done[0], 0, done)
        self.assertEqual(self.functions(), BY_ALL | BY_TABLES)
        said = [attrs_of(n)["raw"] for n in self.stored.table("node") if n["type"] == "gap" and "drop" in str(attrs_of(n).get("raw"))]
        self.assertEqual(said, ["shop.OrderMapper.drop is the name of several methods: drop(Long), drop(String)"])
        done = run(map_cli.main, "--kb", self.kb, "--servers", "off")
        self.assertEqual(done[0], 0, done)
        self.assertEqual(self.functions(), BY_ALL | BY_TABLES)
        by_map = {e["dst" if e["rel"] == "routes" else "src"].partition("::")[2]
                  for e in self.stored.table("edge") if e["rel"] in ("routes", "runs_at", "consumes")}
        self.assertEqual(by_map, BY_ALL)


if __name__ == "__main__":
    unittest.main()

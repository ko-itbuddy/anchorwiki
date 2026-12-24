"""Which function uses which table: invented code, with traps that must not link."""

from __future__ import annotations

import importlib.util
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.domain.qualified_name import without_types  # noqa: E402
from kagkit.domain.db_schema import TableName  # noqa: E402
from kagkit.domain.table_access import CREATE, DELETE, READ, UPDATE, WRITE, Access, Spot, TableUse, Target, join  # noqa: E402
from tests.effort import must_end  # noqa: E402

HAS_PARSERS = all(importlib.util.find_spec(m) for m in ("sqlglot", "tree_sitter", "tree_sitter_java", "tree_sitter_php"))
needs_parsers = unittest.skipUnless(HAS_PARSERS, "needs the map and ddl extras (uv run --extra map --extra ddl)")
SPOT = Spot("a.java", "A.f", "function", (1, 3), 2, 2)


class TestJoin(unittest.TestCase):
    TABLES = (("one", "shop", "orders"), ("one", "old", "orders"), ("two", "shop", "orders"), ("one", "shop", "Item"))

    def join(self, name: str, targets: dict[str, Target], schema: str = "", base: str = "db:default"):
        use = TableUse([Access(SPOT, READ, TableName(schema, name), base)])
        links, gaps = join(use, targets, self.TABLES)
        return [link.table for link in links], [(g.reason, g.candidates) for g in gaps]

    def test_a_name_alone_never_links(self) -> None:
        self.assertEqual(self.join("orders", {}), ([], [("base-unbound", (("one", "old"), ("one", "shop"), ("two", "shop")))]))
        self.assertEqual(self.join("Item", {}), ([], [("base-unbound", (("one", "shop"),))]))
        other = {"db:report": Target(("one",), "shop", True, True)}
        self.assertEqual(self.join("orders", other)[0], [])

    def test_the_binding_chooses_server_and_schema(self) -> None:
        bound = {"db:default": Target(("one",), "shop", True, True)}
        self.assertEqual(self.join("orders", bound), ([("one", "shop", "orders")], []))
        self.assertEqual(self.join("orders", bound, "old"), ([("one", "old", "orders")], []))

    def test_no_such_table_shows_what_is_near(self) -> None:
        bound = {"db:default": Target(("one",), "shop", True, True)}
        self.assertEqual(self.join("item", bound), ([], [("no-table", (("one", "shop", "Item"),))]))
        partly = {"db:default": Target(("one",), "shop", True, False)}
        self.assertEqual(self.join("nothing", partly), ([], [("target-not-indexed", ())]))

    def test_a_binding_without_a_schema_does_not_pick_one(self) -> None:
        bound = {"db:default": Target(("one",), "", True, True)}
        found = [("base-ambiguous", (("one", "shop", "Item"),))]
        self.assertEqual(self.join("Item", bound), ([], found))


@needs_parsers
class TestSql(unittest.TestCase):
    def uses(self, sql: str) -> tuple[set[tuple[str, str]], bool]:
        from kagkit.adapters.table_access.sql import read_sql

        found = read_sql(sql)
        return {(rel, f"{t.schema}.{t.name}".strip(".")) for rel, t, _ in found.uses}, bool(found.unsure)

    def test_reads_and_writes(self) -> None:
        for sql, reads, done in (
            ("SELECT * FROM a JOIN d.b ON a.id = b.id WHERE x IN (SELECT id FROM c)", "a d.b c", ""),
            ("WITH q AS (SELECT * FROM a) SELECT * FROM q", "a", ""),
            ("SELECT EXTRACT(YEAR FROM created) FROM a FOR UPDATE", "a", ""),
            ("INSERT INTO a SELECT * FROM b ON DUPLICATE KEY UPDATE x = 1", "b", "creates updates"),
            ("REPLACE INTO a (x) VALUES (?)", "", "creates updates deletes"),
            ("UPDATE a SET x = (SELECT max(y) FROM b)", "b", "updates"),
            ("UPDATE a p JOIN b ON p.id = b.id SET p.x = b.x", "b", "updates"),
            ("DELETE a FROM a JOIN b ON a.id = b.id", "b", "deletes"),
            ("DELETE FROM a WHERE id = :id", "", "deletes"),
            ("TRUNCATE TABLE a", "", "deletes"),
            ("SELECT * FROM a WHERE id = anc_hole_0", "a", ""),
        ):
            with self.subTest(sql):
                wanted = {(READ, n) for n in reads.split()} | {(rel, "a") for rel in done.split()}
                self.assertEqual(self.uses(sql), (wanted, False))

    def test_a_change_inside_with_is_a_write(self) -> None:
        for sql, wanted in {
            "WITH x AS (DELETE FROM item RETURNING *) INSERT INTO item_log SELECT * FROM x": {("deletes", "item"), ("creates", "item_log")},
            "WITH x AS (DELETE FROM item USING old WHERE item.id = old.id RETURNING *) SELECT * FROM x": {("deletes", "item"), ("reads", "old")},
            "WITH x AS (UPDATE item SET n = 1 RETURNING *) SELECT * FROM x JOIN shelf ON true": {("updates", "item"), ("reads", "shelf")},
            "WITH x AS (INSERT INTO item (a) SELECT a FROM box RETURNING *) SELECT * FROM x": {("creates", "item"), ("reads", "box")},
            "WITH x AS (SELECT * FROM price) INSERT INTO item SELECT * FROM x": {("creates", "item"), ("reads", "price")},
        }.items():
            with self.subTest(sql):
                self.assertEqual(self.uses(sql), (wanted, False))

    def test_merge_writes_one_table_and_reads_the_other(self) -> None:
        for sql, wanted in {
            "MERGE INTO item USING price ON item.id = price.id WHEN MATCHED THEN UPDATE SET a = 1": {("updates", "item"), ("reads", "price")},
            "MERGE INTO item t USING (SELECT * FROM box JOIN shelf ON box.i = shelf.i) s ON t.id = s.id WHEN MATCHED THEN DELETE":
                {("deletes", "item"), ("reads", "box"), ("reads", "shelf")},
        }.items():
            with self.subTest(sql):
                self.assertEqual(self.uses(sql), (wanted, False))

    def test_select_into_writes_a_table_unless_it_names_none(self) -> None:
        for sql, wanted in {
            "SELECT * INTO backup FROM item": {("creates", "backup"), ("reads", "item")},
            "SELECT * INTO TEMP TABLE s.backup FROM item": {("creates", "s.backup"), ("reads", "item")},
            "WITH x AS (SELECT * FROM item) SELECT * INTO backup FROM x": {("creates", "backup"), ("reads", "item")},
            "SELECT a INTO @x FROM item": {("reads", "item")}, "SELECT a, b INTO @x, @y FROM item": {("reads", "item")},
            "SELECT a FROM item INTO @x": {("reads", "item")}, "SELECT a FROM item INTO OUTFILE '/tmp/a'": {("reads", "item")},
            "SELECT a INTO DUMPFILE '/tmp/a' FROM item": {("reads", "item")},
        }.items():
            with self.subTest(sql):
                self.assertEqual(self.uses(sql), (wanted, False))

    def test_the_missing_table_has_its_own_direction(self) -> None:
        from kagkit.adapters.table_access.sql import read_sql

        for sql, uses, missing in (
            ("INSERT INTO a SELECT * FROM anc_hole_1", {("creates", "a")}, "reads"), ("INSERT INTO a SELECT * FROM anc_hole_1 WHERE i = 1", {("creates", "a")}, "reads"),
            ("UPDATE a SET x = b.x FROM anc_hole_1 b WHERE a.i = b.i", {("updates", "a")}, "reads"), ("INSERT INTO a anc_hole_1", {("creates", "a"), ("writes", "a")}, "reads"),
            ("INSERT INTO anc_hole_1 SELECT * FROM b", {("reads", "b")}, "writes"), ("DELETE FROM anc_hole_1", set(), "writes"),
            ("UPDATE anc_hole_1 SET x = 1", set(), "writes"), ("INSERT INTO anc_hole_1 SELECT * FROM anc_hole_2", set(), "reads or writes"),
            ("DELETE FROM a WHERE i = 1 anc_hole_1", {("deletes", "a")}, "reads"), ("SELECT * FROM a JOIN anc_hole_1", {("reads", "a")}, "reads"),
            ("SELECT * INTO anc_hole_1 FROM a", {("reads", "a")}, "writes"), ("anc_hole_1 anc_hole_2", set(), "reads or writes"),
        ):
            with self.subTest(sql):
                found = read_sql(sql)
                self.assertTrue(found.unsure)
                self.assertEqual({(rel, t.name) for rel, t, _ in found.uses}, uses)
                self.assertEqual(found.open_rel(sql), missing)

    def test_delete_using_names_its_target_once(self) -> None:
        for sql in ("DELETE FROM a USING a JOIN b ON a.i = b.i", "DELETE FROM x USING a AS x JOIN b ON x.i = b.i", "DELETE FROM a USING b WHERE a.i = b.i",
                    "DELETE FROM a USING a, b WHERE a.i = b.i"):
            with self.subTest(sql):
                self.assertEqual(self.uses(sql), ({("deletes", "a"), ("reads", "b")}, False))

    def test_the_text_says_what_is_done_or_nobody_does(self) -> None:
        from kagkit.adapters.table_access.sql import rel_of

        for sql, wanted in {
            "SELECT 1": "reads", "(SELECT 1)": "reads", "WITH x AS (SELECT 1) SELECT * FROM x": "reads", "DELETE FROM a": "writes",
            "MERGE INTO a USING b": "writes", "WITH x AS (DELETE FROM a) SELECT 1": "reads or writes", "CALL move(1)": "reads or writes",
            "anc_hole_1 FROM a": "reads or writes", "": "reads or writes", "SELECT * INTO b FROM a": "reads or writes",
            "WITH x AS (SELECT 1) SELECT * INTO b FROM x": "reads or writes", "SELECT a INTO @x FROM b": "reads",
            "SELECT a FROM b INTO OUTFILE 'c'": "reads", "WITH x AS (SELECT 1) SELECT 1 FROM x FOR UPDATE": "reads",
        }.items():
            with self.subTest(sql):
                self.assertEqual(rel_of(sql), wanted)
        self.assertEqual([rel_of(s, "writes") for s in ("anc_hole_1", "WITH x AS (DELETE FROM a) SELECT 1", "SELECT 1")], ["writes", "writes", "reads"])

    def test_unsure_statements_say_so(self) -> None:
        for sql, certain in (
            ("SELECT * FROM anc_hole_0 WHERE id = 1", set()),
            ("SELECT * FROM order_anc_hole_0", set()),
            ("SELECT * FROM a anc_hole_0", {(READ, "a")}),
            ("UPDATE a JOIN b ON a.id = b.id SET x = 1", {(READ, "a"), (READ, "b")}),
            ("WITH a AS (SELECT * FROM a) SELECT * FROM a", set()),
            ("CALL refresh(1)", set()),
            ("Update the record", set()),
            ("Delete orders", set()),
            ("not sql at all (", set()),
            ("SELECT * FROM a WHERE name = '", set()),
        ):
            with self.subTest(sql):
                self.assertEqual(self.uses(sql), (certain, True))

    def test_what_a_variable_part_may_hold(self) -> None:
        """A value is certain to name no table; anything else is not."""
        from kagkit.adapters.table_access.sql import holes_are_values

        for sql, wanted in {
            "SELECT * FROM a WHERE x = anc_hole_1": True, "SELECT * FROM a WHERE x IN (anc_hole_1, anc_hole_2)": True,
            "SELECT * FROM a ORDER BY anc_hole_1": True, "SELECT * FROM a WHERE x LIKE 'b anc_hole_1'": True,
            "SELECT * FROM a WHERE x = 1 anc_hole_1": False, "SELECT * FROM a WHERE x = b_anc_hole_1": False,
        }.items():
            with self.subTest(sql):
                self.assertIs(holes_are_values(sql), wanted)

    def test_which_text_is_taken_for_sql(self) -> None:
        from kagkit.adapters.table_access.sql import looks_like_sql

        for text in ("select a from b", "/* all */ SELECT a FROM b", "INSERT IGNORE INTO a VALUES (1)", "replace into a values (1)", "UPDATE a SET b = '",
                     "with x as (select 1) select 2", "TRUNCATE TABLE a", "MERGE INTO a USING b ON a.i = b.i"):
            self.assertTrue(looks_like_sql(text), text)
        for text in ("", "select one", "Update the record", "a select from b", "delete it from there", "'select a from b'"):
            self.assertFalse(looks_like_sql(text), text)


@needs_parsers
class TestSqlAfterAComment(unittest.TestCase):
    def test_each_language_finds_the_table(self) -> None:
        from kagkit.adapters.table_access.java import JavaTableReader
        from kagkit.adapters.table_access.php import PhpTableReader
        from kagkit.adapters.table_access.python import PythonTableReader
        from kagkit.adapters.table_access.typescript import TypeScriptTableReader

        programs = {
            "a.py": (PythonTableReader, "def f(db):\n    db.execute(%s)\n"),
            "A.java": (JavaTableReader, "import org.springframework.jdbc.core.JdbcTemplate;\nclass A { JdbcTemplate jdbc; void f() { jdbc.update(%s); } }\n"),
            "a.php": (PhpTableReader, "<?php\nuse Illuminate\\Support\\Facades\\DB;\nfunction f() { DB::delete(%s); }\n"),
            "a.ts": (TypeScriptTableReader, 'import mysql from "mysql2/promise";\nconst db = mysql.createPool({});\nexport async function f() { await db.query(%s); }\n'),
        }
        written = [(name, sql) for name in programs for sql in (r'"/* clean-up */ DELETE FROM item"', r'"-- clean-up\nDELETE FROM item"', r'"DELETE\nFROM item"')]
        written += [("a.php", "<<<SQL\n-- clean-up\nDELETE FROM item\nSQL\n"), ("a.php", "<<<'SQL'\n-- clean-up\nDELETE FROM item\nSQL\n"),
                    ("a.php", "<<<SQL\n    /* clean-up */\n    DELETE\n    FROM item\n    SQL\n"), ("a.ts", "`-- clean-up\\nDELETE FROM item`")]
        for name, sql in written:
            with self.subTest(f"{name} {sql}"):
                reader, program = programs[name]
                found = reader().read({name: program % sql})
                self.assertEqual([(a.rel, a.table.name) for a in found.accesses], [(DELETE, "item")])

    def test_a_statement_that_no_known_call_runs_is_told_although_a_comment_leads_it(self) -> None:
        from kagkit.adapters.table_access.php import PhpTableReader

        for sql in (r'"-- clean-up\nDELETE FROM item"', "<<<SQL\n-- clean-up\nDELETE FROM item\nSQL\n"):
            with self.subTest(sql):
                found = PhpTableReader().read({"a.php": f"<?php\nfunction f($pool) {{ $pool->send({sql}); }}\n"})
                self.assertEqual([u.raw for u in found.unsure], ["SQL text that no known call runs"])

    def test_a_long_run_of_comment_signs_ends_at_once(self) -> None:
        from kagkit.adapters.table_access.sql import looks_like_sql

        for text in ("/*" * 500_000, "--" * 500_000, "-- x\n" * 200_000, "/**/" * 250_000 + "delete from item"):
            with must_end(f"comment signs, {text[:8]!r}"):
                looks_like_sql(text)


@needs_parsers
class TestJpql(unittest.TestCase):
    def test_what_a_query_does_to_which_entity(self) -> None:
        from kagkit.adapters.table_access.jpql import read_jpql

        for query, rel, names in (
            ("select o from Order o join fetch o.items i where i.x = ?1", "reads", "Order o.items"),
            ("from Order", "reads", "Order"),
            ("select new shop.Row(o.a, count(i)) from Order o, Item i", "reads", "Order Item"),
            ("select o from Order o, in (o.items) i", "reads", "Order o.items"),
            ("select o from Order o join treat(o.items as Special) i", "reads", "Order o.items"),
            ("select o as a, i as b from shop.Order o cross join Item i", "reads", "shop.Order Item"),
            ("select o from Order o where :t member of o.tags and function('f', o.d) > {d '2020-01-01'}", "reads", "Order"),
            ("select o from Order o where o.x like %:q% or o.y like ?1%", "reads", "Order"),
            ("select o from Order o where exists (select 1 from Item i where i.of = o)", "reads", "Order Item"),
            ("delete Order o where o.id = 1", "deletes", "Order"),
            ("update Order o set o.state = shop.State.OPEN where o.id in (select i.id from Item i)", "updates", "Order Item"),
            ("insert into Order (id) select i.id from Item i", "creates", "Order Item"),
        ):
            with self.subTest(query):
                found = read_jpql(query)
                self.assertEqual((found.rel, " ".join(found.names), found.open_part), (rel, names, False))
        self.assertTrue(read_jpql("insert into Order (id) values (1) on conflict (id) do update set x = 3").also_updates)
        self.assertFalse(read_jpql("insert into Order (id) values (1) on conflict (id) do nothing").also_updates)

    def test_what_cannot_be_read_names_nothing(self) -> None:
        from kagkit.adapters.table_access.jpql import read_jpql

        for query, rel in (("select from from where", "reads"), ("update Order o set (", "updates"), ("select o from Order o where o.x = '", "reads"),
                           ("anc_hole_1 from Order", "reads or writes"), ("", "reads or writes"), ("(" * 5000, "reads or writes")):
            with self.subTest(query[:40]):
                found = read_jpql(query)
                self.assertEqual((found.rel, found.names), (rel, ()))


HEAD = "package shop.order;\nimport jakarta.persistence.*;\nimport org.springframework.data.jpa.repository.*;\n"
ENTITY = HEAD + '@Entity @Table(name = "orders")\npublic class Order { @Id Long id; }\n'
REPOSITORY = HEAD + """public interface OrderRepository extends JpaRepository<Order, Long> {
  List<Order> findByState(String state);
  @Modifying @Query("update Order o set o.state = :s") int close(String s);
  @Query(value = "select * from orders o join order_item i on i.order_id = o.id", nativeQuery = true) List<Object> raw();
  @Query("select o from Order o join o.items i") List<Order> joined();
  List<Order> somethingElse();
}
"""


@needs_parsers
class TestJava(unittest.TestCase):
    def read(self, **files: str) -> TableUse:
        from kagkit.adapters.table_access.java import JavaTableReader

        return JavaTableReader().read({n.replace("__", "/") + (".xml" if t.lstrip().startswith("<") else ".java"): t for n, t in files.items()})

    def found(self, use: TableUse) -> set[tuple[str, str, str]]:
        return {(without_types(a.spot.qualname), a.rel, f"{a.table.schema}.{a.table.name}".strip(".")) for a in use.accesses}

    def unsure(self, use: TableUse) -> set[tuple[str, str]]:
        return {(without_types(u.spot.qualname), u.raw) for u in use.unsure}

    def test_where_the_table_is_unknown_the_direction_is_no_guess(self) -> None:
        head = "import org.springframework.data.jpa.repository.query.Procedure;\n"
        use = self.read(Order=ENTITY, OrderRepository=HEAD + head + """interface OrderRepository extends JpaRepository<Order, Long> {
  @Modifying @Query(value = Sqls.X, nativeQuery = true) void changed();
  @Query(value = Sqls.X, nativeQuery = true) List<Order> asked();
  @Procedure("move") void moved();
  void whatever();
}
""")
        self.assertEqual({without_types(u.spot.qualname).rpartition(".")[2]: u.rel for u in use.unsure}, {
            "changed": "writes", "asked": "reads", "moved": "reads or writes", "whatever": "reads or writes"})
        fields = "private final org.springframework.jdbc.core.JdbcTemplate jdbc; private final jakarta.persistence.EntityManager em;"
        for body, wanted in {
            "jdbc.queryForList(given.sql())": "reads", "jdbc.update(given.sql())": "writes", "jdbc.execute(given.sql())": "reads or writes",
            "em.createNativeQuery(given.sql())": "reads or writes", 'em.createQuery("update Order o set o.x = 1 " + given.sql())': "reads",
            'em.createQuery("delete from " + given.sql())': "writes", 'jdbc.update("INSERT INTO a SELECT * FROM " + given.sql())': "reads", 'em.createNamedQuery("x")': "reads or writes",
        }.items():
            with self.subTest(body):
                self.assertEqual([u.rel for u in self.service(body + ";", fields).unsure if without_types(u.spot.qualname).startswith("Service")], [wanted])

    def service(self, body: str, fields: str = "private final OrderRepository orders;") -> TableUse:
        code = HEAD + f"class Service {{\n  {fields}\n  void run(Long id, Order given) {{\n    {body}\n  }}\n}}\n"
        return self.read(Order=ENTITY, OrderRepository=REPOSITORY, Service=code)

    def of_service(self, use: TableUse) -> tuple[set[tuple[str, str]], int]:
        return (
            {(r, t) for q, r, t in self.found(use) if q.startswith("Service")},
            len({u for u in self.unsure(use) if u[0].startswith("Service")}),
        )

    def test_repository_methods(self) -> None:
        use = self.read(Order=ENTITY, OrderRepository=REPOSITORY)
        self.assertEqual(self.found(use), {
            ("OrderRepository.findByState", READ, "orders"),
            ("OrderRepository.close", UPDATE, "orders"),
            ("OrderRepository.raw", READ, "orders"),
            ("OrderRepository.raw", READ, "order_item"),
            ("OrderRepository.joined", READ, "orders"),
        })
        self.assertEqual({q for q, _ in self.unsure(use)}, {"OrderRepository.joined", "OrderRepository.somethingElse"})

    def test_calls_on_a_repository(self) -> None:
        for body, wanted, unsure in (
            ("orders.save(given);", {(WRITE, "orders")}, 0),
            ("this.orders.findById(id);", {(READ, "orders")}, 0),
            ("orders.findByState(null);", set(), 0),  # its own row says what it reads
            ("OrderRepository orders = other(); orders.findAll();", {(READ, "orders")}, 0),
            ("Cache orders = other(); orders.save(given);", set(), 1),  # the local name hides the field
            ("var orders = other(); orders.save(given);", set(), 1),
            ("ids.forEach(orders::deleteById);", set(), 1),
            ("given.save();", set(), 0),
        ):
            with self.subTest(body):
                self.assertEqual(self.of_service(self.service(body)), (wanted, unsure))

    def test_a_type_with_the_same_name_is_not_the_repository(self) -> None:
        other = "package shop.audit;\npublic class OrderRepository { public void save(Object o) {} }\n"
        code = "package shop.audit;\nclass Log { OrderRepository orders; void run() { orders.save(1); } }\n"
        use = self.read(Order=ENTITY, OrderRepository=REPOSITORY, audit__OrderRepository=other, Log=code)
        self.assertFalse([x for x in self.found(use) | self.unsure(use) if x[0].startswith("Log")])

    def test_an_entity_without_a_table_name_is_unsure(self) -> None:
        use = self.read(Order=ENTITY.replace('@Table(name = "orders")', ""), OrderRepository=REPOSITORY)
        self.assertEqual(self.found(use), {("OrderRepository.raw", READ, "orders"), ("OrderRepository.raw", READ, "order_item")})
        self.assertIn(("OrderRepository.findByState", "Order names no table; without Spring Boot its naming rule is not known"), self.unsure(use))

    BOOT = "package shop;\nimport org.springframework.boot.autoconfigure.SpringBootApplication;\n@SpringBootApplication class App {}\n"

    def with_naming(self, entity: str, settings: str = "", *, boot: bool = True, code: str = "") -> tuple[set[str], set[str]]:
        from kagkit.adapters.table_access.java import JavaTableReader

        files = {"Order.java": ENTITY.replace('@Table(name = "orders")\npublic class Order', entity), "R.java": HEAD + (
            "interface R extends JpaRepository<OrderLine, Long> { OrderLine findByState(String s); }"), "application.yml": settings}
        use = JavaTableReader().read(files | ({"App.java": self.BOOT} if boot else {}) | ({"X.java": code} if code else {}))
        return {a.table.name for a in use.accesses}, {u.raw for u in use.unsure}

    def test_the_default_name_of_spring_boot(self) -> None:
        self.assertEqual(self.with_naming("class OrderLine")[0], {"order_line"})
        self.assertEqual(self.with_naming('@Table(name = "ORDERS") class OrderLine')[0], {"orders"})
        as_written = "spring:\n  jpa:\n    hibernate:\n      naming:\n        physical-strategy: org.hibernate.boot.model.naming.PhysicalNamingStrategyStandardImpl\n"
        self.assertEqual(self.with_naming("class OrderLine", as_written)[0], {"OrderLine"})
        self.assertEqual(self.with_naming("class OrderLine", "spring.jackson.property-naming-strategy: SNAKE_CASE")[0], {"order_line"})

    def test_a_default_name_that_something_overrides_stays_unsure(self) -> None:
        for more in (
            {"boot": False}, {"settings": "naming:\n  physical-strategy: shop.OurStrategy"},
            {"code": "class X { LocalContainerEntityManagerFactoryBean b() { return null; } }"},
            {"code": "class X implements PhysicalNamingStrategy {}"},
        ):
            with self.subTest(more):
                found, unsure = self.with_naming("class OrderLine", **more)
                self.assertEqual((found, len(unsure)), (set(), 1))

    def test_what_decides_names_is_code_or_a_setting(self) -> None:
        kept = "org.hibernate.boot.model.naming.PhysicalNamingStrategyStandardImpl"
        for more, found in (
            ({"code": "// implements PhysicalNamingStrategy\nclass X {}"}, {"order_line"}),
            ({"settings": f"# naming-strategy: shop.Ours\nspring.jpa.hibernate.naming.physical-strategy: {kept}"}, {"OrderLine"}),
            ({"settings": "naming:\n  physical-strategy: ${STRATEGY}"}, set()),
            ({"settings": "naming:\n  physical-strategy: [unclosed"}, set()),
            ({"code": 'class X { String k = "hibernate.physical_naming_strategy"; }'}, set()),
        ):
            with self.subTest(more):
                self.assertEqual(self.with_naming("class OrderLine", **more)[0], found)

    def test_a_place_of_table_use_is_counted_where_it_is_code(self) -> None:
        from kagkit.adapters.table_access.java import JavaTableReader

        source = 'import a.EntityManager;\n// extends JpaRepository\nclass K { String s = "@Select(x)"; EntityManager em; }\n' \
                 'interface R extends Other, JpaRepository<K, Long> {}\n'
        self.assertEqual(JavaTableReader().count_sites({"K.java": source}), 2)

    def test_a_default_name_cites_its_class(self) -> None:
        use = self.read(Order=ENTITY, OrderRepository=REPOSITORY)
        named = {a.named for a in use.accesses if without_types(a.spot.qualname).endswith("findByState")}
        self.assertEqual({(n.file, n.line, n.by_default) for n in named}, {("Order.java", 4, "")})

    def test_joins_through_a_mapping(self) -> None:
        order = HEAD + """@Entity @Table(name = "orders") class Order {
  @OneToMany(mappedBy = "order") Set<Item> items;
  @ManyToMany @JoinTable(name = "order_tag") Set<Tag> tags;
  @ManyToMany Set<Tag> others;
  String note;
}
"""
        def entity(name: str) -> str:
            return HEAD + f'@Entity @Table(name = "{name.lower()}s") class {name} {{}}\n'

        def query(text: str) -> tuple[set[str], int]:
            code = HEAD + f'interface R extends JpaRepository<Order, Long> {{ @Query("{text}") Object q(); }}'
            use = self.read(Order=order, Item=entity("Item"), Tag=entity("Tag"), R=code)
            return {a.table.name for a in use.accesses}, len(use.unsure)

        self.assertEqual(query("select o from Order o left join fetch o.items i where i.x = 1"), ({"orders", "items"}, 0))
        self.assertEqual(query("select o from Order o join o.tags"), ({"orders", "tags", "order_tag"}, 0))
        self.assertEqual(query("select o from Order o join o.others"), ({"orders", "tags"}, 1))
        self.assertEqual(query("select o from Order o join o.nothing"), ({"orders"}, 1))

    def test_methods_that_spring_data_inherits(self) -> None:
        port = HEAD + "public interface Orders { void save(Order o); Order findById(Long id); void remove(Order o); }\n"
        repo = HEAD + "interface SpringOrders extends Orders, Repository<Order, Long> {}\n"
        repo = repo.replace("import org.springframework.data.jpa", "import org.springframework.data.repository.Repository;\nimport org.springframework.data.jpa")
        own = HEAD + "class SpringOrdersImpl { void remove(Order o) {} }\n"
        use = self.read(Order=ENTITY, Orders=port, SpringOrders=repo, SpringOrdersImpl=own)
        self.assertEqual(self.found(use), {("Orders.save", WRITE, "orders"), ("Orders.findById", READ, "orders")})
        self.assertEqual(self.unsure(use), set())

    def test_two_connections_need_their_package(self) -> None:
        def config(name: str, package: str) -> str:
            return HEAD.replace("jpa.repository.*", "jpa.repository.config.*") + (
                f'@EnableJpaRepositories(basePackages = "{package}") class {name} {{}}\n')

        use = self.read(
            Order=ENTITY, OrderRepository=REPOSITORY, Main=config("Main", "shop.order"), Report=config("Report", "shop.report"))
        self.assertEqual({a.base for a in use.accesses}, {"db:Main"})
        use = self.read(
            Order=ENTITY, OrderRepository=REPOSITORY, Main=config("Main", "shop.a"), Report=config("Report", "shop.b"))
        self.assertEqual(use.accesses, [])

    def test_an_entity_belongs_to_the_connection_that_scans_its_package(self) -> None:
        def entity(package: str) -> str:
            return (f"package shop.{package};\nimport jakarta.persistence.*;\n"
                    f'@Entity @Table(name = "status")\npublic class {package.capitalize()}Status {{ @Id Long id; }}\n')

        def config(name: str, scan: str, ref: str = "") -> str:
            return ("package shop.config;\nimport org.springframework.data.jpa.repository.config.EnableJpaRepositories;\n"
                    f'@EnableJpaRepositories(basePackages = "shop.{name.lower()}"{ref})\nclass {name}Db {{\n'
                    f"  Object {name.lower()}Emf(Builder builder, DataSource source) {{ {scan} }}\n}}\n")

        code = """package shop.app;
import com.querydsl.jpa.impl.JPAQueryFactory;
import jakarta.persistence.EntityManager;
import shop.order.*;
import shop.member.*;
import shop.other.*;
class Desk {
  private EntityManager em;
  private JPAQueryFactory queryFactory;
  void a(Long id) { em.find(OrderStatus.class, id); }
  void b(MemberStatus given) { em.persist(given); }
  void c() { queryFactory.selectFrom(QMemberStatus.memberStatus).fetch(); }
  void d(Long id) { em.find(OtherStatus.class, id); }
}
"""
        order = config("Order", 'return builder.dataSource(source).packages("shop.order").build();')
        wanted = {("Desk.a", READ, "db:OrderDb"), ("Desk.b", CREATE, "db:MemberDb"), ("Desk.c", READ, "db:MemberDb")}
        for scan, ref, found in (
            ('factory.setPackagesToScan("shop.member");', "", wanted),
            ('factory.setPackagesToScan(new String[] {"shop.member"});', ', entityManagerFactoryRef = "memberEmf"', wanted),
            ("return builder.packages(shop.member.MemberStatus.class).build();", "", wanted),
            ("factory.setPackagesToScan(settings.packages());", "", set()),
            ("return null;", "", set()),
        ):
            with self.subTest(scan):
                use = self.read(Desk=code, OrderDb=order, MemberDb=config("Member", scan, ref),
                                O=entity("order"), M=entity("member"), X=entity("other"))
                self.assertEqual({(without_types(a.spot.qualname), a.rel, a.base) for a in use.accesses}, found)
                self.assertIn(("Desk.d", "one of several connections"), self.unsure(use))

    def test_sql_text(self) -> None:
        jdbc = "private org.springframework.jdbc.core.JdbcTemplate jdbc; private Printer log; static final String ALL = \"SELECT * FROM a\";"
        for body, wanted, unsure in (
            ('jdbc.query("SELECT * FROM a JOIN b ON 1=1", x);', {(READ, "a"), (READ, "b")}, 0),
            ('jdbc.update("DELETE FROM a WHERE id = " + id);', {(DELETE, "a")}, 0),
            ('String q = "INSERT INTO a " + "VALUES (?)"; jdbc.update(q, id);', {(CREATE, "a")}, 0),
            ("jdbc.query(ALL, x);", {(READ, "a")}, 0),
            ('jdbc.query("SELECT * FROM " + name(id));', set(), 1),
            ('jdbc.query("SELECT * FROM order_" + id);', set(), 1),
            ('String q = "SELECT * FROM a"; q = other(); jdbc.query(q);', set(), 2),
            ('log.print("DELETE FROM a WHERE id = 1");', set(), 1),
            ('log.print("select an option");', set(), 0),
            ("jdbc.query(build(id));", set(), 1),
            ('jdbc.query("SELECT * FROM a WHERE x = 1 " + more);', {(READ, "a")}, 1),
            ("new Object() { void in() { Service.this.jdbc.query(ALL); } };", {(READ, "a")}, 0),
        ):
            with self.subTest(body):
                use = self.service(body, jdbc if "ALL" in body else jdbc.partition("static")[0])
                self.assertEqual(self.of_service(use), (wanted, unsure))

    def test_entity_manager(self) -> None:
        for body, wanted, unsure in (
            ("em.find(Order.class, id);", {(READ, "orders")}, 0),
            ("em.persist(given);", {(CREATE, "orders")}, 0),
            ('em.createQuery("select o from Order o where o.id = 1");', {(READ, "orders")}, 0),
            ('em.createQuery("select o from Missing o");', set(), 1),
            ('em.createNativeQuery("DELETE FROM a");', {(DELETE, "a")}, 0),
            ("em.persist(build());", set(), 1),
            ("em.remove(em.contains(given) ? given : em.merge(given));", {(DELETE, "orders"), (WRITE, "orders")}, 0),
            ('em.createQuery("DELETE FROM Order o WHERE id=" + id);', {(DELETE, "orders")}, 0),
            ('em.createQuery("DELETE FROM " + id);', set(), 1),
        ):
            with self.subTest(body):
                self.assertEqual(self.of_service(self.service(body, "EntityManager em;")), (wanted, unsure))

    def test_simple_jdbc_insert(self) -> None:
        fields = "private org.springframework.jdbc.core.simple.SimpleJdbcInsert add; Service(X d) { this.add = new SimpleJdbcInsert(d).withTableName(%s); }"
        self.assertEqual(self.of_service(self.service("add.execute(given);", fields % '"orders"')), ({(CREATE, "orders")}, 0))
        self.assertEqual(self.of_service(self.service("add.execute(given);", fields % "d.name()")), (set(), 1))

    MAPPER = "package shop.item;\npublic interface ItemMapper { Item find(long id); int save(Item i); int move(long id); Item any(String t); }\n"
    XML = """<?xml version="1.0"?>
<!DOCTYPE mapper PUBLIC "-//mybatis.org//DTD Mapper 3.0//EN" "http://mybatis.org/dtd/mybatis-3-mapper.dtd">
<mapper namespace="shop.item.ItemMapper">
  <sql id="from">FROM item i <if test="b">JOIN brand b ON b.id = i.brand_id</if></sql>
  <select id="find">SELECT * <include refid="from"/>
    <where><if test="id != null">AND i.id = #{id}</if>
      <choose><when test="x">AND i.id IN (SELECT id FROM hot)</when><otherwise>AND 1 = 1</otherwise></choose></where>
    <if test="a">ORDER BY i.id</if><if test="!a">ORDER BY i.name</if>
  </select>
  <insert id="save"><selectKey keyProperty="id">SELECT max(id) FROM item_seq</selectKey>
    INSERT INTO item <trim prefix="(" suffix=")" suffixOverrides=","><if test="n">name,</if></trim> VALUES
    <foreach collection="l" item="x" open="(" close=")" separator=",">#{x}</foreach></insert>
  <update id="move">UPDATE item <set><if test="a">a = #{a},</if></set> WHERE id = #{id}</update>
  <select id="any">SELECT * FROM ${table}</select>
  <delete id="nobody">DELETE FROM item</delete>
</mapper>
"""

    def test_methods_of_one_name_are_told_apart_by_their_parameters(self) -> None:
        use = self.read(
            Order=ENTITY, Base=HEAD + "interface Base { List<Order> findOld(Long id); List<Order> findNew(Long id); List<Order> findAny(Long id); }\n",
            OrderRepository=HEAD + """interface OrderRepository extends JpaRepository<Order, Long>, Base {
  default void deleteById(Long id, String why) {}
}
""", OrderRepositoryImpl="""class OrderRepositoryImpl {
  public java.util.List<Order> findOld(final Long id) { return null; }
  public java.util.List<Order> findNew(Long id, int most) { return null; }
  public java.util.List<Order> findAny(String id) { return null; }
}
""", Service=HEAD + "class Service {\n  private OrderRepository orders;\n  void a() { orders.deleteById(1L); }\n  void b() { orders.deleteById(1L, null); }\n}\n")
        self.assertEqual({(a.spot.qualname, a.rel) for a in use.accesses}, {("Base.findNew(Long)", READ), ("Service.a()", DELETE)})
        self.assertEqual({(u.spot.qualname, u.raw) for u in use.unsure},
                         {("Base.findAny(Long)", "whether OrderRepository has a method of its own instead is not certain")})

    def test_mapper_files(self) -> None:
        use = self.read(ItemMapper=self.MAPPER, mapper__Item=self.XML)
        self.assertEqual(self.found(use), {
            ("ItemMapper.find", READ, "item"), ("ItemMapper.find", READ, "brand"), ("ItemMapper.find", READ, "hot"),
            ("ItemMapper.save", READ, "item_seq"), ("ItemMapper.save", CREATE, "item"), ("ItemMapper.move", UPDATE, "item"),
        })
        self.assertEqual({q for q, _ in self.unsure(use)}, {"ItemMapper.any", ""})
        spot = next(a.spot for a in use.accesses if without_types(a.spot.qualname) == "ItemMapper.move")
        self.assertEqual((spot.file, spot.at_file, spot.line), ("ItemMapper.java", "mapper/Item.xml", 13))

    def test_mapper_annotations(self) -> None:
        code = """package shop.item;
import org.apache.ibatis.annotations.*;
interface M {
  @Select({"SELECT *", "FROM item"}) Item a();
  @Update("<script>UPDATE item <set><if test='x'>x = #{x}</if></set></script>") int b();
  @SelectProvider(type = P.class) Item c();
}
"""
        use = self.read(M=code)
        self.assertEqual(self.found(use), {("M.a", READ, "item"), ("M.b", UPDATE, "item")})
        self.assertEqual({q for q, _ in self.unsure(use)}, {"M.c"})

    def test_a_broken_file_is_reported(self) -> None:
        use = self.read(Bad="class {", Evil='<!DOCTYPE m [<!ENTITY a "b">]><mapper namespace="x">&a;</mapper>')
        self.assertEqual(set(use.unread), {"Bad.java", "Evil.xml"})


MODELS = """<?php
namespace App\\Models;
use Illuminate\\Database\\Eloquent\\Model;
class Order extends Model { protected $table = 'orders'; public static function open() { return static::where('open', 1)->get(); } }
class Report extends Model { protected $connection = 'warehouse'; protected $table = 'reports'; }
class Category extends Model { public function items() { return $this->hasMany(Item::class); } }
class Quiz extends Model {}
class Special extends Order {}
class Plain { protected $table = 'plain'; }
"""


@needs_parsers
class TestPhp(unittest.TestCase):
    def use(self, body: str, head: str = "") -> tuple[set[tuple[str, str, str]], list[str]]:
        from kagkit.adapters.table_access.php import PhpTableReader

        code = (
            "<?php\nnamespace App\\Http;\nuse App\\Models\\{Quiz, Order, Report, Category, Special, Plain};\n"
            f"use Illuminate\\Support\\Facades\\DB;\n{head}\nclass C {{ function run(Order $given, $id) {{ {body} }} }}\n"
        )
        use = PhpTableReader().read({"app/Models.php": MODELS.replace("\\\\", "\\"), "app/C.php": code})
        self.assertEqual(use.unread, {})
        mine = [a for a in use.accesses if without_types(a.spot.qualname) == "C.run"]
        self.open = [u.rel for u in use.unsure if without_types(u.spot.qualname) == "C.run"]
        return {(a.rel, a.table.name, a.base) for a in mine}, [u.raw for u in use.unsure if without_types(u.spot.qualname) == "C.run"]

    def test_where_the_table_is_unknown_the_direction_is_no_guess(self) -> None:
        for body, wanted in {
            "DB::table($id)->get();": "reads", "DB::table($id)->update([]);": "writes", "DB::table($id)->firstOrCreate([]);": "reads or writes",
            "return DB::table($id);": "reads or writes", "DB::select($id);": "reads", "DB::statement($id);": "reads or writes",
            "DB::connection($id)->table('a')->delete();": "writes", "DB::connection($id)->select('SELECT 1');": "reads",
        }.items():
            with self.subTest(body):
                self.use(body)
                self.assertEqual(self.open, [wanted])

    def test_certain_uses(self) -> None:
        main = "db:default"
        for body, wanted in (
            ("Order::where('id', $id)->first();", {(READ, "orders", main)}),
            ("Order::query()->where('id', $id)->update(['a' => 1]);", {(UPDATE, "orders", main)}),
            ("Order::updateOrCreate([], []);", {(READ, "orders", main), (CREATE, "orders", main), (UPDATE, "orders", main)}),
            ("Special::all();", {(READ, "orders", main)}),
            ("Report::find($id);", {(READ, "reports", "db:warehouse")}),
            ("(new Order)->newQuery()->get();", {(READ, "orders", main)}),
            ("$given->delete();", {(DELETE, "orders", main)}),
            ("$o = new Order; $o->save();", {(WRITE, "orders", main)}),
            ("DB::table('carts as c')->join('users', 'a', 'b')->get();", {(READ, "carts", main), (READ, "users", main)}),
            ("DB::connection('old')->table('carts')->insert([]);", {(CREATE, "carts", "db:old")}),
            ("DB::select('select * from carts where id = ?', [1]);", {(READ, "carts", main)}),
            ('DB::update("update carts set a = {$id} where b = 1");', {(UPDATE, "carts", main)}),
            ("$q = 'delete from carts'; DB::statement($q);", {(DELETE, "carts", main)}),
        ):
            with self.subTest(body):
                self.assertEqual(self.use(body), (wanted, []))

    def test_no_use_and_no_doubt(self) -> None:
        for body in ("Order::open();", "Order::factory()->create();", "Plain::all();", "$x = Order::class;", "$log->info('delete it from here');"):
            with self.subTest(body):
                self.assertEqual(self.use(body), (set(), []))

    def test_unsure_uses(self) -> None:
        for body in (
            "DB::table($id)->get();", "return Order::where('id', $id);", "$x = make(); $x->save();",
            "$q = 'select * from carts'; $q = $id; DB::select($q);", "$pdo->query('select * from carts');",
            'DB::select("select * from {$id}");', "DB::connection($id)->table('carts')->get();",
        ):
            with self.subTest(body):
                found, unsure = self.use(body)
                self.assertEqual(found, set())
                self.assertTrue(unsure)

    def shop(self, body: str, head: str = "", **config: str) -> tuple[set[tuple[str, str]], list[str]]:
        """Models without $table, with relations and a trait."""
        from kagkit.adapters.table_access.php import PhpTableReader

        models = """<?php
namespace App;
use Illuminate\\Database\\Eloquent\\Model;
trait Likes { public function likes() { return $this->belongsToMany(Post::class, 'likes'); } public function like($p) { $this->likes()->attach($p); } }
class User extends Model { use Likes; public function posts() { return $this->hasMany(Post::class); } }
class Post extends Model { public function tags() { return $this->belongsToMany(Tag::class); } public function parent() { return $this->morphTo(); } }
class Tag extends Model {}
class Moved extends Model { public function getTable() { return config('x'); } }
"""
        code = f"<?php\nnamespace App;\nuse Illuminate\\Database\\Eloquent\\Builder;\n{head}\nclass C {{ function run(Post $post, User $user, Builder $query, $any) {{ {body} }} }}\n"
        auth = "<?php return ['providers' => ['users' => ['model' => App\\User::class]]];"
        use = PhpTableReader().read({"app/M.php": models, "app/C.php": code, "config/auth.php": auth} | {f"config/{k}.php": v for k, v in config.items()})
        self.assertEqual(use.unread, {})
        self.trait = {(a.rel, a.table.name) for a in use.accesses if without_types(a.spot.qualname) == "Likes.like"}
        return {(a.rel, a.table.name) for a in use.accesses if without_types(a.spot.qualname) == "C.run"}, [u.raw for u in use.unsure if without_types(u.spot.qualname) == "C.run"]

    def test_default_names_and_relations(self) -> None:
        for body, wanted in (
            ("Post::all();", {(READ, "posts")}),
            ("$post->tags()->attach(1);", {(CREATE, "post_tag")}),
            ("$post->tags()->get();", {(READ, "tags"), (READ, "post_tag")}),
            ("$user->posts()->create([]);", {(CREATE, "posts")}),
            ("$u = auth()->user(); $p = $u->posts()->create([]); $p->tags()->sync([1]);", {(CREATE, "posts"), (CREATE, "post_tag"), (DELETE, "post_tag")}),
            ("User::find(1)->posts()->delete();", {(READ, "users"), (DELETE, "posts")}),
            ("$user->likes()->detach(1);", {(DELETE, "likes")}),
            ("$p = Post::where('a', 1)->first(); $p->tags()->pluck('id')->toArray();", {(READ, "posts"), (READ, "tags"), (READ, "post_tag")}),
            ("$post->tags->pluck('name');", {(READ, "tags"), (READ, "post_tag")}),
            ("$post->title; $any->tags;", set()),
            ("$user->like($post);", set()),  # its own row says what it writes
        ):
            with self.subTest(body):
                self.assertEqual(self.shop(body), (wanted, []))
        self.assertEqual(self.trait, {(CREATE, "likes")})

    def test_what_overrides_or_hides_the_name_is_unsure(self) -> None:
        prefix = "<?php return ['connections' => ['mysql' => ['prefix' => 'shop_']], 'redis' => ['prefix' => '']];"
        for body, config in (
            ("Moved::all();", {}), ("$any->posts()->create([]);", {}), ("$query->get();", {}), ("Post::all();", {"database": prefix}),
            ("DB::table('posts')->get();", {"database": prefix}), ("$post->tags()->attach(1);", {"database": prefix}),
        ):
            with self.subTest(body):
                found, unsure = self.shop(body, "use DB;", **config)
                self.assertEqual((found, len(unsure)), (set(), 1), unsure)
        no_prefix = "<?php return ['connections' => ['mysql' => ['prefix' => env('P', '')]], 'redis' => ['prefix' => 'r_']];"
        self.assertEqual(self.shop("Post::all();", database=no_prefix), ({(READ, "posts")}, []))

    def test_a_plural_with_exceptions_is_unsure(self) -> None:
        self.assertEqual(self.use("Quiz::all();"), (set(), ["Quiz has no $table; the plural of its name is not settled"]))

    def test_another_class_called_db_or_order(self) -> None:
        self.assertEqual(self.use("Db2::table('carts')->get(); Other::all();", "use Shop\\Order as Other; use Shop\\DB as Db2;"), (set(), []))


if __name__ == "__main__":
    unittest.main()

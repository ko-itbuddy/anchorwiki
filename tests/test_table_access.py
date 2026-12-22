"""Which function uses which table: invented code, with traps that must not link."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.domain.db_schema import TableName  # noqa: E402
from kagkit.domain.table_access import READ, WRITE, Access, Spot, TableUse, Target, join  # noqa: E402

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
        return {(rel, f"{t.schema}.{t.name}".strip(".")) for rel, t in found.uses}, bool(found.unsure)

    def test_reads_and_writes(self) -> None:
        for sql, reads, writes in (
            ("SELECT * FROM a JOIN d.b ON a.id = b.id WHERE x IN (SELECT id FROM c)", "a d.b c", ""),
            ("WITH q AS (SELECT * FROM a) SELECT * FROM q", "a", ""),
            ("SELECT EXTRACT(YEAR FROM created) FROM a FOR UPDATE", "a", ""),
            ("INSERT INTO a SELECT * FROM b ON DUPLICATE KEY UPDATE x = 1", "b", "a"),
            ("REPLACE INTO a (x) VALUES (?)", "", "a"),
            ("UPDATE a SET x = (SELECT max(y) FROM b)", "b", "a"),
            ("UPDATE a p JOIN b ON p.id = b.id SET p.x = b.x", "b", "a"),
            ("DELETE a FROM a JOIN b ON a.id = b.id", "b", "a"),
            ("DELETE FROM a WHERE id = :id", "", "a"),
            ("TRUNCATE TABLE a", "", "a"),
            ("SELECT * FROM a WHERE id = anc_hole_0", "a", ""),
        ):
            with self.subTest(sql):
                wanted = {(READ, n) for n in reads.split()} | {(WRITE, n) for n in writes.split()}
                self.assertEqual(self.uses(sql), (wanted, False))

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
        ):
            with self.subTest(sql):
                self.assertEqual(self.uses(sql), (certain, True))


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
        return {(a.spot.qualname, a.rel, f"{a.table.schema}.{a.table.name}".strip(".")) for a in use.accesses}

    def unsure(self, use: TableUse) -> set[tuple[str, str]]:
        return {(u.spot.qualname, u.raw) for u in use.unsure}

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
            ("OrderRepository.close", WRITE, "orders"),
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
        self.assertIn(("OrderRepository.findByState", "Order names no table"), self.unsure(use))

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

    def test_sql_text(self) -> None:
        jdbc = "private org.springframework.jdbc.core.JdbcTemplate jdbc; private Printer log; static final String ALL = \"SELECT * FROM a\";"
        for body, wanted, unsure in (
            ('jdbc.query("SELECT * FROM a JOIN b ON 1=1", x);', {(READ, "a"), (READ, "b")}, 0),
            ('jdbc.update("DELETE FROM a WHERE id = " + id);', {(WRITE, "a")}, 0),
            ('String q = "INSERT INTO a " + "VALUES (?)"; jdbc.update(q, id);', {(WRITE, "a")}, 0),
            ("jdbc.query(ALL, x);", {(READ, "a")}, 0),
            ('jdbc.query("SELECT * FROM " + name(id));', set(), 1),
            ('jdbc.query("SELECT * FROM order_" + id);', set(), 1),
            ('String q = "SELECT * FROM a"; q = other(); jdbc.query(q);', set(), 2),
            ('log.print("DELETE FROM a WHERE id = 1");', set(), 1),
            ('log.print("select an option");', set(), 0),
            ("jdbc.query(build(id));", set(), 1),
        ):
            with self.subTest(body):
                use = self.service(body, jdbc if "ALL" in body else jdbc.partition("static")[0])
                self.assertEqual(self.of_service(use), (wanted, unsure))

    def test_entity_manager(self) -> None:
        for body, wanted, unsure in (
            ("em.find(Order.class, id);", {(READ, "orders")}, 0),
            ("em.persist(given);", {(WRITE, "orders")}, 0),
            ('em.createQuery("select o from Order o where o.id = 1");', {(READ, "orders")}, 0),
            ('em.createQuery("select o from Missing o");', set(), 1),
            ('em.createNativeQuery("DELETE FROM a");', {(WRITE, "a")}, 0),
            ("em.persist(build());", set(), 1),
        ):
            with self.subTest(body):
                self.assertEqual(self.of_service(self.service(body, "EntityManager em;")), (wanted, unsure))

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

    def test_mapper_files(self) -> None:
        use = self.read(ItemMapper=self.MAPPER, mapper__Item=self.XML)
        self.assertEqual(self.found(use), {
            ("ItemMapper.find", READ, "item"), ("ItemMapper.find", READ, "brand"), ("ItemMapper.find", READ, "hot"),
            ("ItemMapper.save", READ, "item_seq"), ("ItemMapper.save", WRITE, "item"), ("ItemMapper.move", WRITE, "item"),
        })
        self.assertEqual({q for q, _ in self.unsure(use)}, {"ItemMapper.any", ""})
        spot = next(a.spot for a in use.accesses if a.spot.qualname == "ItemMapper.move")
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
        self.assertEqual(self.found(use), {("M.a", READ, "item"), ("M.b", WRITE, "item")})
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
class Special extends Order {}
class Plain { protected $table = 'plain'; }
"""


@needs_parsers
class TestPhp(unittest.TestCase):
    def use(self, body: str, head: str = "") -> tuple[set[tuple[str, str, str]], list[str]]:
        from kagkit.adapters.table_access.php import PhpTableReader

        code = (
            "<?php\nnamespace App\\Http;\nuse App\\Models\\{Order, Report, Category, Special, Plain};\n"
            f"use Illuminate\\Support\\Facades\\DB;\n{head}\nclass C {{ function run(Order $given, $id) {{ {body} }} }}\n"
        )
        use = PhpTableReader().read({"app/Models.php": MODELS.replace("\\\\", "\\"), "app/C.php": code})
        self.assertEqual(use.unread, {})
        mine = [a for a in use.accesses if a.spot.qualname == "C.run"]
        return {(a.rel, a.table.name, a.base) for a in mine}, [u.raw for u in use.unsure if u.spot.qualname == "C.run"]

    def test_certain_uses(self) -> None:
        main = "db:default"
        for body, wanted in (
            ("Order::where('id', $id)->first();", {(READ, "orders", main)}),
            ("Order::query()->where('id', $id)->update(['a' => 1]);", {(WRITE, "orders", main)}),
            ("Order::updateOrCreate([], []);", {(READ, "orders", main), (WRITE, "orders", main)}),
            ("Special::all();", {(READ, "orders", main)}),
            ("Report::find($id);", {(READ, "reports", "db:warehouse")}),
            ("(new Order)->newQuery()->get();", {(READ, "orders", main)}),
            ("$given->delete();", {(WRITE, "orders", main)}),
            ("$o = new Order; $o->save();", {(WRITE, "orders", main)}),
            ("DB::table('carts as c')->join('users', 'a', 'b')->get();", {(READ, "carts", main), (READ, "users", main)}),
            ("DB::connection('old')->table('carts')->insert([]);", {(WRITE, "carts", "db:old")}),
            ("DB::select('select * from carts where id = ?', [1]);", {(READ, "carts", main)}),
            ('DB::update("update carts set a = {$id} where b = 1");', {(WRITE, "carts", main)}),
            ("$q = 'delete from carts'; DB::statement($q);", {(WRITE, "carts", main)}),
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

    def test_the_conventional_name_is_only_a_hint(self) -> None:
        self.assertEqual(self.use("Category::all();"), (set(), ["Category has no $table; by convention categories"]))

    def test_another_class_called_db_or_order(self) -> None:
        self.assertEqual(self.use("Db2::table('carts')->get(); Other::all();", "use Shop\\Order as Other; use Shop\\DB as Db2;"), (set(), []))


if __name__ == "__main__":
    unittest.main()

"""Tables that Java code reads and writes through QueryDSL; every name is invented."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from gungye_wiki.domain.qualified_name import without_types  # noqa: E402
from gungye_wiki.domain.table_access import CREATE, DELETE, MARKS, READ, RESTORES, UNKNOWN_VALUE, UPDATE, WRITE, TableUse, apart  # noqa: E402
from test_table_access import needs_parsers  # noqa: E402

JPA = "package shop.domain;\nimport jakarta.persistence.*;\n"
ORDER = JPA + '@Entity @Table(name = "orders")\npublic class Order { @Id Long id; Long riderId; @ManyToOne Rider rider; @ManyToOne Parcel parcel; String state; }\n'
RIDER = JPA + '@Entity @Table(name = "rider")\npublic class Rider { @Id Long id; String name; }\n'
PARCEL = JPA + '@Entity @Table(name = "parcel")\npublic class Parcel { @Id Long id; }\n'
REFUND = JPA + '@Entity @Table(name = "refund")\npublic class Refund { @Id Long id; Long orderId; }\n'
ENTITIES = {"Order": ORDER, "Rider": RIDER, "Parcel": PARCEL, "Refund": REFUND}
IMPORTS = """package shop.app;
import com.querydsl.core.types.Projections;
import com.querydsl.core.types.dsl.BooleanExpression;
import com.querydsl.jpa.JPAExpressions;
import com.querydsl.jpa.impl.*;
import shop.domain.*;
import static com.querydsl.core.group.GroupBy.groupBy;
import static shop.domain.QOrder.order;
import static shop.domain.QRider.rider;
import static shop.domain.QParcel.parcel;
"""
FACTORY = "private final JPAQueryFactory queryFactory;"
SQL_CLASS = """package shop.sql;
public class QOrder extends com.querydsl.sql.RelationalPathBase<QOrder> {
  public static final QOrder order = new QOrder("orders");
  public QOrder(String variable) { super(QOrder.class, forVariable(variable), "null", "orders"); }
}
"""
SUPPORT = """package shop.app;
import com.querydsl.core.types.EntityPath;
import com.querydsl.jpa.impl.*;
import java.util.function.Function;
abstract class ShopQuerySupport %s{
  private JPAQueryFactory queryFactory;
  protected <T> JPAQuery<T> selectFrom(EntityPath<T> from) { return null; }
  protected <T> Page<T> applyPagination(Pageable pageable, Function<JPAQueryFactory, JPAQuery<T>> query) { return null; }
}
"""


def query_class(name: str) -> str:
    return (f"package shop.domain;\npublic class Q{name} extends com.querydsl.core.types.dsl.EntityPathBase<{name}> {{\n"
            f"  public static final Q{name} {name.lower()} = new Q{name}(\"{name.lower()}\");\n}}\n")


MADE = {f"Q{name}": query_class(name) for name in ENTITIES}


@needs_parsers
class TestQueryDsl(unittest.TestCase):
    def read(self, files: dict[str, str]) -> TableUse:
        from gungye_wiki.adapters.table_access.java import JavaTableReader

        return JavaTableReader().read({f"src/{n}.java": t for n, t in files.items()})

    def seen(self, body: str, head: str = IMPORTS, fields: str = FACTORY, kind: str = "class Desk", more: dict[str, str] | None = None):
        """({(method, relation, table)}, {method: count of unknown places}), the same with and without the made classes."""
        code = f"{head}{kind} {{\n  {fields}\n{body}\n}}\n"
        found = []
        for made in ({}, MADE):
            use = self.read({**ENTITIES, **made, **(more or {}), "Desk": code})
            here = [u for u in use.unsure if u.spot.file == "src/Desk.java"]
            found.append((
                {(without_types(a.spot.qualname).rpartition(".")[2], a.rel, a.table.name) for a in use.accesses if a.spot.file == "src/Desk.java"},
                sorted((without_types(u.spot.qualname).rpartition(".")[2], u.spot.line) for u in here)))
        self.assertEqual(found[0], found[1])
        return found[0]

    def test_a_field_and_a_second_name_for_a_table(self) -> None:
        body = "List<Order> late() { return queryFactory.selectFrom(order).leftJoin(lateRider).fetch(); }"
        self.assertEqual(self.seen(body, fields=FACTORY + ' QRider lateRider = new QRider("lateRider");'),
                         ({("late", READ, "orders"), ("late", READ, "rider")}, []))

    def test_b_queries_and_joins(self) -> None:
        body = """void list() { queryFactory.select(order.id, rider.name).from(order)
    .innerJoin(rider).on(order.riderId.eq(rider.id))
    .leftJoin(order.parcel, parcel).where(order.state.eq(OPEN)).fetch(); }
  void one(Long id) { queryFactory.selectFrom(order).where(order.id.eq(id), refund.id.isNull()).fetchOne(); }"""
        self.assertEqual(self.seen(body), (
            {("list", READ, "orders"), ("list", READ, "rider"), ("list", READ, "parcel"), ("one", READ, "orders")}, []))

    def test_c_classes_for_the_result_are_no_tables(self) -> None:
        body = """void a() { queryFactory.select(Projections.constructor(OrderDto.class, order.id, order.id.count())).from(order).fetch(); }
  void b() { queryFactory.select(new QOrderDto_Row(order.id, rider.name)).from(order).fetch(); }"""
        self.assertEqual(self.seen(body), ({("a", READ, "orders"), ("b", READ, "orders")}, []))

    def test_d_a_query_inside_belongs_to_its_own_function(self) -> None:
        body = """private BooleanExpression hasNoRefund() {
    QRefund r = new QRefund("r");
    return JPAExpressions.selectOne().from(r).where(r.orderId.eq(order.id)).notExists();
  }
  void open() { queryFactory.selectFrom(order).where(hasNoRefund()).fetch(); }"""
        self.assertEqual(self.seen(body), ({("hasNoRefund", READ, "refund"), ("open", READ, "orders")}, []))

    def test_e_what_a_change_does(self) -> None:
        body = """void set(Long id, Long riderId) { queryFactory.update(order).set(order.rider.id, riderId).where(order.id.eq(id)).execute(); }
  void drop() { queryFactory.delete(order).execute(); }
  void clause() { new JPAUpdateClause(entityManager, order).execute(); }"""
        self.assertEqual(self.seen(body), ({("set", UPDATE, "orders"), ("drop", DELETE, "orders"), ("clause", UPDATE, "orders")}, []))

    def test_e_each_way_to_change_with_the_classes_for_sql(self) -> None:
        for method, wanted in (("insert", {CREATE}), ("insertIgnore", {CREATE}), ("update", {UPDATE}), ("delete", {DELETE}),
                               ("insertOnDuplicateKeyUpdate", {CREATE, UPDATE}), ("replace", {CREATE, UPDATE, DELETE})):
            with self.subTest(method):
                code = f"""package shop.app;
import com.querydsl.sql.mysql.MySQLQueryFactory;
import static shop.sql.QOrder.order;
class Desk {{ private final MySQLQueryFactory factory; void go() {{ factory.{method}(order).execute(); }} }}
"""
                use = self.read({"sql/QOrder": SQL_CLASS, "Desk": code})
                self.assertEqual({(a.rel, a.said) for a in use.accesses}, {(rel, method) for rel in wanted})
                self.assertEqual({u.rel for u in self.read({"Desk": code}).unsure}, {WRITE})

    def test_e_a_deletion_that_only_marks(self) -> None:
        marked = ORDER.replace("@Entity", "@org.hibernate.annotations.SoftDelete @Entity")
        self.assertIn("SoftDelete", marked)
        files = {**ENTITIES, "Order": marked, **MADE}
        code = f"{IMPORTS}class Desk {{ {FACTORY} void drop() {{ queryFactory.delete(order).execute(); }} }}"
        self.assertEqual({(a.rel, a.table.name) for a in self.read({**files, "Desk": code}).accesses}, {(UPDATE, "orders")})

    def test_e_an_update_that_marks_or_restores(self) -> None:
        for chain, wanted in ((".set(order.state, 1)", ""), (".set(order.state, 1).set(order.deletedAt, Instant.now())", MARKS),
                              (".setNull(order.deletedAt)", RESTORES), (".set(order.deletedAt, at)", UNKNOWN_VALUE), (".set(order.deleted, true)", MARKS)):
            with self.subTest(chain):
                code = f"{IMPORTS}class Desk {{ {FACTORY} void go(Instant at) {{ queryFactory.update(order){chain}.where(order.id.eq(1L)).execute(); }} }}"
                use = self.read({**ENTITIES, **MADE, "Desk": code})
                self.assertEqual([(a.rel, apart(a.said)) for a in use.accesses], [(UPDATE, wanted)])

    def test_f_many_rows_with_the_classes_for_sql(self) -> None:
        code = """package shop.app;
import com.querydsl.sql.SQLExpressions;
import com.querydsl.sql.dml.SQLInsertClause;
import com.querydsl.sql.mysql.MySQLQueryFactory;
import static shop.sql.QOrder.order;
class Desk {
  private final MySQLQueryFactory mySqlQueryFactory;
  void all(List<Row> rows, String state) {
    SQLInsertClause insert = mySqlQueryFactory.insertOnDuplicateKeyUpdate(order, SQLExpressions.set(order.state, state));
    for (Row r : rows) { insert.set(order.id, r.id()).set(order.state, r.state()).addBatch(); }
    insert.execute();
  }
}
"""
        use = self.read({"sql/QOrder": SQL_CLASS, "Desk": code})
        self.assertEqual([(without_types(a.spot.qualname), a.rel, a.table.name) for a in use.accesses], [("Desk.all", CREATE, "orders"), ("Desk.all", UPDATE, "orders")])
        self.assertEqual(use.unsure, [])
        use = self.read({"Desk": code})
        self.assertEqual((use.accesses, [(without_types(u.spot.qualname), u.spot.line) for u in use.unsure]), ([], [("Desk.all", 9)]))

    def test_g_a_class_of_the_source_that_holds_the_factory(self) -> None:
        body = """List<Order> all() { return selectFrom(order).fetch(); }
  Page<Order> page(Pageable pageable) {
    return applyPagination(pageable, q -> q.selectFrom(order).where(order.state.eq(OPEN)));
  }"""
        wanted = ({("all", READ, "orders"), ("page", READ, "orders")}, [])
        support = "extends org.springframework.data.jpa.repository.support.QuerydslRepositorySupport "
        for base in (SUPPORT % "", SUPPORT.replace("  private JPAQueryFactory queryFactory;\n", "") % support):
            with self.subTest(base):
                self.assertEqual(self.seen(body, fields="", kind="class OrderDsl extends ShopQuerySupport", more={"Support": base}), wanted)

    def test_h_grouped_results(self) -> None:
        body = "Object map() { return queryFactory.from(order).transform(groupBy(order.id).list(Projections.constructor(OrderDto.class, order.id))); }"
        self.assertEqual(self.seen(body), ({("map", READ, "orders")}, []))

    def test_an_unrelated_class_with_the_same_method(self) -> None:
        other = {"Picker": "package shop.app;\nclass Picker { Object selectFrom(Object x) { return x; } }\n"}
        self.assertEqual(self.seen("void f() { picker.selectFrom(order); }", fields="private final Picker picker;", more=other), (set(), []))

    def test_what_is_not_known_is_named(self) -> None:
        body = "void f(Object thing) { queryFactory.selectFrom(thing).fetch(); }\n  void g() { nobody.selectFrom(order); }"
        self.assertEqual(self.seen(body), (set(), [("f", 13), ("g", 14)]))

    def test_other_words_of_the_language_are_left_alone(self) -> None:
        body = """void f(List<String> names, java.util.Map<String, String> m) {
    String.join(",", names); m.replace("a", "b"); Instant.from(x); names.stream().map(n -> n.replace("a", "b")).toList(); }"""
        self.assertEqual(self.seen(body), (set(), []))

    def test_a_query_in_a_variable_and_a_query_as_a_source(self) -> None:
        body = """void f() { var q = queryFactory.selectFrom(order); q.leftJoin(rider).fetch(); }
  void g() { JPAQuery<Order> q = new JPAQuery<>(em); q.from(order).fetch(); }
  void h() { queryFactory.selectFrom(QOrder.order).fetch(); }"""
        self.assertEqual(self.seen(body), (
            {("f", READ, "orders"), ("f", READ, "rider"), ("g", READ, "orders"), ("h", READ, "orders")}, []))


if __name__ == "__main__":
    unittest.main()

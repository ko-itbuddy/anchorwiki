"""JPA table names and the related entities changed at a call site."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401
from gungye_wiki.domain.table_access import DELETE, DYNAMIC, WRITE, TableUse  # noqa: E402
needs_parsers = unittest.skipUnless(all(importlib.util.find_spec(m) for m in ("tree_sitter_java", "sqlglot")), "needs map and ddl")

JPA = "package shop;\nimport jakarta.persistence.*;\nimport java.util.*;\n"
REPO = "package shop; import org.springframework.data.jpa.repository.JpaRepository;\n"


def read(**files: str) -> TableUse:
    from gungye_wiki.adapters.table_access.java import JavaTableReader

    return JavaTableReader().read({name + ".java": code for name, code in files.items()})


@needs_parsers
class TestNaming(unittest.TestCase):
    def strategy(self, entity: str, expression: str, parent: str = "implements PhysicalNamingStrategy") -> TableUse:
        return read(
            OrderItem=JPA + entity + " class OrderItem {}",
            Items=REPO + "interface Items extends JpaRepository<OrderItem, Long> { OrderItem findById(Long id); }",
            Names=f"class Names {parent} {{ Identifier toPhysicalTableName(Identifier name, JdbcEnvironment env) "
                  f"{{ return Identifier.toIdentifier({expression}); }} }}",
        )

    def test_explicit_names_survive_opaque_strategy(self) -> None:
        for mark in ('@Entity @Table(name="order_item")', '@Entity(name="order_item")'):
            use = self.strategy(mark, "tenant(name)")
            self.assertEqual([a.table.name for a in use.accesses], ["order_item"])
            self.assertIn("custom naming strategy", use.accesses[0].why)

    def test_readable_strategies(self) -> None:
        snake = 'name.getText().replaceAll("([a-z])([A-Z])", "$1_$2").toLowerCase()'
        for expression, expected in ((snake, "order_item"), ('"app_" + ' + snake, "app_order_item"),
                                     ("name.getText().toLowerCase(Locale.ROOT)", "orderitem")):
            use = self.strategy("@Entity", expression, "extends PhysicalNamingStrategyStandardImpl")
            self.assertEqual([a.table.name for a in use.accesses], [expected])
            self.assertTrue(use.accesses[0].why)

    def test_unknown_keeps_both_candidates(self) -> None:
        use = self.strategy("@Entity", "tenant(name).toLowerCase()")
        self.assertFalse(use.accesses)
        self.assertEqual([u.reason for u in use.unsure], [DYNAMIC])
        self.assertIn("order_item", use.unsure[0].raw)
        self.assertIn("OrderItem", use.unsure[0].raw)


@needs_parsers
class TestCascade(unittest.TestCase):
    def orders(self, call: str, relation: str, back: str = "@ManyToOne Order order;") -> TableUse:
        return read(
            Order=JPA + '@Entity @Table(name="orders") class Order {\n' + relation + "\n}",
            OrderLine=JPA + '@Entity @Table(name="order_line") class OrderLine { ' + back + " }",
            OrderRepository=REPO + "interface OrderRepository extends JpaRepository<Order,Long> {}",
            OrderService=JPA + "class OrderService { OrderRepository repo; EntityManager em;\n"
                             + "void place(Order order) {\n" + call + ";\n} }",
            Detail=JPA + '@Entity @Table(name="details") class Detail {}',
        )

    def test_place_order_516(self) -> None:
        use = self.orders("repo.save(order)", '@OneToMany(mappedBy="order", cascade=CascadeType.PERSIST)\n'
                          'private List<OrderLine> lines = new ArrayList<>();')
        self.assertEqual({a.table.name for a in use.accesses}, {"orders", "order_line"})
        line, = [a for a in use.accesses if a.table.name == "order_line"]
        self.assertEqual((line.rel, line.spot.file, line.spot.line), (WRITE, "OrderService.java", 6))
        self.assertIn("Order.lines", line.why)
        self.assertIn("Order.java:5", line.why)

    def test_cycles_and_transitive_getter(self) -> None:
        for call in ("em.persist(order)", "em.merge(order)", "repo.saveAndFlush(order)", "repo.saveAll(List.of(order))"):
            use = self.orders(call, "@ManyToMany(cascade={CascadeType.MERGE, CascadeType.PERSIST}) Set<OrderLine> lines;",
                              "@ManyToOne(cascade=CascadeType.ALL) Order order; "
                              "@OneToOne(cascade=CascadeType.ALL) Detail getDetail() {return null;}")
            self.assertCountEqual([a.table.name for a in use.accesses], ["orders", "order_line", "details"])

    def test_remove_only_and_orphans(self) -> None:
        for option in ("cascade=CascadeType.REMOVE", "orphanRemoval=true"):
            relation = f"@OneToMany({option}) List<OrderLine> lines;"
            for call in ("repo.deleteById(1L)", "repo.delete(order)", "repo.deleteAll()", "repo.deleteAllById(ids)", "em.remove(order)"):
                use = self.orders(call, relation)
                self.assertEqual([(a.table.name, a.rel) for a in use.accesses], [("orders", DELETE), ("order_line", DELETE)])
            self.assertEqual([a.table.name for a in self.orders("repo.save(order)", relation).accesses], ["orders"])

    def test_unresolved_target_and_no_cascade(self) -> None:
        use = self.orders("repo.save(order)", "@OneToOne(cascade=CascadeType.ALL) Missing missing;")
        self.assertEqual([u.spot.line for u in use.unsure], [6])
        self.assertIn("Order.missing", use.unsure[0].raw)
        for call in ("repo.save(order)", "repo.delete(order)"):
            use = self.orders(call, "@OneToMany List<OrderLine> lines;")
            self.assertEqual([a.table.name for a in use.accesses], ["orders"])
            self.assertFalse(use.unsure)

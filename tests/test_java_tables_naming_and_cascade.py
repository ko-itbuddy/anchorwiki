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
from kagkit.domain.table_access import DYNAMIC, TableUse  # noqa: E402
needs_parsers = unittest.skipUnless(all(importlib.util.find_spec(m) for m in ("tree_sitter_java", "sqlglot")), "needs map and ddl")

JPA = "package shop;\nimport jakarta.persistence.*;\nimport java.util.*;\n"
REPO = "package shop; import org.springframework.data.jpa.repository.JpaRepository;\n"


def read(**files: str) -> TableUse:
    from kagkit.adapters.table_access.java import JavaTableReader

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

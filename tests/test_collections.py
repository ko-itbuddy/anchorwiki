"""MongoDB collections that the code names through Mongoose: who reads and who changes them."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from kagkit.adapters.table_access.mongoose_names import collection_of  # noqa: E402
from kagkit.domain.db_schema import TableName  # noqa: E402
from kagkit.domain.table_access import (  # noqa: E402
    MONGO_BASE,
    Access,
    NamedAt,
    NamedTable,
    Spot,
    TableUse,
    join,
    own_tables,
)

AT = NamedAt("a.ts", 1, 1)
SPOT = Spot("a.ts", "f", "function", (1, 1), 1, 1)


class TestTheNameByTheRule(unittest.TestCase):
    def test_names_get_their_plural(self) -> None:
        wanted = {
            "Order": "orders", "Person": "people", "Category": "categories", "Day": "days", "Box": "boxes",
            "UserProfile": "userprofiles", "Woman": "women", "Human": "humans", "Child": "children",
            "Index": "indexes", "Matrix": "matrixes", "Knife": "knives", "Half": "halves", "Leaf": "leafs",
            "Alias": "aliases", "Analysis": "analyses", "Datum": "data", "Mouse": "mice", "Goose": "geese",
            "Orders": "orders", "Bus": "buses", "Quiz": "quizzes", "Potato": "potatoes", "Axis": "axes",
        }
        self.assertEqual({name: collection_of(name) for name in wanted}, wanted)

    def test_what_has_no_plural(self) -> None:
        wanted = {
            "Equipment": "equipment", "Status": "status", "News": "news", "Series": "series",
            "Log2": "log2", "Order_": "order_", "주문": "주문", "system.profile": "system.profile",
        }
        self.assertEqual({name: collection_of(name) for name in wanted}, wanted)


class TestACollectionIsNoTable(unittest.TestCase):
    def test_a_collection_is_never_a_defined_table_of_its_name(self) -> None:
        name = TableName("", "orders")
        own = own_tables("api", [NamedTable(name, AT, base=MONGO_BASE)], [("db", "shop", "orders")])
        links, gaps = join(TableUse([Access(SPOT, "reads", name, MONGO_BASE, AT)]), {}, [("db", "shop", "orders")], own)
        self.assertEqual([(link.table, link.exact) for link in links], [(("code.api", "mongodb", "orders"), True)])
        self.assertEqual(gaps, [])
        self.assertEqual([(t.engine, t.among) for t in own.shown.values()], [("MongoDB", ())])

    def test_the_two_kinds_do_not_share_a_name(self) -> None:
        name = TableName("", "orders")
        named = [NamedTable(TableName("shop", "orders"), AT), NamedTable(name, AT, base=MONGO_BASE), NamedTable(name, AT)]
        own = own_tables("api", named, [])
        self.assertEqual(sorted(own.shown), [("code.api", "mongodb", "orders"), ("code.api", "shop", "orders")])
        uses = [Access(SPOT, "reads", name, MONGO_BASE, AT), Access(SPOT, "writes", name, named=AT)]
        links, _ = join(TableUse(uses), {}, [], own)
        self.assertEqual([link.table[1] for link in links], ["mongodb", "shop"])


if __name__ == "__main__":
    unittest.main()

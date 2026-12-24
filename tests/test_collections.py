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

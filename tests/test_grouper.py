"""The place for a grouping algorithm: the default, the setting, and a contract that catches bad ones."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.grouper.by_table import ByTable  # noqa: E402
from gungye_wiki.adapters.grouper.none import NoGrouper  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.domain.grouping import Group, GroupEdge, GroupNode  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT  # noqa: E402
from scripts._wiring import load_kb_context, make_grouper  # noqa: E402
from tests.grouper_contract import EDGES, NODES, GrouperContract  # noqa: E402


class ByFile:
    """A small grouper that does return groups, so that the contract is not only run on none."""

    name, version = "by-file", "1"

    def group(self, nodes, edges):
        files: dict[str, list[str]] = {}
        for node in nodes:
            files.setdefault(node.id.partition("::")[0], []).append(node.id)
        return [Group(k, k.rpartition("/")[2], tuple(v)) for k, v in files.items()]


class TestNoGrouper(GrouperContract, unittest.TestCase):
    make = staticmethod(NoGrouper)

    def test_it_makes_no_groups(self) -> None:
        self.assertEqual(NoGrouper().group(NODES, []), [])


class TestByFile(GrouperContract, unittest.TestCase):
    make = staticmethod(ByFile)

    def test_it_makes_groups(self) -> None:
        self.assertEqual(len(ByFile().group(NODES, [])), 4)


class TestByTable(GrouperContract, unittest.TestCase):
    make = staticmethod(ByTable)
    table = "table.db/shop/orders"

    def test_a_table_and_the_code_that_uses_it(self) -> None:
        reader = "fn.app/orders.py::read"  # reads and writes it, and is in the group once
        self.assertEqual(ByTable().group(NODES, EDGES), [Group(self.table, "orders", (self.table, reader))])

    def test_the_key_stays_when_the_code_changes(self) -> None:
        more = [*EDGES, GroupEdge("fn.app/users.py::read", "reads", self.table)]
        found = ByTable().group(NODES, more)
        self.assertEqual([(g.key, len(g.members)) for g in found], [(self.table, 3)])

    def test_the_groups_do_not_depend_on_how_closely_a_change_is_told(self) -> None:
        other = "table.db/shop/items"
        nodes = [*NODES, GroupNode(other, "table", "items")]
        wide = [("fn.a::put", "writes", self.table), ("fn.a::drop", "writes", self.table), ("fn.a::see", "reads", other), ("fn.b::set", "writes", other)]
        close = [("fn.a::put", "creates", self.table), ("fn.a::put", "updates", self.table), ("fn.a::drop", "deletes", self.table),
                 ("fn.a::see", "reads", other), ("fn.b::set", "updates", other)]
        before, after = (ByTable().group(nodes, [GroupEdge(*e) for e in edges]) for edges in (wide, close))
        self.assertEqual([len(g.members) for g in before], [3, 3])
        self.assertEqual(after, before)

    def test_no_use_no_group(self) -> None:
        calls = [e for e in EDGES if e.rel == "calls"]
        self.assertEqual(ByTable().group(NODES, calls), [])


def _bad(result):
    return type("Bad", (), {"name": "bad", "version": "1", "group": lambda self, nodes, edges: result(nodes)})


class TestTheContractCatches(unittest.TestCase):
    def failed(self, grouper) -> set[str]:
        case = type("Case", (GrouperContract, unittest.TestCase), {"make": staticmethod(grouper)})
        result = unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromTestCase(case).run(result)
        self.assertEqual(result.errors, [])
        return {test.id().rpartition(".")[2] for test, _ in result.failures}

    def test_results_that_cannot_be_stored(self) -> None:
        for name, result in {
            "unknown member": lambda nodes: [("k", "l", ("fn.nowhere",))],
            "no member": lambda nodes: [("k", "l", ())],
            "member twice": lambda nodes: [("k", "l", (nodes[0].id,) * 2)] if nodes else [],
            "key twice": lambda nodes: [("k", "l", (n.id,)) for n in nodes],
            "no key": lambda nodes: [(" ", "l", (n.id,)) for n in nodes[:1]],
            "no label": lambda nodes: [("k", "", (n.id,)) for n in nodes[:1]],
        }.items():
            with self.subTest(name):
                self.assertTrue(any("test_results_can_be_stored" in t for t in self.failed(_bad(result))))

    def test_results_that_depend_on_the_order(self) -> None:
        first = _bad(lambda nodes: [("k", "l", (nodes[0].id,))] if nodes else [])
        self.assertIn("test_the_order_of_the_input_changes_nothing", self.failed(first))


class TestTheSetting(unittest.TestCase):
    def kb(self, more: str) -> str:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / "kb.toml").write_text(f'pack = "packs/code-repo"\ncodec = "{DEFAULT_FORMAT}"\n{more}', encoding="utf-8")
        (folder / "dumps").mkdir()
        return str(folder)

    def test_a_kb_without_the_line_has_no_groups(self) -> None:
        self.assertEqual(LocalFS(ROOT).read_kb_config(self.kb("")).grouper, "none")
        self.assertIsInstance(make_grouper(load_kb_context(self.kb(""), sources="skip").cfg.grouper), NoGrouper)

    def test_an_unknown_name_stops_nothing_but_the_grouping(self) -> None:
        self.assertIsInstance(make_grouper("by-table"), ByTable)
        with self.assertRaisesRegex(ValueError, "unknown grouper adapter: 'os:system'"):
            make_grouper("os:system")  # a name from a list, never code that a KB names
        self.assertEqual(load_kb_context(self.kb('grouper = "mine"\n'), sources="skip").cfg.grouper, "mine")

    def test_the_pack_has_a_place_for_the_result(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        self.assertEqual((pack.node_types["cluster"].writer, pack.rels["groups"].writer), ("tool-only", "tool-only"))
        self.assertEqual(tuple(pack.rels["groups"].src), ("cluster",))
        self.assertNotIn("cluster", pack.rels["groups"].dst)


if __name__ == "__main__":
    unittest.main()

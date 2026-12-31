"""Writes that JPA makes by itself when a loaded entity is changed in a transaction."""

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
from gungye_wiki.domain.table_access import MARKS, READ, RESTORES, UNKNOWN_VALUE, UPDATE, WRITE, apart  # noqa: E402
from test_table_access import needs_parsers  # noqa: E402

JPA = "package shop;\nimport jakarta.persistence.*;\n"
ITEM = JPA + """@Entity @Table(name = "item")
public class Item {
  @Id Long id;
  int n;
  @Transient int shown;
  List<String> tags;
  void setN(int n) { this.n = n; }
  void raise() { check(); n++; }
  void rename(int n) { setN(n); }
  void show(int shown) { this.shown = shown; }
  void tag(String t) { tags.add(t); }
  int getN() { return n; }
  void check() { if (n < 0) { throw new IllegalStateException(); } }
}
"""
LOMBOK = "package shop;\nimport jakarta.persistence.*;\nimport lombok.Setter;\n" \
    '@Entity @Table(name = "box") @Setter\npublic class Box { @Id Long id; int size; }\n'
REPO = """package shop;
import org.springframework.data.jpa.repository.JpaRepository;
interface Items extends JpaRepository<Item, Long> { List<Item> findByN(int n); int countByN(int n); }
"""
BOXES = REPO.replace("Items", "Boxes").replace("Item", "Box").replace("N(int n)", "Size(int size)")
TX = "@Transactional"
UPDATES, READS = {(READ, "item"), (UPDATE, "item")}, {(READ, "item")}


@needs_parsers
class TestManagedChanges(unittest.TestCase):
    def run_in(self, body: str, mark: str = TX, on_class: str = "", more: str = "", head: str = "public void run(Long id)"):
        """(relations and tables, reasons in doubt) of one method."""
        from gungye_wiki.adapters.table_access.java import JavaTableReader

        code = ("package shop;\nimport org.springframework.transaction.annotation.*;\nimport jakarta.persistence.EntityManager;\n"
                f"{on_class}\nclass Desk {{\n  Items repo;\n  Boxes boxes;\n  EntityManager em;\n  {mark}\n  {head} {{\n    {body}\n  }}\n  {more}\n}}\n")
        use = JavaTableReader().read({"Item.java": ITEM, "Box.java": LOMBOK, "Items.java": REPO, "Boxes.java": BOXES, "Desk.java": code})
        self.lines = {a.spot.line for a in use.accesses if without_types(a.spot.qualname) == "Desk.run" and a.rel == UPDATE}
        return ({(a.rel, a.table.name) for a in use.accesses if without_types(a.spot.qualname) == "Desk.run"},
                [u.raw.partition(": ")[2] for u in use.unsure if without_types(u.spot.qualname) == "Desk.run"])

    def test_a_change_in_a_transaction_is_an_update_at_its_line(self) -> None:
        self.assertEqual(self.run_in("Item i = repo.findById(id).orElseThrow();\n    i.setN(5);"), (UPDATES, []))
        self.assertEqual(self.lines, {12})

    def test_the_ways_to_load_and_to_change(self) -> None:
        for body in (
            "var i = repo.findById(id).get(); i.setN(5);",
            "Item i = em.find(Item.class, id); i.raise();",
            "Item i = repo.getReferenceById(id); i.rename(3);",
            "Item i = repo.findById(id).get(); i.n = 5;",
            "repo.findById(id).orElseThrow().setN(5);",
            "repo.findById(id).ifPresent(i -> i.setN(5));",
            "for (Item i : repo.findAll()) { i.setN(5); }",
            "repo.findAll().forEach(i -> i.setN(5));",
        ):
            with self.subTest(body):
                self.assertEqual(self.run_in(body), (UPDATES, []))
        # The query is a method of the repository, and that one has the read.
        self.assertEqual(self.run_in("for (Item i : repo.findByN(3)) { i.setN(5); }"), ({(UPDATE, "item")}, []))
        self.assertEqual(self.run_in("Box b = boxes.findById(id).get(); b.setSize(5);"), ({(READ, "box"), (UPDATE, "box")}, []))

    def test_a_helper_of_the_same_class_that_loads(self) -> None:
        more = "private Item find(Long id) { return repo.findById(id).orElseThrow(); }"
        self.assertEqual(self.run_in("Item i = find(id); i.setN(5);", more=more), ({(UPDATE, "item")}, []))

    def test_nothing_is_changed(self) -> None:
        for body in ("Item i = repo.findById(id).get(); i.getN();", "Item i = repo.findById(id).get(); i.check();",
                     "Item i = repo.findById(id).get(); i.show(5);", "int k = repo.countByN(3); repo.findById(id);"):
            with self.subTest(body):
                self.assertEqual(self.run_in(body), (READS, []))
        self.assertEqual(self.run_in("Item i = new Item(); i.setN(5);"), (set(), []))

    def test_the_transaction_decides(self) -> None:
        body = "Item i = repo.findById(id).get(); i.setN(5);"
        only_reads, doubt = "@Transactional(readOnly = true)", ["the transaction is not certain"]
        for mark, on_class, wanted in (
            (only_reads, "", (READS, [])),
            ("", only_reads, (READS, [])),
            ("", TX, (UPDATES, [])),
            (TX, only_reads, (UPDATES, [])),
            ("@Transactional(readOnly = false)", "", (UPDATES, [])),
            ("", "", (READS, doubt)),
            ("@Transactional(readOnly = Modes.READ)", "", (READS, doubt)),
            ("@Transactional(propagation = Propagation.NOT_SUPPORTED)", "", (READS, doubt)),
        ):
            with self.subTest(mark=mark, on_class=on_class):
                self.assertEqual(self.run_in(body, mark, on_class), wanted)
        self.assertEqual(self.run_in(body, head="private void run(Long id)"), (READS, doubt))

    def test_a_change_that_is_not_certain_is_listed(self) -> None:
        doubt = ["whether it changes a loaded entity is not certain"]
        for body in ('Item i = repo.findById(id).get(); i.tag("a");', "Item i = repo.findById(id).get(); i.setMissing(5);",
                     "Item i = repo.findById(id).get(); i = other(); i.setN(5);"):
            with self.subTest(body):
                self.assertEqual(self.run_in(body), (READS, doubt))

    def test_an_object_that_jpa_let_go_is_not_certain(self) -> None:
        doubt = ["whether it changes a loaded entity is not certain"]
        for line in ("em.detach(i);", "em.clear();", "session.evict(i);"):
            with self.subTest(line):
                body = f"Item i = em.find(Item.class, id); {line} i.setN(5);"
                self.assertEqual(self.run_in(body, more="org.hibernate.Session session;"), (READS, doubt))
        for line in ("tags.clear();", "em.detach(b);"):  # neither has to do with the item
            with self.subTest(line):
                body = f"Item i = em.find(Item.class, id); Box b = new Box(); {line} i.setN(5);"
                self.assertEqual(self.run_in(body, more="List<String> tags;"), (UPDATES, []))
        more = "private Item find(Long id) { Item i = em.find(Item.class, id); em.detach(i); return i; }"
        self.assertEqual(self.run_in("Item i = find(id); i.setN(5);", more=more), (set(), doubt))

    def test_a_method_that_is_only_named(self) -> None:
        doubt = ["whether it changes a loaded entity is not certain"]
        for body, wanted in (
            ("repo.findAll().forEach(Item::raise);", (UPDATES, [])),
            ("repo.findById(id).ifPresent(Item::raise);", (UPDATES, [])),
            ("repo.findAll().stream().map(Item::getN);", (READS, [])),
            ("repo.findAll().stream().map(Box::of);", (READS, [])),
            ("repo.findAll().forEach(Item::missing);", (READS, doubt)),
            ("repo.findAll().forEach(this::turn);", (READS, doubt)),
        ):
            with self.subTest(body):
                self.assertEqual(self.run_in(body), wanted)
        self.assertEqual(self.run_in("repo.findAll().forEach(Item::raise);", "@Transactional(readOnly = true)"), (READS, []))

    def test_a_change_that_marks_or_restores(self) -> None:
        from gungye_wiki.adapters.table_access.java import JavaTableReader

        item = ITEM.replace("  int getN()", """  java.time.Instant deletedAt;
  void setDeletedAt(java.time.Instant at) { this.deletedAt = at; }
  void hide() { n = 0; this.deletedAt = java.time.Instant.now(); }
  void hideToo() { setDeletedAt(java.time.Instant.now()); }
  void back() { deletedAt = null; }
  void turn(boolean on) { if (on) { deletedAt = java.time.Instant.now(); } else { deletedAt = null; } }
  int getN()""")
        self.assertNotEqual(item, ITEM)
        for change, wanted in (("i.setN(5)", ""), ("i.hide()", MARKS), ("i.hideToo()", MARKS), ("i.setDeletedAt(java.time.Instant.now())", MARKS),
                               ("i.deletedAt = java.time.Instant.now()", MARKS), ("i.back()", RESTORES), ("i.setDeletedAt(null)", RESTORES),
                               ("i.deletedAt = null", RESTORES), ("i.setDeletedAt(at)", UNKNOWN_VALUE), ("i.turn(true)", UNKNOWN_VALUE)):
            with self.subTest(change):
                code = ("package shop;\nimport org.springframework.transaction.annotation.*;\nimport java.time.Instant;\nclass Desk {\n  Items repo;\n"
                        f"  @Transactional public void run(Long id, Instant at) {{ Item i = repo.findById(id).get(); {change}; }}\n}}\n")
                use = JavaTableReader().read({"Item.java": item, "Items.java": REPO, "Desk.java": code})
                self.assertEqual([apart(a.said) for a in use.accesses if a.rel == UPDATE], [wanted])

    def test_a_save_leaves_no_doubt(self) -> None:
        self.assertEqual(self.run_in("Item i = repo.findById(id).get(); i.setN(5); repo.save(i);", mark=""), ({(READ, "item"), (WRITE, "item")}, []))


if __name__ == "__main__":
    unittest.main()

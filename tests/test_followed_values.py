"""A column that is followed: which function uses or sets its value, and what becomes of an empty one. All code here is invented."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.follow_list import write_follow  # noqa: E402
from gungye_wiki.adapters.store.kb_toml import kb_config  # noqa: E402
from gungye_wiki.application import db_kb_uc, db_write_uc  # noqa: E402
from gungye_wiki.domain.db_schema import Column, Place, Table, TableName  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.qualified_name import without_types  # noqa: E402
from gungye_wiki.domain.relation_values import MOVE  # noqa: E402
from gungye_wiki.domain.table_access import VALUE_UNREAD, Spot, Target, join  # noqa: E402
from gungye_wiki.domain.value_use import (  # noqa: E402
    DIFFERS, PASSED_ON, REFUSED, REPLACED, ROW_LEFT_OUT, SETS_VALUE, UNCONFIRMED, USES_VALUE, ColumnOf, SqlValues, ValueLink, ValueStep, value_links)
from scripts import add_source, ddl, init, record  # noqa: E402
from scripts import map as map_cli  # noqa: E402
from test_map_kb import run  # noqa: E402
from test_map_write import commit, git  # noqa: E402
from test_table_access import needs_parsers  # noqa: E402
from tests import sourced  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402

SPOT = Spot("a.py", "f", "function", (1, 3), 2, 2)
RECEIVER = "column.db/shop/score::receiver"
NAME, NICK, TO = (ColumnOf(TableName("", t), c) for t, c in (("orders", "name"), ("orders", "nick"), ("score", "receiver")))


class TestValueLinks(unittest.TestCase):
    def links(self, steps: list[ValueStep], *followed: str) -> list[tuple[str, str, tuple[str, ...], str]]:
        found = value_links(SqlValues(tuple(steps)), lambda c: "" if c.table.name == "gone" else f"{c.table.name}.{c.column}", followed, SPOT, True)
        return [(x.rel, x.column, x.sources, x.if_empty) for x in found]

    def test_only_what_touches_a_followed_column_becomes_a_row(self) -> None:
        steps = [ValueStep(NAME, TO, "", ROW_LEFT_OUT), ValueStep(NICK, None, "nick", PASSED_ON)]
        self.assertEqual(self.links(steps), [])
        self.assertEqual(self.links(steps, "orders.name"), [
            (USES_VALUE, "orders.name", (), ROW_LEFT_OUT), (SETS_VALUE, "score.receiver", ("orders.name",), ROW_LEFT_OUT)])
        self.assertEqual(self.links(steps, "score.receiver"), [(SETS_VALUE, "score.receiver", ("orders.name",), ROW_LEFT_OUT)])
        self.assertEqual(self.links(steps, "orders.nick"), [(USES_VALUE, "orders.nick", (), PASSED_ON)])

    def test_a_target_names_all_it_is_made_from(self) -> None:
        steps = [ValueStep(NAME, TO, "", REPLACED), ValueStep(NICK, TO, "", PASSED_ON), ValueStep(ColumnOf(TableName("", "gone"), "x"), TO, "", PASSED_ON)]
        self.assertEqual(self.links(steps, "orders.name")[1], (SETS_VALUE, "score.receiver", ("orders.name", "orders.nick"), DIFFERS))

    def test_where_the_value_goes_says_more_than_that_it_picks_the_rows(self) -> None:
        self.assertEqual(self.links([ValueStep(NAME, None, "", UNCONFIRMED), ValueStep(NAME, None, "who", PASSED_ON)], "orders.name"),
                         [(USES_VALUE, "orders.name", (), PASSED_ON)])
        self.assertEqual(self.links([ValueStep(NAME, None, "", ROW_LEFT_OUT)], "orders.name"), [(USES_VALUE, "orders.name", (), ROW_LEFT_OUT)])


class TestAnOlderFormat(unittest.TestCase):
    def test_nothing_is_written_where_a_relation_has_no_place_for_values(self) -> None:
        codec = mock.MagicMock(dump_format="sqldump-4")
        codec.look.return_value.__enter__.return_value.everything.return_value = Rows({})
        facts = db_write_uc.DbFacts(values={"api": [ValueLink(SPOT, USES_VALUE, "orders.name", (), PASSED_ON, True)]})
        pack = mock.MagicMock(node_types=mock.MagicMock(__iter__=lambda s: iter({*db_write_uc.DB_TYPES, db_write_uc.GAP, db_write_uc.INDEX})), rels=db_write_uc.DB_RELS)
        said = db_write_uc.write_db(mock.Mock(), codec, pack, mock.Mock(), mock.Mock(), mock.Mock(), facts, mock.Mock(), kb_dir="k", dump_dir="d")
        self.assertEqual((said.ok, said.errors), (False, (MOVE,)))
        codec.change.assert_not_called()


@needs_parsers
class TestWhatNobodyCouldRead(unittest.TestCase):
    """From Java code to the rows, without a wiki: a use of the table that shows no SQL text is an open place, never silence."""

    ORDER = "package shop;\nimport jakarta.persistence.*;\n@Entity @Table(name = \"orders\")\npublic class Order { @Id Long id; }\n"
    STORE = ("package shop;\nimport org.springframework.data.jpa.repository.*;\n"
             "public interface Orders extends JpaRepository<Order, Long> { Order findByNick(String nick); void deleteByNick(String nick); }\n")
    USES = """package shop;
class Desk {
  private final org.springframework.jdbc.core.JdbcTemplate jdbc; private final Orders orders;
  void both() { jdbc.queryForList("SELECT receiver_name FROM orders WHERE receiver_name <> ''"); orders.findAll(); }
  void store(Order o) { orders.save(o); }
  void other() { jdbc.queryForList("SELECT nick FROM orders"); }
  void any(String columns) { jdbc.queryForList("SELECT " + columns + " FROM orders"); }
  void two() {
    jdbc.update("INSERT INTO score (receiver) SELECT receiver_name FROM orders");
    jdbc.update("INSERT INTO score (receiver) SELECT nick FROM orders");
  }
  void three() {
    jdbc.update("UPDATE score SET receiver = 'x'");
    jdbc.update("UPDATE score SET points = 1");
    jdbc.update("UPDATE score SET points = 2"); jdbc.update("UPDATE score SET receiver = NULL");
    jdbc.update("UPDATE score SET RECEIVER = NULL");
  }
  void four() { jdbc.update("UPDATE score SET points = 1"); jdbc.update("WITH RECURSIVE r AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM r) UPDATE score SET receiver = 'x'"); }
}
"""

    def drawn(self, *followed: str) -> dict[str, tuple[dict, list[dict]]]:
        """Row key -> its values, and the places that it cites."""
        from gungye_wiki.adapters.table_access.java import JavaTableReader
        columns = {"orders": ("id", "receiver_name", "nick"), "score": ("receiver", "points")}
        tables = [Table("db", "shop", name, Place("V1.sql", 1, 1), [Column(c, "text", Place("V1.sql", 1, 1), True) for c in those]) for name, those in columns.items()]
        use = JavaTableReader().read({"Order.java": self.ORDER, "Orders.java": self.STORE, "Desk.java": self.USES})
        links, missed = join(use, {a.base: Target(("db",), "shop", True, True) for a in use.accesses}, [t.key for t in tables])
        values, unread, silent = db_kb_uc._Values(tables, followed).of(use.statements, links, [])
        source = db_write_uc.ReadSource("c1", {}, {}, {})
        facts = db_write_uc.DbFacts(gaps={"api": [*missed, *unread]}, values={"api": values}, sources={"api": source}, links={"api": links}, not_named={"api": silent})
        adapter = mock.Mock(anchor=lambda src, at: mock.Mock(to_json=lambda: json.dumps({"commit": "c1", "sha256": f"text of line {at.data['line']}"})))
        drawer = db_write_uc._Drawer({"api": mock.Mock(kind="code")}, facts, adapter, mock.Mock(rels=db_write_uc.DB_RELS))
        drawer.uses()
        drawer.values()
        drawer.gaps()
        return {key: (json.loads(row.get("attrs_json", "{}")), [json.loads(p["locator_json"]) for p in proofs]) for key, (_, row, proofs) in drawer.rows.items()}

    def open_places(self, *followed: str) -> set[tuple[str, str, str]]:
        return {(without_types(attrs["from"]).rpartition(".")[2], attrs["rel"], attrs["raw"]) for attrs, _ in self.drawn(*followed).values() if attrs.get("reason") == VALUE_UNREAD}

    def test_each_use_without_a_text_is_an_open_place(self) -> None:
        self.assertEqual(self.open_places(), set())
        found = self.open_places(NAME_ID)
        self.assertLessEqual({("both", USES_VALUE, "orders.receiver_name"), ("store", SETS_VALUE, "orders.receiver_name"), ("any", USES_VALUE, "orders.receiver_name")}, found)
        self.assertFalse({one for one, _, _ in found} & {"other", "two"})  # their statements were read to the end
        self.assertEqual({raw for _, _, raw in found}, {"orders.receiver_name"})
        for attrs, _ in self.drawn(NAME_ID).values():
            if attrs.get("reason") == VALUE_UNREAD:
                self.assertEqual(json.loads(attrs["candidates"]), [NAME_ID])

    def test_statements_that_make_it_from_something_else_say_so_themselves(self) -> None:
        rows = {key: said for key, said in self.drawn(RECEIVER).items() if "two" in key and SETS_VALUE in key}
        (attrs, places), = rows.values()
        self.assertEqual(json.loads(attrs["from"]), ["column.db/shop/orders::nick", NAME_ID])
        self.assertEqual({p["line"]: json.loads(p["from"]) for p in places}, {9: [NAME_ID], 10: ["column.db/shop/orders::nick"]})

    def test_every_statement_that_writes_the_table_is_cited(self) -> None:
        def cited(*followed: str) -> list[tuple[int, list[str]]]:
            (_, places), = [said for key, said in self.drawn(*followed).items() if "three" in key and "|updates|" in key]
            return sorted((p["line"], json.loads(p.get("not_named", "[]"))) for p in places)

        self.assertEqual(cited(), [(13, [])])  # the first one is enough for a table that nobody follows
        self.assertEqual(cited(RECEIVER), [(13, []), (14, [RECEIVER]), (15, [RECEIVER]), (16, [])])
        (_, set_at), = [said for key, said in self.drawn(RECEIVER).items() if "three" in key and SETS_VALUE in key]
        self.assertEqual({p["line"] for p in set_at}, {13, 15, 16})

    def test_a_settled_statement_hides_no_other_one_on_its_line(self) -> None:
        self.assertIn(("four", SETS_VALUE, "score.receiver"), self.open_places(RECEIVER))


class TestTheList(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.toml = self.kb / "kb.toml"

    def follow(self, before: str, *columns: str) -> str:
        self.toml.write_text(before, encoding="utf-8")
        write_follow(self.kb, columns)
        after = self.toml.read_text(encoding="utf-8")
        self.assertEqual(kb_config(tomllib.loads(after), self.toml).follow, columns)
        self.assertEqual(kb_config(tomllib.loads(after), self.toml).unread, ())
        return after

    def test_everything_else_in_the_file_stays(self) -> None:
        head = '# ours\npack = "packs/code-repo"  # why\n'
        one = 'follow = [\n  "column.db/shop/orders::name",\n]\n'
        self.assertEqual(self.follow(head, "column.db/shop/orders::name"), f"{head}\n[values]\n{one}")
        rest = '\n[fallback_ok]\napi = "x"\n'
        self.assertEqual(self.follow(f"{head}\n[values] # seen\n{rest}", "column.db/shop/orders::name"), f"{head}\n[values] # seen\n{one}{rest}")
        for old in ('follow = ["a"]\n', 'follow = [\n "a",\n "b"\n]\n', "follow = []\n"):
            self.assertEqual(self.follow(f"{head}[values]\n{old}{rest}", "column.db/shop/orders::name"), f"{head}[values]\n{one}{rest}")

    def test_a_form_that_would_lose_something_is_left_to_a_person(self) -> None:
        for before in ('pack = "p"\n[values]\nfollow = [\n "a", # the name\n]\n', 'values = { follow = ["a"] }\npack = "p"\n'):
            self.toml.write_text(before, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "by hand"):
                write_follow(self.kb, ["a", "b"])
            self.assertEqual(self.toml.read_text(encoding="utf-8"), before)

    def test_a_wrong_list_is_told(self) -> None:
        for wrong in ('follow = "orders.name"', "follow = [1]", 'follow = [""]'):
            with self.assertRaisesRegex(ValueError, r"\[values\] takes follow"):
                kb_config(tomllib.loads(f'pack = "p"\n[values]\n{wrong}\n'), self.toml)
        self.assertEqual(kb_config(tomllib.loads('pack = "p"\n[values]\nfollows = []\n'), self.toml).unread, ("follows stands below [values], and this version reads no such setting",))


TABLES = """CREATE TABLE orders (id BIGINT NOT NULL PRIMARY KEY, receiver_name VARCHAR(20), nick VARCHAR(20), status VARCHAR(9)) ENGINE=InnoDB;
CREATE TABLE delivery_score (order_id BIGINT NOT NULL, receiver VARCHAR(20), score INT) ENGINE=InnoDB;
"""
CODE = """package shop;
class Scores {
  private final org.springframework.jdbc.core.JdbcTemplate jdbc;
  void fill() { jdbc.update("INSERT INTO delivery_score (order_id, receiver) SELECT id, receiver_name FROM orders WHERE receiver_name IS NOT NULL"); }
  Object names() { return jdbc.queryForList("SELECT COALESCE(receiver_name, '-') AS who FROM orders"); }
  void both() {
    jdbc.queryForList("SELECT receiver_name FROM orders");
    jdbc.queryForList("SELECT id FROM orders WHERE receiver_name <> ''");
  }
  void save(String name) { jdbc.update("INSERT INTO orders (id, receiver_name) VALUES (1, ?)", name); }
  void other() { jdbc.queryForList("SELECT nick FROM orders"); }
}
"""
NAME_ID, TO_ID = "column.db/shop/orders::receiver_name", "column.db/shop/delivery_score::receiver"


@needs_parsers
class TestInAWiki(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.template = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        kb = str(cls.template / "kb")
        assert run(init.main, "--kb", kb, "--pack", str(ROOT / "packs" / "code-repo"))[0] == 0
        for name, files, settings in (("api", {"src/Scores.java": CODE}, {}), ("db", {"V1.sql": TABLES}, {"ddl": {"schema": "shop"}})):
            (cls.template / name).mkdir()
            git(cls.template / name, "init", "-b", "main")
            commit(cls.template / name, files)
            done = run(add_source.main, name, f"../{name}", "--kb", kb, "--kind", "code", "--branch", "main", "--settings", json.dumps(settings))
            assert done[0] == 0, done
        cls.draw(cls.template / "kb")
        gap = next(n["id"] for n in WikiCodec().read(f"{kb}/dumps").table("node") if n["type"] == "gap" and json.loads(n["attrs_json"]).get("base"))
        row = {"id": "bind.api/db%3Adefault", "type": "binding", "label": "db:default", "summary": "", "origin": "agent", "confidence": "heuristic",
               "attrs_json": json.dumps({"client": "api", "base": "db:default", "server": "db"})}
        done = run(record.main, "node", "--kb", kb, "--json", json.dumps(row), "--gap", gap, *sourced.of_gap(Path(kb), gap))
        assert done[0] == 0, done
        cls.draw(cls.template / "kb")

    @staticmethod
    def draw(kb: Path, *args: str) -> str:
        done = run(ddl.main, "--kb", str(kb), *args)
        assert done[0] == 0, done
        return done[1] + done[2]

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(self.template, self.root, dirs_exist_ok=True)
        self.kb = self.root / "kb"

    def follow(self, *columns: str) -> None:
        write_follow(self.kb, columns)

    def bytes(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in (self.kb / "dumps").iterdir()}

    def values(self) -> dict[tuple[str, str, str], dict]:
        """(function, relation, column) -> what the row says, and the word at each line."""
        rows = WikiCodec().read(str(self.kb / "dumps"))
        cited: dict[str, list[tuple[int, str]]] = {}
        for e in rows.table("evidence"):
            at = json.loads(e["locator_json"])
            cited.setdefault(e["row_key"], []).append((at.get("line", 0), at.get("said", "")))
        return {
            (e["src"].rpartition(".")[2].partition("(")[0], e["rel"], e["dst"]):
            {**json.loads(e["attrs_json"]), "at": sorted(cited[f"edge:{e['src']}|{e['rel']}|{e['dst']}"]), "grade": e["confidence"]}
            for e in rows.table("edge") if e["rel"] in (USES_VALUE, SETS_VALUE)}

    def test_a_followed_column_has_its_rows_and_another_none(self) -> None:
        self.assertEqual(self.values(), {})
        self.follow(NAME_ID)
        self.assertIn("uses_value=3 sets_value=2", self.draw(self.kb))
        grade = {"grade": "heuristic"}  # nobody has reviewed yet which database the code speaks to
        self.assertEqual(self.values(), {
            ("fill", USES_VALUE, NAME_ID): {"if_empty": ROW_LEFT_OUT, "at": [(4, ROW_LEFT_OUT)], **grade},
            ("fill", SETS_VALUE, TO_ID): {"if_empty": ROW_LEFT_OUT, "from": json.dumps([NAME_ID]), "at": [(4, ROW_LEFT_OUT)], **grade},
            ("names", USES_VALUE, NAME_ID): {"if_empty": REPLACED, "at": [(5, REPLACED)], **grade},
            ("both", USES_VALUE, NAME_ID): {"if_empty": DIFFERS, "at": [(7, PASSED_ON), (8, ROW_LEFT_OUT)], **grade},
            ("save", SETS_VALUE, NAME_ID): {"if_empty": PASSED_ON, "at": [(10, PASSED_ON)], **grade},
        })

    def test_a_second_run_changes_nothing(self) -> None:
        self.follow(NAME_ID)
        self.draw(self.kb)
        self.assertEqual(len(self.values()), 5)
        before = self.bytes()
        self.assertIn("unchanged", self.draw(self.kb))
        self.assertNotIn("unchanged", self.draw(self.kb, "--full"))
        self.assertEqual(self.bytes(), before)

    def test_a_column_that_leaves_the_list_takes_its_rows_with_it(self) -> None:
        def but_the_index(files: dict[str, bytes]) -> set[bytes]:
            return {line for name in ("node.sql", "edge.sql", "evidence.sql") for line in files[name].splitlines() if b"source_index" not in line}
        before = but_the_index(self.bytes())
        self.follow(NAME_ID, TO_ID)
        self.draw(self.kb)
        self.follow(TO_ID)
        self.draw(self.kb)
        self.assertEqual(set(self.values()), {("fill", SETS_VALUE, TO_ID)})
        self.follow()
        self.draw(self.kb)
        self.assertEqual(self.values(), {})
        self.assertEqual(but_the_index(self.bytes()), before)

    def test_a_definition_alone_changes_what_becomes_of_the_value(self) -> None:
        self.follow(NAME_ID)
        self.draw(self.kb)
        commit(self.root / "db", {"V1.sql": TABLES.replace("receiver_name VARCHAR(20)", "receiver_name VARCHAR(20) NOT NULL")})
        self.draw(self.kb)
        self.assertEqual(self.values()["save", SETS_VALUE, NAME_ID]["if_empty"], REFUSED)

    def test_a_column_that_no_definition_has_is_told(self) -> None:
        self.follow("column.db/shop/orders::receiver")
        self.assertIn("no table that was read has this column", self.draw(self.kb))
        self.assertEqual(self.values(), {})


@needs_parsers
class TestTheOption(TestInAWiki):
    """`map.py --follow`, without the language servers: the source needs a reason for that."""

    def setUp(self) -> None:
        super().setUp()
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as settings:
            settings.write('\n[fallback_ok]\napi = "a test without a language server"\ndb = "the same"\n')

    def map(self, *args: str) -> tuple[int, str]:
        done = run(map_cli.main, "--kb", str(self.kb), "--servers", "off", *args)
        return done[0], done[1] + done[2]

    def test_it_finds_the_column_by_its_name_and_keeps_it_in_the_list(self) -> None:
        before = self.bytes(), (self.kb / "kb.toml").read_bytes()
        code, said = self.map("--follow", "orders.receiver_name", "--dry-run")
        self.assertEqual((code, "uses_value=3 sets_value=2" in said), (0, True), said)
        self.assertEqual((self.bytes(), (self.kb / "kb.toml").read_bytes()), before)
        self.assertEqual(self.map("--follow", "orders.receiver_name")[0], 0)
        self.assertEqual(self.map("--follow", TO_ID)[0], 0)
        self.assertEqual(tomllib.loads((self.kb / "kb.toml").read_text(encoding="utf-8"))["values"], {"follow": [NAME_ID, TO_ID]})
        self.assertEqual(len(self.values()), 5)

    def test_a_name_that_is_no_column_changes_nothing(self) -> None:
        before = (self.kb / "kb.toml").read_bytes()
        for name in ("orders.receiver", "orders"):
            code, said = self.map("--follow", name)
            self.assertEqual((code, "is no column or item that is stored" in said), (1, True), said)
        self.assertEqual((self.kb / "kb.toml").read_bytes(), before)


for name in [n for n in vars(TestInAWiki) if n.startswith("test_")]:
    setattr(TestTheOption, name, None)  # they are run once


if __name__ == "__main__":
    unittest.main()

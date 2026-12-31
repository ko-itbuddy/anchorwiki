"""`map.py --follow` from the SQL text to the item that a screen reads, with the commands that a person runs. All code here is invented."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.follow_list import write_follow  # noqa: E402
from scripts import add_source, init, record  # noqa: E402
from scripts import map as map_cli  # noqa: E402
from test_map_kb import run  # noqa: E402
from test_map_write import commit, git  # noqa: E402
from test_table_access import needs_parsers  # noqa: E402
from tests import sourced  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402


API = """package shop; import org.springframework.web.bind.annotation.*;
@RestController
class Orders {
  private final org.springframework.jdbc.core.JdbcTemplate jdbc;
  @GetMapping("/orders")
  Order one() { jdbc.queryForList("SELECT receiver_name FROM orders"); return null; }
  @GetMapping("/carts")
  Cart cart() { return null; }
}
class Order { public String receiverName; public Object rest; public String nick; }
class Cart { public String receiverName; }
"""
WEB = """interface Order { receiverName: string; memo: string }
interface Cart { receiverName: string }
export async function show(): Promise<Order> { const res = await fetch('/orders'); return res.json(); }
export async function cart(): Promise<Cart> { const res = await fetch('/carts'); return res.json(); }
export interface Alone { receiverName: string }
"""
TABLES = "CREATE TABLE orders (id BIGINT NOT NULL PRIMARY KEY, receiver_name VARCHAR(20), nick VARCHAR(20)) ENGINE=InnoDB;\n"
NAME_ID = "column.db/shop/orders::receiver_name"
SENT, READ = "field.api/src/Orders.java::Order.receiverName response", "field.web/src/orders.ts::Order.receiverName response"


@needs_parsers
class TestInAWiki(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.template = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.kb = cls.template / "kb"
        kb = str(cls.kb)
        assert run(init.main, "--kb", kb, "--pack", str(ROOT / "packs" / "code-repo"))[0] == 0
        for name, files, settings in (("api", {"src/Orders.java": API}, {}), ("web", {"src/orders.ts": WEB}, {}), ("db", {"V1.sql": TABLES}, {"ddl": {"schema": "shop"}})):
            (cls.template / name).mkdir()
            git(cls.template / name, "init", "-b", "main")
            commit(cls.template / name, files)
            done = run(add_source.main, name, f"../{name}", "--kb", kb, "--kind", "code", "--branch", "main", "--settings", json.dumps(settings))
            assert done[0] == 0, done
        with (cls.kb / "kb.toml").open("a", encoding="utf-8") as config:
            config.write("\n[fallback_ok]\n" + "".join(f'{name} = "a test without a language server"\n' for name in ("api", "web", "db")))
        cls.draw(cls.kb)
        for client, base, server in (("web", "/", "api"), ("api", "db:default", "db")):
            gap = next(n["id"] for n in cls.read(cls.kb).table("node") if n["type"] == "gap" and json.loads(n["attrs_json"]).get("base") == base)
            row = {"id": f"bind.{client}/{base.replace(':', '%3A')}", "type": "binding", "label": base, "summary": "", "origin": "agent",
                   "confidence": "heuristic", "attrs_json": json.dumps({"client": client, "base": base, "server": server})}
            done = run(record.main, "node", "--kb", kb, "--json", json.dumps(row), "--gap", gap, *sourced.of_gap(Path(kb), gap))
            assert done[0] == 0, done
        cls.draw(cls.kb)

    @staticmethod
    def draw(kb: Path, *args: str) -> str:
        done = run(map_cli.main, "--kb", str(kb), "--servers", "off", *args)
        assert done[0] == 0, done
        return done[1] + done[2]

    @staticmethod
    def read(kb: Path):
        return WikiCodec().read(str(kb / "dumps"))

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(self.template, self.root, dirs_exist_ok=True)
        self.kb = self.root / "kb"

    def bytes(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in (self.kb / "dumps").iterdir()}

    def fields(self) -> set[str]:
        return {n["id"] for n in self.read(self.kb).table("node") if n["type"] == "field"}

    def same(self) -> dict[tuple[str, str], str]:
        return {(e["src"], e["dst"]): e["confidence"] for e in self.read(self.kb).table("edge") if e["rel"] == "same_value"}

    def open(self) -> list[dict]:
        return [a for n in self.read(self.kb).table("node") if n["type"] == "gap" and (a := json.loads(n["attrs_json"]))["reason"] == "field-untyped"]

    def test_only_the_request_of_a_followed_column_ties_two_items(self) -> None:
        self.assertEqual((self.fields(), self.same(), self.open()), (set(), {}, []))
        said = self.draw(self.kb, "--follow", "orders.receiver_name")
        self.assertEqual(self.same(), {(SENT, READ): "heuristic"}, said)  # nobody has reviewed yet which server the address is
        self.assertFalse([one for one in self.fields() if "Cart" in one or "Alone" in one])
        self.assertIn("rest", " ".join(a["raw"] for a in self.open()))
        cited = [json.loads(e["locator_json"]) for e in self.read(self.kb).table("evidence") if e["row_key"] == f"edge:{SENT}|same_value|{READ}"]
        self.assertEqual([(c["path"], c["line"]) for c in cited], [("src/orders.ts", 3), ("src/Orders.java", 10), ("src/orders.ts", 1)])

    def test_an_item_can_be_followed_and_without_a_server_its_uses_stay_open(self) -> None:
        self.draw(self.kb, "--follow", "orders.receiver_name")
        self.draw(self.kb, "--follow", SENT)
        left = [a for n in self.read(self.kb).table("node") if n["type"] == "gap" and (a := json.loads(n["attrs_json"]))["reason"] == "field-use-open"]
        self.assertEqual({tuple(json.loads(a["candidates"])) for a in left}, {(SENT,), (READ,)})
        before = self.bytes()
        self.draw(self.kb, "--full")
        self.assertEqual(self.bytes(), before)

    def test_a_second_run_changes_nothing_and_a_changed_source_is_read_again(self) -> None:
        self.draw(self.kb, "--follow", "orders.receiver_name")
        before = self.bytes()
        self.draw(self.kb)
        self.assertEqual(self.bytes(), before)
        self.draw(self.kb, "--full")
        self.assertEqual(self.bytes(), before)
        commit(self.root / "web", {"src/orders.ts": WEB.replace("{ receiverName: string; memo", "{ receiver: string; memo")})
        self.draw(self.kb)
        self.assertEqual(self.same(), {})
        self.assertNotIn(READ, self.fields())
        self.assertIn(SENT, self.fields())

    def test_what_is_no_longer_followed_goes(self) -> None:
        def but_the_index(files: dict[str, bytes]) -> set[bytes]:
            return {line for name in ("node.sql", "edge.sql", "evidence.sql") for line in files[name].splitlines() if b"source_index" not in line}
        before = but_the_index(self.bytes())
        for _ in range(2):
            write_follow(self.kb, [NAME_ID])
            self.draw(self.kb)
            self.assertEqual(set(self.same()), {(SENT, READ)})
            write_follow(self.kb, [])
            self.draw(self.kb)
            self.assertEqual(but_the_index(self.bytes()), before)


if __name__ == "__main__":
    unittest.main()

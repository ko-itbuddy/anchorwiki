"""Parameter names, their types and the return type of every function: read from the code, stored, and shown beside it."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "scripts"), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.analyzer.python_ast import PythonAstAnalyzer  # noqa: E402
from gungye_wiki.adapters.call_graph.reader import _Given  # noqa: E402
from gungye_wiki.domain.model import Source  # noqa: E402
from gungye_wiki.adapters.call_graph.sites import parse_code  # noqa: E402
from tests.living_codec import passages_here, WikiCodec  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.application import map_kb_uc  # noqa: E402
from gungye_wiki.application.gateway import record_row  # noqa: E402
from gungye_wiki.domain import signatures  # noqa: E402
from gungye_wiki.domain.row_hash import compute_row_sha256  # noqa: E402
from gungye_wiki.domain.signatures import one_per_name, shown  # noqa: E402
from scripts import add_source, answer, promote, review  # noqa: E402
from test_map_kb import KbCase, run  # noqa: E402
from test_map_write import PACK, commit, git  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402
from tests.hashes import read_of  # noqa: E402

HIDDEN = "not-to-be-stored"


def read(path: str, text: str, grammar: str = "") -> dict[str, object]:
    """Qualified name -> the stored signature as data, or None when it was not read."""
    symbols = [d.symbol for d in parse_code(path, text, grammar).definitions]
    return {s.qualname: json.loads(s.signature) if s.signature else None for s in one_per_name(symbols)}


def param(name: str, kind: str = "", **marks: bool) -> dict[str, object]:
    return {"name": name, **({"type": kind} if kind else {}), **marks}


class Python(unittest.TestCase):
    CODE = (
        "class Price:\n"
        "    def of(self, cents: int, text: str = '" + HIDDEN + "', *more: str, flag=None, **rest) -> 'Price':\n"
        "        return self\n"
        "    @staticmethod\n"
        "    def zero(self):\n"
        "        return 0\n"
        "    def empty(cls):\n"
        "        return 1\n"
        "def wired(pool: Annotated[Pool, Depends('" + HIDDEN + "')], limit: constr(regex='" + HIDDEN + "') = None):\n"
        "    return pool\n"
        "def late(a: \"Annotated[str, Query(default='" + HIDDEN + "')]\"):\n"
        "    return a\n"
    )

    def both(self, text: str) -> list[dict[str, object]]:
        """What each of the two Python readers says."""
        facts = PythonAstAnalyzer(_Given({"a.py": text})).analyze(Source(name="", kind="", location=""), "", ["a.py"])[0]
        other = {s.qualname: json.loads(s.signature) if s.signature else None for s in one_per_name(facts.symbols) if s.kind == "function"}
        mapped = {name: value for name, value in read("a.py", text).items() if name in other}
        return [mapped, other]

    def test_both_readers_say_the_same(self) -> None:
        for found in self.both(self.CODE):
            self.assertEqual(found["Price.of"], {"params": [
                param("cents", "int"), param("text", "str", optional=True), param("more", "str", variadic=True),
                param("flag", optional=True), param("rest", variadic=True, keywords=True)], "returns": "'Price'"})
            self.assertEqual(found["Price.zero"], {"params": [param("self")]})
            self.assertEqual(found["Price.empty"], {"params": []})
            self.assertEqual(found["wired"], {"params": [param("pool", "Pool"), param("limit", "constr(…)", optional=True)]})
            self.assertEqual(found["late"], {"params": [param("a", "'str'")]})
            self.assertNotIn(HIDDEN, json.dumps(found))

    def test_overloads_cite_the_body_and_are_counted(self) -> None:
        text = (
            "@overload\ndef of(a: int) -> int: ...\n@overload\ndef of(a: str) -> str: ...\n"
            "def of(a):\n    return a\n"
        )
        for found in self.both(text):
            self.assertEqual(found["of"], {"params": [param("a")], "overloads": 2})
        chosen = one_per_name([d.symbol for d in parse_code("a.py", text, "").definitions])
        self.assertEqual([s.line for s in chosen], [5])


@NEEDS_PARSERS
class OtherLanguages(unittest.TestCase):
    def test_java(self) -> None:
        found = read("A.java", (
            "class Price {\n"
            "  Price of(@RequestParam(defaultValue = \"" + HIDDEN + "\") final String text, java.util.List<@NotNull Order> a,\n"
            "           int b[], String... more) { return this; }\n"
            "  void none() {}\n"
            "  Price(int cents) {}\n"
            "}\n"
            "record Money(int cents) { Money { } }\n"
        ), "java")
        self.assertEqual(found["Price.of(String,List,int[],String[])"], {"params": [
            param("text", "String"), param("a", "java.util.List<Order>"), param("b", "int[]"),
            param("more", "String", variadic=True)], "returns": "Price"})
        self.assertEqual(found["Price.none()"], {"params": [], "returns": "void"})
        self.assertEqual(found["Price.Price(int)"], {"params": [param("cents", "int")]})
        self.assertEqual(found["Money.Money(int)"], {"params": [param("cents", "int")]})
        self.assertNotIn(HIDDEN, json.dumps(found))

    def test_typescript(self) -> None:
        found = read("a.ts", (
            "export function load(this: Window, id: number, q?: string, size = '" + HIDDEN + "', ...rest: string[]): Promise<Order> {}\n"
            "const pick = ({id, text = '" + HIDDEN + "', deep: {more = '" + HIDDEN + "'}}: Props = {id: '" + HIDDEN + "'},\n"
            "              [first, second = '" + HIDDEN + "']) => id;\n"
            "const one = x => x;\n"
            "class Price {\n"
            "  of(@Query('" + HIDDEN + "') cents: number /* " + HIDDEN + " */): Price;\n"
            "  of(text: string): Price;\n"
            "  of(value: any): Price { return this; }\n"
            "}\n"
        ), "typescript")
        self.assertEqual(found["load"], {"params": [
            param("id", "number"), param("q", "string", optional=True), param("size", optional=True),
            param("rest", "string[]", variadic=True)], "returns": "Promise<Order>"})
        self.assertEqual(found["pick"], {"params": [
            param("{id, text, more}", "Props", optional=True), param("[first, second]")]})
        self.assertEqual(found["one"], {"params": [param("x")]})
        self.assertEqual(found["Price.of"], {"params": [param("value", "any")], "returns": "Price", "overloads": 2})
        self.assertNotIn(HIDDEN, json.dumps(found))

    def test_javascript(self) -> None:
        found = read("a.js", "function save(order, when = '" + HIDDEN + "', ...rest) {}\nfunction none() {}\n", "tsx")
        self.assertEqual(found["save"], {"params": [param("order"), param("when", optional=True), param("rest", variadic=True)]})
        self.assertEqual(found["none"], {"params": []})

    def test_php(self) -> None:
        found = read("a.php", (
            "<?php\nclass Price {\n"
            "  public function __construct(private int $cents = 7) {}\n"
            "  public function of(#[Sensitive('" + HIDDEN + "')] ?string $text = '" + HIDDEN + "', int|float &$sum = 0, ...$more): ?Price {}\n"
            "}\n"
        ), "php")
        self.assertEqual(found["Price.__construct"], {"params": [param("$cents", "int", optional=True)]})
        self.assertEqual(found["Price.of"], {"params": [
            param("$text", "?string", optional=True), param("$sum", "int|float", optional=True),
            param("$more", variadic=True)], "returns": "?Price"})
        self.assertNotIn(HIDDEN, json.dumps(found))


class Shown(unittest.TestCase):
    def test_the_line_of_an_answer(self) -> None:
        stored = json.dumps({"params": [
            param("cents", "int"), param("more", "String", variadic=True), param("flag", optional=True)], "returns": "Price"})
        self.assertEqual(shown("Price.of(int,String[],boolean)", stored), "Price.of(int cents, String... more, flag?): Price")
        self.assertEqual(shown("Price.none", '{"params":[]}'), "Price.none()")
        self.assertEqual(shown("of", '{"params":[{"name":"a"}],"overloads":2}'), "of(a) (+2 overloads)")
        self.assertEqual(shown("Price.of", ""), "")


@NEEDS_PARSERS
class Stored(KbCase):
    TOOL = "def price_of(cents: int, password: str = '" + HIDDEN + "') -> int:\n    return cents\ndef total():\n    return price_of(1)\n"
    OF = "fn.tool/money.py::price_of"

    def setUp(self) -> None:
        super().setUp()
        (self.root / "tool").mkdir()
        git(self.root / "tool", "init", "-b", "main")
        commit(self.root / "tool", {"money.py": self.TOOL})
        done = run(add_source.main, "tool", "../tool", "--kb", str(self.kb), "--kind", "code", "--branch", "main", "--settings", "{}")
        self.assertEqual(done[0], 0, done)

    def rows(self):
        return WikiCodec().read(self.dumps)

    def stored(self, node_id: str) -> dict[str, object] | None:
        said = json.loads(self.rows().get("node", (node_id,))["attrs_json"]).get("signature")
        return json.loads(said) if said else None

    def dumped(self) -> str:
        return "".join(p.read_text(encoding="utf-8") for p in sorted(Path(self.dumps).rglob("*.sql"))) + passages_here(Path(self.dumps).parent)

    def map_without_the_field(self) -> None:
        """The wiki as a program that knows no signature leaves it."""
        with mock.patch.object(map_kb_uc, "stores", lambda _: False), mock.patch.object(signatures, "stores", lambda _: False):
            self.map()

    def time_lines(self) -> list[str]:
        return [line for line in (Path(self.dumps) / "row_time.sql").read_text(encoding="utf-8").splitlines() if self.OF in line]

    def age(self) -> None:
        """Every time set far back, so that a new one shows."""
        times = Path(self.dumps) / "row_time.sql"
        text = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", "2020-01-01T00:00:00Z", times.read_text(encoding="utf-8"))
        times.write_text(text, encoding="utf-8", newline="\n")

    def test_a_map_stores_it_and_an_answer_shows_it(self) -> None:
        self.map()
        self.assertEqual(self.stored(self.OF), {"params": [param("cents", "int"), param("password", "str", optional=True)], "returns": "int"})
        self.assertEqual(self.stored("fn.tool/money.py::total"), {"params": []})
        self.assertNotIn(HIDDEN, self.dumped())
        done = run(answer.main, "price_of", "--kb", str(self.kb))
        self.assertEqual(done[0], 0, done)
        self.assertIn("price_of(int cents, str password?): int", done[1])

    def test_a_confirmed_function_stays_confirmed_and_keeps_its_times(self) -> None:
        self.map_without_the_field()
        key = f"node:{self.OF}"
        for command, args in ((review.main, ("add", "--row", key, *read_of(self.kb, key), "--verdict", "pass", "--reason", "read")),
                              (promote.main, (key,))):
            done = run(command, *args, "--kb", str(self.kb))
            self.assertEqual(done[0], 0, done)
        self.age()
        self.assertNotIn("signature", self.dumped())
        before = self.time_lines()
        self.assertTrue(before)
        self.map()
        row = self.rows().get("node", (self.OF,))
        self.assertEqual(row["confidence"], "confirmed")
        self.assertIsNotNone(self.stored(self.OF))
        self.assertEqual(self.time_lines(), before)
        rows = self.rows()
        evidence = [e for e in rows.table("evidence") if e["row_key"] == key]
        self.assertIn(compute_row_sha256("node", row, evidence), {r["row_sha256"] for r in rows.table("review") if r["row_key"] == key})

    def test_a_hand_cannot_write_it(self) -> None:
        self.map()
        codec = WikiCodec()
        row = dict(self.rows().get("node", (self.OF,)), origin="agent", confidence="heuristic", summary="The price in cents")
        row.pop("uid", None)
        had = json.loads(row["attrs_json"])
        other = json.dumps({**had, "signature": '{"params":[]}'})
        done = record_row(codec, self.dumps, PACK, faults_of, "node", {**row, "attrs_json": other})
        self.assertFalse(done.ok)
        self.assertIn("signature", done.error)
        new = {**row, "id": "fn.tool/money.py::made_up", "attrs_json": json.dumps({**had, "symbol": "made_up"})}
        self.assertFalse(record_row(codec, self.dumps, PACK, faults_of, "node", new).ok)
        without = json.dumps({k: v for k, v in had.items() if k != "signature"})
        done = record_row(codec, self.dumps, PACK, faults_of, "node", {**row, "attrs_json": without})
        self.assertTrue(done.ok, done.error)
        self.assertEqual(json.dumps(self.stored(self.OF)), json.dumps(json.loads(had["signature"])))


if __name__ == "__main__":
    unittest.main()

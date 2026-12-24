"""Parameter names, their types and the return type of every function: read from the code."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "scripts"), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.analyzer.python_ast import PythonAstAnalyzer  # noqa: E402
from kagkit.adapters.call_graph.reader import _Given, _Named  # noqa: E402
from kagkit.adapters.call_graph.sites import parse_code  # noqa: E402
from kagkit.domain.signatures import one_per_name  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402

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
        facts = PythonAstAnalyzer(_Given({"a.py": text})).analyze(_Named(), "", ["a.py"])[0]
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


if __name__ == "__main__":
    unittest.main()

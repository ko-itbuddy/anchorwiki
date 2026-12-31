"""Requests of a common function that gets the options of the call and passes them on."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from gungye_wiki.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from gungye_wiki.domain.route_map import MapConfig, show_path  # noqa: E402
from gungye_wiki.ports.lsp import Place  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402

SEND = """export const LISTS = { orders: "/orders" };
export const ITEMS = "/items";
export const send = (url, options) => requestFetch(url, options);
export function requestFetch(url, options, done) {
  %s
  return fetch("/api" + url, options).then(done);
}
export default requestFetch;
"""
KEEPS = 'if (!options["cache"]) {\n    options = { ...options, cache: "no-store" };\n  }'
SCREEN = """import * as Net from "@/api/send";
export function Orders() {
  const save = () => {
    %s
  };
}
"""


@NEEDS_PARSERS
class TestPassedOptions(unittest.TestCase):
    def read(self, body: str, inside: str = KEEPS, reader: TsCallReader | None = None):
        return (reader or TsCallReader()).read(
            "web", {"src/api/send.js": SEND % inside, "src/pages/Orders.jsx": SCREEN % body}, MapConfig())

    def shown(self, body: str, inside: str = KEEPS) -> tuple[list[str], list[tuple[str, int]]]:
        read = self.read(body, inside)
        gaps = [(g.reason, g.line) for g in read.gaps if g.file == "src/pages/Orders.jsx"]
        return [f"{c.verb} {show_path(c.path)}" for c in read.calls], gaps

    def test_a_function_reached_through_the_whole_module(self) -> None:
        for body, wanted in (
            ('const o = { method: "POST", body: "x" }; Net.requestFetch("/orders", o, (r) => r);', "POST"),
            ('Net.requestFetch("/orders", { method: "DELETE" });', "DELETE"),
            ('Net.requestFetch("/orders", {});', "GET"),
            ('Net.send("/orders", { method: "PUT" });', "PUT"),
            ('Net.default("/orders", { method: "PUT" });', "PUT"),
            ('Net.requestFetch(Net.LISTS.orders, { method: "PUT" });', "PUT"),
        ):
            with self.subTest(body):
                self.assertEqual(self.shown(body), ([f"{wanted} /api/orders"], []))
        self.assertEqual(self.shown('Net.requestFetch(Net.ITEMS + "/1", {});'), (["GET /api/items/1"], []))

    def test_the_call_stands_at_the_screen(self) -> None:
        call = self.read('Net.requestFetch("/orders", {});').calls[0]
        self.assertEqual((call.file, call.line, call.function), ("src/pages/Orders.jsx", 4, "Orders.save"))

    def test_a_method_that_depends_on_the_way_is_left_open(self) -> None:
        for body in (
            'let o = {}; if (a) { o = { method: "POST" }; } else { o = { method: "PUT" }; }\n    Net.requestFetch("/orders", o);',
            'let o; if (a) { o = { method: "POST" }; } else { o = { method: "PUT" }; }\n    Net.requestFetch("/orders", o);',
            'const o = make();\n    Net.requestFetch("/orders", o);',
            'const o = { method: mode.method };\n    Net.requestFetch("/orders", o);',
        ):
            with self.subTest(body):
                calls, gaps = self.shown(body)
                self.assertEqual((calls, [line for _, line in gaps]), ([], [5]))
        same = 'let o; if (a) { o = { method: "PUT", body: 1 }; } else { o = { method: "PUT" }; }\n    Net.requestFetch("/orders", o);'
        self.assertEqual(self.shown(same), (["PUT /api/orders"], []))

    def test_what_the_common_function_does_with_the_options(self) -> None:
        call = 'Net.requestFetch("/orders", { method: "PUT" });'
        for inside in (
            "",
            'options.cache = "no-store";',
            'options = { method: "GET", ...options };',
            'options.method = options.method || "GET";',
        ):
            with self.subTest(inside):
                self.assertEqual(self.shown(call, inside), (["PUT /api/orders"], []))
        for inside in ('options = { ...options, method: "POST" };', 'options.method = "POST";'):
            with self.subTest(inside):
                self.assertEqual(self.shown(call, inside), (["POST /api/orders"], []))
        for inside in (
            'if (old) { options = { ...options, method: "POST" }; }',
            'if (old) { options.method = "POST"; }',
            "options = { ...options, ...more };",
            "options = signed(options);",
        ):
            with self.subTest(inside):
                calls, gaps = self.shown(call, inside)
                self.assertEqual(calls, [])
                self.assertTrue(gaps)

    def test_a_function_that_makes_the_query(self) -> None:
        for body, found in (
            ("return `?${new URLSearchParams(p)}`;", True),
            ('return "?page=" + p;', True),
            ('if (p) { return "?a=" + p; } return "?b=1";', True),
            ('if (p) { return "/all"; } return "?b=1";', False),
            ("return p;", False),
            ('if (p) { return; } return "?b=1";', False),
        ):
            with self.subTest(body):
                inside = f"const list = (p) => {{ {body} }}; " + 'Net.requestFetch("/orders" + list(1), {});'
                calls, gaps = self.shown(inside)
                self.assertEqual((calls, bool(gaps)), (["GET /api/orders"], False) if found else ([], True))
        self.assertEqual(self.shown('const list = (p) => `?p=${p}`; Net.requestFetch("/orders" + list(1), {});'),
                         (["GET /api/orders"], []))

    def test_a_name_that_is_not_the_module(self) -> None:
        self.assertEqual(self.shown('const run = (Net) => Net.requestFetch("/orders", {});')[0], [])
        self.assertEqual(self.shown('Net.missing("/orders", {});')[0], [])

    def test_a_server_that_names_the_function(self) -> None:
        source = SEND % KEEPS

        class Session:
            def definition(self, file: str, row: int, column: int) -> list[Place]:
                if (file, row, column) != ("src/pages/Orders.jsx", 3, 8):
                    return []
                at = next(i for i, text in enumerate(source.splitlines()) if "function requestFetch" in text)
                return [Place("src/api/send.js", at, 16, 28)]

        class Servers:
            def open(self, *given: object) -> Session:
                return Session()

            def done(self, session: Session) -> None:
                pass

        read = self.read('Net.requestFetch("/orders", { method: "PUT" });', reader=TsCallReader(Servers()))
        self.assertEqual([f"{c.verb} {show_path(c.path)}" for c in read.calls], ["PUT /api/orders"])


if __name__ == "__main__":
    unittest.main()

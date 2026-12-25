"""A call inside a function without a name belongs to what the function is given to, and where that is not known the answer says so."""

from __future__ import annotations

import unittest
from dataclasses import replace

import tests  # noqa: F401  (settings of the test run)
from kagkit.adapters.call_graph.sites import parse_code
from kagkit.adapters.route_map.express_routes import ExpressRouteReader
from kagkit.adapters.route_map.laravel_routes import LaravelRouteReader
from kagkit.application.map_write_uc import _for_pack
from kagkit.domain.code_map import CodeMap, CodePlace, MapGap
from kagkit.domain.route_map import MapConfig
from kagkit.domain.writer_rules import CALLER_UNKNOWN
from tests.test_map_kb import NEEDS_PARSERS, PACK, KbCase, commit, fetch, query, run

EXPRESS = "const express = require('express');\nconst app = express();\n"
SAVE = "function saveOrder(order) { return order; }\n"
SAVES = "fn.api/src/app.js::saveOrder"
LIST, ONE = "route.api/GET /v1/orders", "route.api/GET /v1/orders/{}"


@NEEDS_PARSERS
class InTheCode(unittest.TestCase):
    def around(self, code: str, name: str = "a.ts", grammar: str = "typescript") -> list[tuple[str, int]]:
        return [(site.caller, len(site.nameless)) for site in parse_code(name, code, grammar).sites if site.name == "save"]

    def test_the_functions_without_a_name_around_a_call(self) -> None:
        for code, wanted in (
            ("on('x', () => save());", ("", 1)),
            ("on('x', function (a) { a.map((b) => save(b)); });", ("", 2)),
            ("save();", ("", 0)),
            ("(async () => { save(); })();", ("", 0)),  # it runs where it is written
            ("on('x', () => { function inner() { save(); } });", ("inner", 0)),
        ):
            with self.subTest(code):
                self.assertEqual(self.around(code), [wanted])
        for code in ("<?php on('x', function () { save(); });", "<?php on('x', fn () => save());"):
            with self.subTest(code):
                self.assertEqual(self.around(code, "a.php", "php"), [("", 1)])
        self.assertEqual(self.around("on('x', lambda: save())\n", "a.py", ""), [("", 1)])

    def test_a_route_says_which_functions_are_given_to_it(self) -> None:
        for code, given, own in (
            ("app.post('/x', async (req, res) => {});", 1, 0),
            ("app.post('/x', function (req, res) {});", 1, 0),
            ("app.post('/x', (req, res, next) => next(), (req, res) => {});", 2, 0),
            ("app.post('/x', [(req, res, next) => next()], asyncHandler(async (req, res) => {}));", 2, 0),
            ("app.route('/x').post((req, res) => {});", 1, 0),
            ("const list = catchAsync(async (req, res) => {});\napp.post('/x', list);", 0, 1),
        ):
            with self.subTest(code):
                route = ExpressRouteReader().read("api", {"app.js": EXPRESS + code}, MapConfig()).routes[0]
                self.assertEqual((len(route.nameless), len(route.handler_nameless)), (given, own))

    def test_a_route_of_laravel_and_the_call_mean_the_same_function(self) -> None:
        for given in ("function () { save(); }", "fn () => save()", "static function () { save(); }"):
            code = f"<?php\nRoute::prefix('a')->group(function () {{\n    Route::get('x', {given})->name('x');\n}});\n"
            with self.subTest(given):
                route = LaravelRouteReader().read("shop", {"routes/web.php": code}, MapConfig()).routes[0]
                site = next(site for site in parse_code("routes/web.php", code, "php").sites if site.name == "save")
                self.assertEqual((route.nameless, len(site.nameless)), ((("routes/web.php", *site.nameless[-1]),), 2))

    def test_a_pack_without_the_reason_still_tells_such_a_call(self) -> None:
        file = CodePlace("api", "a.js", "", 1, 1)
        gap = MapGap(file, 3, 3, "caller", CALLER_UNKNOWN, "calls", raw="save", candidates=("fn.api/a.js::save",))
        for reasons, wanted in ((PACK.gap_reasons, CALLER_UNKNOWN), ({"call-unresolved": "tool"}, "call-unresolved")):
            found = _for_pack(CodeMap((), gaps=(gap,)), replace(PACK, gap_reasons=reasons))[0]
            self.assertEqual([one.reason for one in found.gaps], [wanted])


class InAnAnswer(KbCase):
    def breaks(self, app: str, **more: str) -> str:
        """What is said of `saveOrder` when it goes, from the code to the answer."""
        (self.root / "api" / "src/main/java/Orders.java").unlink()
        commit(self.root / "api", {"src/app.js": EXPRESS + SAVE + app, **{f"src/{name}.js": text for name, text in more.items()}})
        self.map()
        self.bind(at="src/app.js:1")
        self.map()
        return self.said()

    def said(self) -> str:
        self.assertEqual(run(fetch.main, "--kb", str(self.kb))[0], 0)
        code, out, err = run(query.main, "saveOrder 지우면 어디가 깨져?", "--kb", str(self.kb))
        self.assertEqual(code, 0, out + err)
        self.assertIn("[breaks]", out, err)
        return out.partition("[breaks]")[2]

    def test_the_api_and_the_screen_behind_a_handler_without_a_name(self) -> None:
        said = self.breaks("app.get('/orders', async (req, res) => saveOrder(req.body));\napp.get('/orders/:id', (req, res) => {});\n")
        self.assertIn("APIs 1", said)
        self.assertIn("orders.ts::list", said)
        self.assertNotIn("orders.ts::one", said)
        self.assertNotIn("without a name", said)
        self.assertEqual({one for one in self.edges("routes") if one[1] == SAVES}, {(LIST, SAVES)})
        self.assertFalse([one for one in self.edges("calls") if one[1] == SAVES])
        # Another address makes the map read the routes again, and not the calls: they still belong to the route.
        commit(self.root / "web", {"src/more.ts": "export function more() {\n  return fetch(`${API_URL}/orders`);\n}\n"})
        self.map()
        self.assertEqual({one for one in self.edges("routes") if one[1] == SAVES}, {(LIST, SAVES)})
        self.assertIn("more.ts::more", self.said())

    def test_every_way_to_give_a_function_without_a_name(self) -> None:
        self.breaks("const { list } = require('./orders');\napp.get('/orders', (req, res, next) => { saveOrder(1); next(); }, list);\n"
                    "app.get('/orders/:id', asyncHandler(async function (req, res) { [1].map((n) => saveOrder(n)); }));\n",
                    orders="function load() {}\nexports.list = async (req, res) => { load(); };\n")
        self.assertLessEqual({(LIST, SAVES), (ONE, SAVES), (LIST, "fn.api/src/orders.js::list")}, self.edges("routes").keys())
        self.assertIn(("fn.api/src/orders.js::list", "fn.api/src/orders.js::load"), self.edges("calls"))
        self.assertEqual(self.gaps("caller-unknown"), [])

    def test_a_function_that_nothing_is_known_to_run_is_told_with_its_line(self) -> None:
        said = self.breaks("app.get('/orders', (req, res) => {});\nqueue.process('save', async (job) => saveOrder(job.data));\n")
        self.assertIn("1 call(s) of one of these in a function without a name, of which it is not known what runs it: api:src/app.js:5", said)
        self.assertNotIn("registered code source(s) were read", said)

    def test_a_call_that_runs_when_the_file_is_loaded_is_an_end(self) -> None:
        said = self.breaks("app.get('/orders', (req, res) => {});\nsaveOrder(1);\n")
        self.assertIn("other ends 1", said)
        self.assertNotIn("without a name", said)


if __name__ == "__main__":
    unittest.main()

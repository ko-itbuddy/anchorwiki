"""A call inside a function without a name belongs to what the function is given to, and where that is not known the answer says so."""

from __future__ import annotations

import json
import unittest
from dataclasses import replace

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.adapters.call_graph.sites import parse_code
from gungye_wiki.adapters.route_map.express_routes import ExpressRouteReader
from gungye_wiki.adapters.route_map.laravel_routes import LaravelRouteReader
from gungye_wiki.application.map_write_uc import _for_pack
from gungye_wiki.domain.code_map import CodeMap, CodePlace, MapGap
from gungye_wiki.domain.nameless import name_of
from gungye_wiki.domain.route_map import MapConfig
from gungye_wiki.domain.row_hash import format_row_key
from gungye_wiki.domain.writer_rules import CALLER_UNKNOWN
from scripts import add_source, ddl
from tests.test_map_kb import FALLBACK, NEEDS_PARSERS, PACK, KbCase, check, commit, fetch, git, query, run

EXPRESS = "const express = require('express');\nconst app = express();\n"
SAVE = "function saveOrder(order) { return order; }\n"
SAVES = "fn.api/src/app.js::saveOrder"
LIST, ONE = "route.api/GET /v1/orders", "route.api/GET /v1/orders/{}"
GIVEN = "fn.api/src/app.js::"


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

    def named(self, code: str) -> list[str]:
        return [one.name for one in ExpressRouteReader().read("api", {"app.js": EXPRESS + code}, MapConfig()).nameless]

    def test_a_function_is_called_by_the_statement_that_registers_it(self) -> None:
        for code, wanted in (
            ("app.post('/x',\n    async (req, res) => {});", ["app.post('/x', async (req, res)"]),
            ("app.post('/x', async (req, res) => save());", ["app.post('/x', async (req, res)"]),
            ("app.post('/x', function (req, res) {});", ["app.post('/x', function (req, res)"]),
            ("app.post('/x', (req, res, next) => next(), (req, res) => {});", ["app.post('/x', (req, res, next)", "app.post('/x', (req, res, next) => {}, (req, res)"]),
            ("app.post('/x', [check, asyncHandler(async (req, res) => {})]);", ["app.post('/x', [check, asyncHandler(async (req, res)"]),
            ("app.route('/x').get((req, res) => {}).post((req, res) => {});", ["app.route('/x').get((req, res)", "app.route('/x').get((req, res) => {}).post((req, res)"]),
            ("app.get('/x', (req, res) => {});\napp.get('/x', (req, res) => {});", ["app.get('/x', (req, res)", "app.get('/x', (req, res) (2)"]),
            ("app.get(made(), (req, res) => {});", ["app.get(made(), (req, res)"]),  # its address is not known, the function is
            ("const list = catchAsync(async (req, res) => {});\napp.post('/x', list);", ["list"]),
        ):
            with self.subTest(code):
                self.assertEqual(self.named(code), wanted)
                self.assertEqual(self.named("// one more line\n" + code), wanted)

    def test_a_long_name_and_one_with_a_key_are_shortened(self) -> None:
        long = name_of("app.get('/" + "x" * 200 + "', (req, res) =>")
        self.assertEqual((len(long) <= 120, long[:12]), (True, "app.get('/xx"))
        token = "ghp_" + "a1B2" * 9
        self.assertNotIn(token, name_of(f"app.get('/x', only('{token}'), (req, res) =>"))

    def test_a_route_of_laravel_and_the_call_mean_the_same_function(self) -> None:
        for given in ("function () { save(); }", "fn () => save()", "static function () { save(); }"):
            code = f"<?php\nRoute::prefix('a')->group(function () {{\n    Route::get('x', {given})->name('x');\n}});\n"
            with self.subTest(given):
                read = LaravelRouteReader().read("shop", {"routes/web.php": code}, MapConfig())
                route = read.routes[0]
                self.assertEqual([one.name for one in read.nameless], [f"Route::get('x', {given.partition(' {')[0].partition(' =>')[0]}"])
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
        handler = f"{GIVEN}app.get('/orders', async (req, res)"
        self.assertIn((LIST, handler), self.edges("routes"))
        self.assertEqual([one for one in self.edges("calls") if one[1] == SAVES], [(handler, SAVES)])
        # The routes are read again and not the calls, then a line is written above: the function keeps its id and what it calls.
        commit(self.root / "web", {"src/more.ts": "export function more() {\n  return fetch(`${API_URL}/orders`);\n}\n"})
        self.map()
        self.assertIn("more.ts::more", self.said())
        commit(self.root / "api", {"src/app.js": "// one more line\n" + (self.root / "api/src/app.js").read_text(encoding="utf-8")})
        self.map()
        self.assertEqual([one for one in self.edges("calls") if one[1] == SAVES], [(handler, SAVES)])
        self.assertIn("orders.ts::list", self.said())
        faults = [line for line in "".join(run(check.main, "--kb", str(self.kb))[1:]).splitlines() if "app.get(" in line]
        self.assertEqual(faults, [])

    def test_every_way_to_give_a_function_without_a_name(self) -> None:
        self.breaks("const { list } = require('./orders');\napp.get('/orders', (req, res, next) => { saveOrder(1); next(); }, list);\n"
                    "app.get('/orders/:id', asyncHandler(async function (req, res) {\n  [1].map((n) => saveOrder(n));\n  fetch(req.url);\n}));\n"
                    "function more(app) { app.get('/more', (req, res) => saveOrder(2)); }\nmore(app);\n",
                    orders="function load() {}\nexports.list = async (req, res) => { load(); };\n")
        first, second = f"{GIVEN}app.get('/orders', (req, res, next)", f"{GIVEN}app.get('/orders/%3Aid', asyncHandler(async function (req, res)"
        third, named = f"{GIVEN}app.get('/more', (req, res)", "fn.api/src/orders.js::list"
        self.assertLessEqual({(LIST, first), (LIST, named), (ONE, second), ("route.api/GET /v1/more", third)}, self.edges("routes").keys())
        self.assertEqual({one for one in self.edges("calls") if one[1] in (SAVES, "fn.api/src/orders.js::load")},
                         {(first, SAVES), (second, SAVES), (third, SAVES), (named, "fn.api/src/orders.js::load")})
        self.assertEqual(self.gaps("caller-unknown"), [])
        asks = [json.loads(n["attrs_json"]) for n in self.rows().table("node") if n["type"] == "gap" and n["id"].startswith("gap.api/")]
        self.assertEqual([one.get("from") for one in asks if one["kind"] == "http"], [second])  # a request belongs to it as well

    def test_a_function_with_a_name_before_the_handler(self) -> None:
        said = self.breaks("const { check } = require('./more');\nconst strange = make();\nconst every = [strange, check];\nfunction last(req, res) {}\n"
                           "function own(req, res, next) { saveOrder(req.body); next(); }\n"
                           "app.get('/orders', own, check, last);\napp.get('/orders/:id', [strange, check], (req, res) => {});\n",
                           more="function check(req, res, next) { next(); }\nexports.check = check;\n")
        self.assertIn("APIs 1", said)
        self.assertIn("orders.ts::list", said)
        own, last, check_ = f"{GIVEN}own", f"{GIVEN}last", "fn.api/src/more.js::check"
        self.assertEqual({one for one in self.edges("routes") if one[0] in (LIST, ONE)}, {
            (LIST, own), (LIST, check_), (LIST, last), (ONE, check_), (ONE, f"{GIVEN}app.get('/orders/%3Aid', [strange, check], (req, res)")})
        asks = [json.loads(n["attrs_json"]) for n in self.rows().table("node") if n["type"] == "gap" and n["id"].startswith("gap.api/")]
        self.assertEqual([(one["from"], one["raw"]) for one in asks if one["reason"] == "handler-unresolved"], [(ONE, "strange")])
        before = {str(e["row_key"]) for e in self.rows().table("evidence") if json.loads(e["locator_json"]).get("before")}
        middleware = ((LIST, own), (LIST, check_), (ONE, check_))
        self.assertEqual(before, {
            key for route, handler in middleware
            for key in (format_row_key("edge", (route, "routes", handler)), format_row_key("edge", (handler, "guards", route)))
        })

    def test_a_function_that_nothing_is_known_to_run_is_told_with_its_line(self) -> None:
        said = self.breaks("app.get('/orders', (req, res) => {});\nqueue.process('save', async (job) => saveOrder(job.data));\n")
        self.assertIn("1 place(s) that use one of these in a function without a name, of which it is not known what runs it: api:src/app.js:5", said)
        self.assertNotIn("registered code source(s) were read", said)

    def test_a_call_that_runs_when_the_file_is_loaded_is_an_end(self) -> None:
        said = self.breaks("app.get('/orders', (req, res) => {});\nsaveOrder(1);\n")
        self.assertIn("other ends 1", said)
        self.assertNotIn("without a name", said)


PG = "const { Pool } = require('pg');\nconst db = new Pool();\n" + EXPRESS
TYPEORM = """import express from 'express';
import { Entity, PrimaryColumn, DataSource } from 'typeorm';
const app = express();
const source = new DataSource({ type: 'postgres' });
@Entity('orders')
export class Order { @PrimaryColumn() id: number; }
"""
MODEL = "<?php\nnamespace App\\Models;\nuse Illuminate\\Database\\Eloquent\\Model;\nclass Order extends Model { protected $table = 'orders'; }\n"
LARAVEL = "<?php\nuse App\\Models\\Order;\nuse Illuminate\\Support\\Facades\\DB;\nuse Illuminate\\Support\\Facades\\Route;\n"
TABLE = "table.db/shop/orders"


@NEEDS_PARSERS
class ToATable(KbCase):
    """From the screen over the API and a handler without a name to the table, and back."""

    def setUp(self) -> None:
        super().setUp()
        self.allow(FALLBACK)
        (self.root / "db").mkdir()
        git(self.root / "db", "init", "-b", "main")
        commit(self.root / "db", {"V1__start.sql": "CREATE TABLE orders (id INT NOT NULL PRIMARY KEY, state VARCHAR(10));\n"})
        self.ran(add_source.main, "db", "../db", "--kind", "code", "--branch", "main", "--settings", json.dumps({"ddl": {"schema": "shop", "dialect": "mysql"}}))

    def ran(self, command, *args: str) -> str:
        code, out, err = run(command, *args, "--kb", str(self.kb))
        self.assertEqual(code, 0, out + err)
        return out + err

    def drawn(self, server: str, files: dict[str, str], prefix: str, *old: str) -> dict[tuple[str, str], str]:
        """The map and the tables of `files`; what changes the table, by the function that does."""
        for name in old:
            (self.root / server / name).unlink()
        commit(self.root / server, files)
        self.map()
        self.ran(ddl.main)
        for client, base, to, more in (("web", "API_URL", server, {"prefix": prefix}), (server, "db:default", "db", {})):
            attrs = {"client": client, "base": base, "server": to, **more}
            row = {"id": f"bind.{client}/{base.replace(':', '%3A')}", "type": "binding", "label": base, "summary": "", "attrs_json": json.dumps(attrs)}
            asks = [n["id"] for n in self.rows().table("node") if n["type"] == "gap" and json.loads(n["attrs_json"]).get("base") == base
                    and json.loads(n["attrs_json"])["reason"] == "base-unbound"]
            place = "db:V1__start.sql:1" if to == "db" else f"{server}:{next(iter(files))}:1"
            done = self.record("node", row, asks[0], "--evidence", place)
            self.assertEqual(done[0], 0, done)
        self.map()
        self.ran(ddl.main)
        self.ran(fetch.main)
        return {(e["src"], e["rel"]): e["dst"] for e in self.rows().table("edge") if str(e["dst"]) == TABLE and str(e["src"]).startswith("fn.")}

    def asked(self, screen: str, route: str, writer: str) -> None:
        said = self.ran(query.main, "orders 테이블에 쓰는 API가 뭐야?").partition("[relations]")[2].partition("[s1]")[0]
        self.assertIn(writer, said)
        said = self.ran(query.main, "orders 테이블 바꾸면 어디가 깨져?").partition("[breaks]")[2]
        self.assertIn(route, said)
        self.assertIn(screen, said)
        self.assertNotIn("without a name", said)
        faults = [line for line in "".join(run(check.main, "--kb", str(self.kb))[1:]).splitlines() if "app.get(" in line or "Route%3A" in line]
        self.assertEqual(faults, [])

    def test_sql_in_express(self) -> None:
        used = self.drawn("api", {"src/app.js": PG + "app.get('/orders', async (req, res) => {\n  await db.query('INSERT INTO orders (id) VALUES (1)');\n});\n"
                                  "app.get('/orders/:id', wrap(async (req, res) => {\n  res.json(await db.query('SELECT id FROM orders'));\n}));\n"},
                          "/v1", "src/main/java/Orders.java")
        first, second = f"{GIVEN}app.get('/orders', async (req, res)", f"{GIVEN}app.get('/orders/%3Aid', wrap(async (req, res)"
        self.assertEqual(used, {(first, "creates"): TABLE, (second, "reads"): TABLE})
        self.assertLessEqual({(LIST, first), (ONE, second)}, self.edges("routes").keys())
        self.asked("orders.ts::list", "GET /v1/orders", first)

    def test_an_orm_in_express(self) -> None:
        used = self.drawn("api", {"src/app.ts": TYPEORM + "app.get('/orders', async (req, res) => {\n  await source.getRepository(Order).insert({ id: 1 });\n});\n"},
                          "/v1", "src/main/java/Orders.java")
        self.assertEqual(used, {("fn.api/src/app.ts::app.get('/orders', async (req, res)", "creates"): TABLE})
        self.asked("orders.ts::list", "GET /v1/orders", "app.get('/orders', async (req, res)")

    def test_laravel(self) -> None:
        used = self.drawn("shop", {
            "routes/api.php": LARAVEL + "Route::get('orders', function () {\n  Order::create(['id' => 1]);\n});\n"
            "Route::get('orders/{id}', fn ($id) => DB::table('orders')->where('id', $id)->update(['state' => 'x']));\n", "app/Models/Order.php": MODEL}, "/api")
        first, second = "fn.shop/routes/api.php::Route%3A%3Aget('orders', function ()", "fn.shop/routes/api.php::Route%3A%3Aget('orders/{id}', fn ($id)"
        self.assertEqual(used, {(first, "creates"): TABLE, (second, "updates"): TABLE})
        self.asked("orders.ts::list", "GET /api/orders", first)

    def test_a_use_in_a_function_that_nothing_is_known_to_run_is_told(self) -> None:
        self.drawn("api", {"src/app.js": PG + "app.get('/orders', (req, res) => {});\nqueue.process('save', async (job) => {\n"
                           "  await db.query('INSERT INTO orders (id) VALUES (1)');\n});\n"}, "/v1", "src/main/java/Orders.java")
        said = self.ran(query.main, "orders 테이블 바꾸면 어디가 깨져?").partition("[breaks]")[2]
        self.assertIn("1 place(s) that use one of these in a function without a name, of which it is not known what runs it: api:src/app.js:7", said)


if __name__ == "__main__":
    unittest.main()

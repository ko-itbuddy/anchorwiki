"""API paths of an Express service: put together over files, and never guessed."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from gungye_wiki.adapters.route_map.express_routes import ExpressRouteReader  # noqa: E402
from gungye_wiki.domain.route_map import MapConfig, SourceConfig, show_path  # noqa: E402
from test_map_kb import KbCase, commit  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402

ORDERS = """const express = require('express');
const orders = require('../controllers/orders');
const router = express.Router();
router.get('/:id', orders.show);
router.post('/', check, orders.create);
module.exports = router;
"""
CONTROLLER = """exports.show = async (req, res) => { res.json({}); };
function create(req, res) {}
exports.create = create;
"""
APP = """const express = require('express');
const orders = require('./routes/orders');
const app = express();
app.set('port', 1);
app.get('port');
app.use(express.json());
app.use('/api/orders', orders);
app.listen(3000);
"""
WANTED = {"GET /api/orders/{} show", "POST /api/orders create"}


@NEEDS_PARSERS
class TestExpressRoutes(unittest.TestCase):
    def test_namespace_handlers_follow_the_import(self) -> None:
        for keyword in ("namespace", "module"):
            handlers = f"export {keyword} OrdersHandler {{\n" \
                       "export const list = (req, res) => {};\nexport function create(req, res) {}\n}"
            files = {
                "app.ts": """import express from 'express';
import { OrdersHandler } from './orders.handler';
const app = express();
app.get('/orders', OrdersHandler.list);
app.post('/orders', upload.single('file'), OrdersHandler.create);
""",
                "orders.handler.ts": handlers,
                "other.ts": handlers,
            }
            result = ExpressRouteReader().read("api", files, MapConfig())
            self.assertEqual(result.gaps, [])
            self.assertEqual({(r.handler, r.handler_file) for r in result.routes},
                             {("OrdersHandler.list", "orders.handler.ts"), ("OrdersHandler.create", "orders.handler.ts")})
            post, = [r for r in result.routes if r.verb == "POST"]
            self.assertEqual([b.name for b in post.before], ["upload.single('file')"])

    def test_missing_namespace_handler_keeps_name(self) -> None:
        files = {"app.ts": """import express from 'express';
import { OrdersHandler } from './orders.handler';
const app = express();
app.get('/orders', (OrdersHandler.list));
""", "orders.handler.ts": "export namespace OrdersHandler { const list = () => {}; }"}
        result = ExpressRouteReader().read("api", files, MapConfig())
        self.assertEqual(result.routes, [])
        self.assertEqual([(g.reason, g.detail) for g in result.gaps], [("handler_unresolved", "OrdersHandler.list")])

    def read(self, config: MapConfig | None = None, **files: str):
        given = {name.replace("__", "/") + ".js": source for name, source in files.items()}
        return ExpressRouteReader().read("api", given, config or MapConfig())

    def shown(self, read) -> tuple[set[str], list[str]]:
        return {f"{r.verb} {show_path(r.path)} {r.handler}" for r in read.routes}, sorted(g.reason for g in read.gaps)

    def one(self, code: str) -> tuple[set[str], list[str]]:
        return self.shown(self.read(app="const express = require('express');\nconst app = express();\n"
                                        "function list(req, res) {}\n" + code))

    def test_a_route_is_counted_where_it_is_code(self) -> None:
        code = "const app = require('express')();\n// app.get('/old', x);\nconst help = \"router.post('/a', x)\";\n" \
               "function list() {}\nthis.app.get(`/b`, list);\n"
        self.assertEqual(ExpressRouteReader().count_sites({"app.js": code}), 1)
        self.assertEqual(self.shown(self.read(app=code)), (set(), ["unknown_router"]))  # seen, and said
        self.assertEqual(ExpressRouteReader().count_sites({"a.js": "// require('express'); Router()\napp.get('/a', x);"}), 0)

    def test_a_broken_file_is_named_and_its_routes_are_counted(self) -> None:
        code = "const express = require('express');\nconst app = express();\napp.get('/a', list);\nfunction (((\n"
        read = self.read(app=code)
        self.assertEqual(([u.file for u in read.unread], read.routes), (["app.js"], []))
        self.assertEqual(ExpressRouteReader().count_sites({"app.js": code}), 1)

    def test_front_and_end_of_an_address_in_two_files(self) -> None:
        read = self.read(app=APP, routes__orders=ORDERS, controllers__orders=CONTROLLER)
        self.assertEqual(self.shown(read), (WANTED, []))
        show, create = sorted(read.routes, key=lambda r: r.line)
        self.assertEqual((show.file, show.line, show.handler_file, show.handler_lines),
                         ("routes/orders.js", 4, "controllers/orders.js", (1, 1)))
        self.assertEqual((create.handler_file, create.handler_lines), ("controllers/orders.js", (2, 2)))

    def test_ways_to_give_out_and_take_in_a_router(self) -> None:
        for taken, given in (
            ("const { router: orders } = require('./routes/orders');", "module.exports = { router };"),
            ("const orders = require('./routes/orders').router;", "exports.router = router;"),
            ("import orders from './routes/orders';", "export default router;"),
            ("import { router as orders } from './routes/orders';", "export { router };"),
            ("import orders from './routes/orders';", "module.exports = router;"),
        ):
            with self.subTest(taken=taken, given=given):
                read = self.read(app=APP.replace("const orders = require('./routes/orders');", taken),
                                 routes__orders=ORDERS.replace("module.exports = router;", given), controllers__orders=CONTROLLER)
                self.assertEqual(self.shown(read), (WANTED, []))

    def test_handlers_in_a_wrapper_and_behind_an_index(self) -> None:
        controller = "const show = catchAsync(async (req, res) => {\n  res.json({});\n});\nconst create = catchAsync(async (req, res) => {});\n" \
                     "module.exports = {\n  show,\n  create,\n};\n"
        read = self.read(app=APP, routes__orders=ORDERS, controllers__orders=controller)
        self.assertEqual(self.shown(read), (WANTED, []))
        show = next(r for r in read.routes if r.handler == "show")
        self.assertEqual((show.handler_file, show.handler_lines), ("controllers/orders.js", (1, 3)))
        read = self.read(app=APP, controllers__orders=controller, controllers__index="module.exports.orders = require('./orders');\n",
                         routes__orders=ORDERS.replace("const orders = require('../controllers/orders');", "const { orders } = require('../controllers');"))
        self.assertEqual(self.shown(read), (WANTED, []))

    def test_an_app_that_is_given_to_a_function(self) -> None:
        app = "const express = require('express');\nconst app = express();\nrequire('./routes')(app);\n"
        routes = "function list(req, res) {}\nmodule.exports = (server) => {\n  server.get('/x', list);\n};\n"
        self.assertEqual(self.shown(self.read(app=app, routes=routes)), ({"GET /x list"}, []))
        self.assertEqual(self.shown(self.read(app=app.replace("(app)", "(made())"), routes=routes)), (set(), ["unknown_router"]))

    def test_other_ways_to_declare(self) -> None:
        for code, wanted in (
            ("app.route('/x').get(list).post(list);", {"GET /x list", "POST /x list"}),
            ("app.get(['/x', '/y'], list);", {"GET /x list", "GET /y list"}),
            ("const FRONT = '/v1';\napp.all(`${FRONT}/x`, list);", {"ANY /v1/x list"}),
            ("app.put('/x', asyncHandler(list));", {"PUT /x list"}),
            ("app.put('/x', list.bind(null));", {"PUT /x list"}),
            ("app.delete('/x/:id(\\\\d+)', (req, res) => {});", {"DELETE /x/{} closure"}),
            ("const inner = express.Router();\ninner.get('/b', list);\nconst r = express.Router();\nr.use('/a', inner);\napp.use('/x', cors(), r);",
             {"GET /x/a/b list"}),
            ("const r = express.Router();\nr.get('/b', list);\napp.use('/x', r);\napp.use('/y', r);", {"GET /x/b list", "GET /y/b list"}),
            ("const r = express.Router();\nr.get('/b', list);\napp.use(cors(), r);", {"GET /b list"}),
            ("const inner = express.Router();\ninner.get('/b', list);\nconst r = express.Router().use(inner).get('/c', list);\napp.use('/x', r);",
             {"GET /x/b list", "GET /x/c list"}),
            ("const a = express.Router();\na.get('/b', list);\nconst table = [{ path: '/x', route: a }, { path: '/y', route: a }];\n"
             "table.forEach((one) => {\n  app.use(one.path, one.route);\n});", {"GET /x/b list", "GET /y/b list"}),
            ("class Desk {\n  constructor() {\n    this.router = express.Router();\n    this.router.get('/b', list);\n    app.use('/x', this.router);\n  }\n}",
             {"GET /x/b list"}),
            ("function make() {\n  const r = express.Router();\n  r.get('/b', list);\n  return r;\n}\napp.use('/x', make());", {"GET /x/b list"}),
        ):
            with self.subTest(code):
                self.assertEqual(self.one(code), (wanted, []))

    def test_what_is_not_certain_is_a_gap(self) -> None:
        router = "const r = express.Router();\nr.get('/b', list);\n"
        for code, reason in (
            ("app.get(made(), list);", "path_not_literal"),
            ("app.get(/^x/, list);", "path_not_literal"),
            ("app.get('/files/*', list);", "path_parameter_not_one_part"),
            ("app.get('/x', missing);", "handler_unresolved"),
            (router, "unmapped_route_prefix"),
            (router + "app.use(process.env.FRONT, r);", "unmapped_route_prefix"),
            (router + "app.use(path.join('/a', 'b'), r);", "unmapped_route_prefix"),
            (router + "function setup(given) { given.use('/x', r); }", "unmapped_route_prefix"),
            ("let router = express.Router();\nrouter = other();\nrouter.get('/b', list);", "unknown_router"),
        ):
            with self.subTest(code):
                self.assertEqual(self.one("app.get('/ok', list);\n" + code), ({"GET /ok list"}, [reason]))

    def test_calls_that_are_no_routes(self) -> None:
        self.assertEqual(self.one("app.get('/ok', list);\nclient.get('/x', { a: 1 });\nitems.get('/x');\napp.get('name');"),
                         ({"GET /ok list"}, []))
        self.assertEqual(self.shown(self.read(app="const app = require('kites')();\napp.get('/x', list);\n")), (set(), []))

    def test_the_settings_give_what_the_code_does_not(self) -> None:
        config = MapConfig(sources={"api": SourceConfig(file_prefixes={"app.js": "/front"})})
        read = self.read(config, app="const express = require('express');\nconst r = express.Router();\nfunction list() {}\nr.get('/x', list);\n")
        self.assertEqual(self.shown(read), ({"GET /front/x list"}, []))


class TestExpressInTheKb(KbCase):
    def test_a_screen_reaches_the_function_and_a_made_up_address_is_listed(self) -> None:
        (self.root / "api" / "src/main/java/Orders.java").unlink()
        commit(self.root / "api", {
            "src/app.js": "const express = require('express');\nconst app = express();\napp.use('/orders', require('./orders'));\n",
            "src/orders.js": "const router = require('express').Router();\nfunction findAll(req, res) {}\nfunction findOne(req, res) {}\n"
                             "router.get('/', findAll);\nrouter.get('/:id', findOne);\nrouter.get(made(), findOne);\nmodule.exports = router;\n",
        })
        self.map()
        self.bind(at="src/app.js:1")
        self.map()
        handlers = {(src, dst.rpartition("::")[2]) for src, dst in self.edges("routes")}
        self.assertLessEqual({("route.api/GET /v1/orders", "findAll"), ("route.api/GET /v1/orders/{}", "findOne")}, handlers)
        asked = {(src.rpartition("::")[2], dst) for src, dst in self.edges("requests")}
        self.assertEqual(asked, {("list", "route.api/GET /v1/orders"), ("one", "route.api/GET /v1/orders/{}")})
        self.assertEqual([g["at"] for g in self.gaps("path-not-literal") if "orders.js" in g["at"]], ["api:src/orders.js:6"])

    def test_a_route_is_not_told_as_a_request_as_well(self) -> None:
        commit(self.root / "api", {
            "src/app.js": "const express = require('express');\nconst app = express();\nfunction list(req, res) {}\n"
                          "app.get('/x', list);\napp.get('/y', (req, res) => shop.get('/far'));\napp.post('/z', missing);\n",
            "src/lost.js": "const router = require('express').Router();\nrouter.get('/lost', (req, res) => {});\n",
        })
        for _ in range(2):  # the second time the readings are taken from what was kept
            self.map()
            self.assertEqual([(g["at"], g.get("raw") or g.get("base")) for g in self.gaps("url-dynamic") if g["at"].startswith("api:")],
                             [("api:src/app.js:5", "shop")])
            self.assertEqual({g["at"] for g in self.gaps("path-not-literal") if g["at"].startswith("api:")}, {"api:src/lost.js:2"})


if __name__ == "__main__":
    unittest.main()

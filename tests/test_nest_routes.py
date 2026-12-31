"""API paths of a NestJS service: put together over files, and never guessed."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from gungye_wiki.adapters.route_map.nest_routes import NestRouteReader  # noqa: E402
from gungye_wiki.adapters.route_map.source_tree import LocalSourceTree  # noqa: E402
from gungye_wiki.application.map_uc import build_route_map  # noqa: E402
from gungye_wiki.domain.route_map import MapConfig, SourceConfig, show_path  # noqa: E402
from scripts.map import make_readers  # noqa: E402
from test_map_kb import KbCase, commit  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402

HEAD = "import { Controller, Get, Post, All, Version, Module, VERSION_NEUTRAL, applyDecorators } from '@nestjs/common';\n"
ORDERS = HEAD + """@Controller('orders')
export class OrdersController {
  constructor(private readonly orders: Orders) {}
  @Get(':id')
  findOne(@Param('id') id: string) { return this.orders.one(id); }

  @Post()
  create() {}
}
"""
MODULE = HEAD + """import { OrdersController } from './orders.controller';
@Module({ controllers: [OrdersController] })
export class OrdersModule {}
"""
APP = HEAD + """import { OrdersModule } from './orders.module';
@Module({ imports: [OrdersModule] })
export class AppModule {}
"""
MAIN = """import { NestFactory } from '@nestjs/core';
import { AppModule } from './app.module';
async function bootstrap() {
  const app = await NestFactory.create<NestExpressApplication>(AppModule);
  %s
  await app.listen(3000);
}
bootstrap();
"""


@NEEDS_PARSERS
class TestNestRoutes(unittest.TestCase):
    def read(self, settings: str = "app.setGlobalPrefix('api');", config: MapConfig | None = None, **files: str):
        given = {"src/orders.controller.ts": ORDERS, "src/orders.module.ts": MODULE, "src/app.module.ts": APP,
                 "src/main.ts": MAIN % settings}
        given |= {f"src/{name.replace('_', '.')}.ts": source for name, source in files.items()}
        return NestRouteReader().read("api", given, config or MapConfig())

    def shown(self, read) -> tuple[set[str], list[str]]:
        return {f"{r.verb} {show_path(r.path)} {r.handler}" for r in read.routes}, sorted(g.reason for g in read.gaps)

    def one(self, body: str, mark: str = "@Controller('x')", settings: str = "", before: str = "") -> tuple[set[str], list[str]]:
        code = f"{HEAD}{before}\n{mark}\nexport class OrdersController {{\n  {body}\n}}\n"
        found, gaps = self.shown(self.read(settings, orders_controller=code))
        return {f.removesuffix(" OrdersController.a") for f in found}, gaps

    def test_an_address_over_four_files(self) -> None:
        read = self.read()
        self.assertEqual(self.shown(read), ({
            "GET /api/orders/{} OrdersController.findOne", "POST /api/orders OrdersController.create"}, []))
        one = next(r for r in read.routes if r.verb == "GET")
        self.assertEqual((one.file, one.line, one.handler_file, one.handler_lines),
                         ("src/orders.controller.ts", 5, "src/orders.controller.ts", (6, 6)))

    def test_no_route_comes_twice_beside_plain_express(self) -> None:
        main = """import express from 'express';
import { NestFactory } from '@nestjs/core';
import { ExpressAdapter } from '@nestjs/platform-express';
import { AppModule } from './app.module';
import { extra } from './extra';
const server = express();
function health(req, res) { res.end(); }
server.get('/health', health);
server.use('/plain', extra);
async function bootstrap() {
  const app = await NestFactory.create(AppModule, new ExpressAdapter(server));
  app.setGlobalPrefix('api');
  await app.listen(3000);
}
bootstrap();
"""
        extra = "import { Router } from 'express';\nexport const extra = Router();\nfunction list(req, res) {}\nextra.get('/list', list);\n"
        files = {"src/main.ts": main, "src/extra.ts": extra, "src/app.module.ts": APP, "src/orders.module.ts": MODULE,
                 "src/orders.controller.ts": ORDERS}
        with TemporaryDirectory() as folder:
            for name, source in files.items():
                (Path(folder) / name).parent.mkdir(exist_ok=True)
                (Path(folder) / name).write_text(source, encoding="utf-8")
            found = build_route_map([("api", folder)], LocalSourceTree(), make_readers(), MapConfig())
        self.assertEqual(sorted(f"{r.verb} {show_path(r.path)}" for r in found.routes),
                         ["GET /api/orders/{}", "GET /health", "GET /plain/list", "POST /api/orders"])
        self.assertEqual([(g.side, g.reason, g.file) for g in found.gaps if g.side != "import"], [])

    def test_ways_to_write_a_path(self) -> None:
        for mark, body, wanted in (
            ("@Controller()", "@Get() a() {}", {"GET /"}),
            ("@Controller({ path: 'x', host: 'a.example' })", "@Get('y/:id/z') a() {}", {"GET /x/y/{}/z"}),
            ("@Controller(['x', 'y'])", "@Get(['1', '2']) a() {}", {"GET /x/1", "GET /x/2", "GET /y/1", "GET /y/2"}),
            ("@Controller(FRONT)", "@All('b') a() {}", {"ANY /c/b"}),
            ("@Controller('x')", "@Get(':id(\\\\d+)') a() {}", {"GET /x/{}"}),
        ):
            with self.subTest(mark=mark, body=body):
                self.assertEqual(self.one(body, mark, before="const FRONT = 'c';"), (wanted, []))

    def test_versions_in_the_address(self) -> None:
        uri = "app.enableVersioning({ type: VersioningType.URI });"
        for settings, mark, body, wanted in (
            (uri, "@Controller({ path: 'x', version: '1' })", "@Get() a() {}", {"GET /v1/x"}),
            (uri, "@Controller({ path: 'x', version: ['1', '2'] })", "@Get() a() {}", {"GET /v1/x", "GET /v2/x"}),
            (uri, "@Controller({ path: 'x', version: '1' })", "@Version('3') @Get() a() {}", {"GET /v3/x"}),
            (uri, "@Controller({ path: 'x', version: VERSION_NEUTRAL })", "@Get() a() {}", {"GET /x"}),
            (uri, "@Controller('x')", "@Get() a() {}", {"GET /x"}),
            ("app.enableVersioning({ type: VersioningType.HEADER, header: 'V' });", "@Controller({ path: 'x', version: '1' })",
             "@Get() a() {}", {"GET /x"}),
            ("app.setGlobalPrefix('api'); app.enableVersioning({ type: VersioningType.URI, prefix: 'r', defaultVersion: '7' });",
             "@Controller('x')", "@Get() a() {}", {"GET /api/r7/x"}),
            ("", "@Controller({ path: 'x', version: '1' })", "@Get() a() {}", {"GET /x"}),
        ):
            with self.subTest(settings=settings, mark=mark, body=body):
                self.assertEqual(self.one(body, mark, settings), (wanted, []))

    def test_addresses_without_the_global_prefix(self) -> None:
        for listed, wanted in (("'x/b'", {"GET /x/b", "GET /api/x/c"}), ("{ path: 'x/b', method: RequestMethod.POST }", {"GET /api/x/b", "GET /api/x/c"}),
                               ("'x/(.*)'", {"GET /x/b", "GET /x/c"})):
            with self.subTest(listed):
                found = self.one("@Get('b') a() {}\n  @Get('c') a2() {}", settings=f"app.setGlobalPrefix('api', {{ exclude: [{listed}] }});")
                self.assertEqual(({f.split(" OrdersController")[0] for f in found[0]}, found[1]), (wanted, []))

    def test_a_path_given_to_a_module(self) -> None:
        app = HEAD + "import { RouterModule } from '@nestjs/core';\nimport { OrdersModule } from './orders.module';\n" \
            "@Module({ imports: [OrdersModule, RouterModule.register([{ path: 'shop', children: [{ path: 'a', module: OrdersModule }] }])] })\n" \
            "export class AppModule {}\n"
        self.assertEqual(self.shown(self.read(app_module=app)), ({
            "GET /api/shop/a/orders/{} OrdersController.findOne", "POST /api/shop/a/orders OrdersController.create"}, []))
        alone = self.shown(self.read(app_module=app.replace("{ path: 'a', module: OrdersModule }", "OrdersModule")))  # takes the path above it
        self.assertEqual(alone, ({"GET /api/shop/orders/{} OrdersController.findOne", "POST /api/shop/orders OrdersController.create"}, []))
        found = self.shown(self.read(app_module=app.replace("'shop'", "front()")))
        self.assertEqual(found, (set(), ["unmapped_route_prefix"] * 2))

    def test_routes_of_a_class_above(self) -> None:
        before = "export abstract class Base {\n  @Get('all') all() {}\n  @Get('one') one() {}\n}"
        code = f"{HEAD}{before}\n@Controller('x')\nexport class OrdersController extends Base {{\n  one() {{}}\n}}\n"
        self.assertEqual(self.shown(self.read("", orders_controller=code)), ({"GET /x/all Base.all"}, []))

    def test_what_is_not_certain_is_a_gap(self) -> None:
        good = "@Get('ok') a() {}\n  "
        for body, reason in (
            ("@Get(made()) b() {}", "path_not_literal"),
            ("@Get('files/*') b() {}", "path_parameter_not_one_part"),
            ("@Get('a-:id') b() {}", "path_parameter_not_one_part"),
            ("@Read('c') b() {}", "unknown_decorator"),
        ):
            with self.subTest(body):
                before = "export function Read(p: string) { return applyDecorators(Get(p)); }"
                self.assertEqual(self.one(good + body, before=before), ({"GET /x/ok"}, [reason]))
        self.assertEqual(self.one(good, "@Controller(made())"), (set(), ["path_not_literal"]))
        for settings in ("app.setGlobalPrefix(process.env.FRONT);", "app.enableVersioning(options());",
                         "app.setGlobalPrefix('a'); app.setGlobalPrefix('b');"):
            with self.subTest(settings):
                self.assertEqual(self.one(good, settings=settings), (set(), ["unmapped_route_prefix"]))

    def test_a_controller_that_no_module_names(self) -> None:
        other = ORDERS.replace("OrdersController", "Lost").replace("'orders'", "'lost'")
        found, gaps = self.shown(self.read(lost_controller=other))
        self.assertEqual((len(found), gaps), (2, ["controller_not_registered"] * 2))

    def test_two_apps_have_their_own_prefix(self) -> None:
        desk = HEAD + "@Controller('desk')\nexport class Desk {\n  @Get() all() {}\n}\n@Module({ controllers: [Desk] })\nexport class DeskModule {}\n"
        main = MAIN.replace("AppModule", "DeskModule").replace("./app.module", "./desk") % "app.setGlobalPrefix('inner');"
        self.assertEqual(self.shown(self.read(desk=desk, second=main)), ({
            "GET /api/orders/{} OrdersController.findOne", "POST /api/orders OrdersController.create", "GET /inner/desk Desk.all"}, []))

    def test_compiled_files_beside_the_source_change_nothing(self) -> None:
        built = 'const core_1 = require("@nestjs/core");\nfunction bootstrap() {\n  return __awaiter(this, void 0, void 0, function* () {\n' \
                '    const app = yield core_1.NestFactory.create(app_module_1.AppModule);\n    app.setGlobalPrefix("api");\n  });\n}\n'
        self.assertEqual(self.shown(self.read(built=built)), self.shown(self.read()))

    def test_marks_of_the_same_name_from_elsewhere(self) -> None:
        code = ORDERS.replace("@nestjs/common", "kites")
        self.assertEqual(self.shown(self.read(orders_controller=code)), (set(), []))

    def test_the_settings_give_what_the_code_does_not(self) -> None:
        config = MapConfig(sources={"api": SourceConfig(prefix="/front")})
        self.assertEqual({r.path[0] for r in self.read(config=config).routes}, {"front"})


class TestNestInTheKb(KbCase):
    def test_a_screen_reaches_the_method_and_a_made_up_address_is_listed(self) -> None:
        (self.root / "api" / "src/main/java/Orders.java").unlink()
        commit(self.root / "api", {
            "src/orders.controller.ts": HEAD + "@Controller('orders')\nexport class OrdersController {\n  @Get() findAll() {}\n"
                                        "  @Get(':id') findOne() {}\n  @Get(made()) lost() {}\n}\n",
            "src/orders.module.ts": MODULE, "src/app.module.ts": APP, "src/main.ts": MAIN % "",
        })
        self.map()
        self.bind(at="src/main.ts:1")
        self.map()
        handlers = {(src, dst.rpartition("::")[2]) for src, dst in self.edges("routes")}
        self.assertLessEqual({("route.api/GET /v1/orders", "OrdersController.findAll"),
                              ("route.api/GET /v1/orders/{}", "OrdersController.findOne")}, handlers)
        self.assertNotIn("OrdersController.lost", {name for _, name in handlers})
        asked = {(src.rpartition("::")[2], dst) for src, dst in self.edges("requests")}
        self.assertEqual(asked, {("list", "route.api/GET /v1/orders"), ("one", "route.api/GET /v1/orders/{}")})
        self.assertEqual([g["at"] for g in self.gaps("path-not-literal") if "controller" in g["at"]], ["api:src/orders.controller.ts:6"])


if __name__ == "__main__":
    unittest.main()

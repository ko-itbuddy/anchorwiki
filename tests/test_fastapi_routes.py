"""API paths of a FastAPI service: put together over files, and never guessed."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from gungye_wiki.adapters.route_map.fastapi_routes import FastApiRouteReader  # noqa: E402
from gungye_wiki.domain.route_map import Binding, Call, MapConfig, SourceConfig, join, show_path  # noqa: E402
from gungye_wiki.ports.lsp import Place  # noqa: E402
from test_map_kb import KbCase, commit  # noqa: E402

ORDERS = """from fastapi import APIRouter
router = APIRouter(prefix="/orders")

@router.get("/{order_id}")
async def show(order_id: int): ...

@router.post("")
def create(): ...
"""
MAIN = """from fastapi import FastAPI
from shop.api import orders
app = FastAPI()
app.include_router(orders.router, prefix="/api")

@app.get("/health")
def health(): ...
"""


class TestFastApiRoutes(unittest.TestCase):
    def read(self, config: MapConfig | None = None, **files: str):
        given = {name.replace("__", "/") + ".py": text for name, text in files.items()}
        return FastApiRouteReader().read("api", given, config or MapConfig())

    def shown(self, read) -> tuple[set[str], list[str]]:
        return {f"{r.verb} {show_path(r.path)} {r.handler}" for r in read.routes}, sorted(g.reason for g in read.gaps)

    def one(self, code: str) -> tuple[set[str], list[str]]:
        return self.shown(self.read(main="from fastapi import APIRouter, FastAPI\napp = FastAPI()\n" + code))

    def test_front_and_end_of_an_address_in_two_files(self) -> None:
        wanted = ({"GET /api/orders/{} show", "POST /api/orders create", "GET /health health"}, [])
        read = self.read(shop__main=MAIN, shop__api__orders=ORDERS)
        self.assertEqual(self.shown(read), wanted)
        show = next(r for r in read.routes if r.handler == "show")
        self.assertEqual((show.file, show.line, show.handler_file, show.handler_lines), ("shop/api/orders.py", 4, "shop/api/orders.py", (5, 5)))
        self.assertEqual(self.shown(self.read(backend__shop__main=MAIN, backend__shop__api__orders=ORDERS)), wanted)

    def test_ways_to_import_a_router(self) -> None:
        for line, name in (("from shop.api.orders import router as r", "r"), ("import shop.api.orders", "shop.api.orders.router"),
                           ("from .api.orders import router", "router"), ("from .api import orders", "orders.router")):
            with self.subTest(line):
                main = f'from fastapi import FastAPI\n{line}\napp = FastAPI()\napp.include_router({name})\n'
                read = self.read(shop__main=main, shop__api__orders=ORDERS)
                self.assertEqual(self.shown(read), ({"GET /orders/{} show", "POST /orders create"}, []))

    def test_routers_in_routers_and_two_places(self) -> None:
        api = "from fastapi import APIRouter\nfrom shop.api.orders import router as orders\n" \
              'api = APIRouter(prefix="/v1")\napi.include_router(orders, prefix="/shop")\n'
        main = "from fastapi import FastAPI\nfrom shop.routes import api\ndef create_app():\n  made = FastAPI()\n" \
               '  made.include_router(api, prefix="/a")\n  made.include_router(api, prefix="/b")\n  return made\n' \
               'app = create_app()\n@app.get("/ping")\ndef ping(): ...\n'
        read = self.read(shop__main=main, shop__routes=api, shop__api__orders=ORDERS)
        self.assertEqual(self.shown(read), ({
            "GET /a/v1/shop/orders/{} show", "GET /b/v1/shop/orders/{} show",
            "POST /a/v1/shop/orders create", "POST /b/v1/shop/orders create", "GET /ping ping"}, []))

    def test_an_app_inside_an_app(self) -> None:
        self.assertEqual(self.one('inner = FastAPI()\n@inner.get("/x")\ndef x(): ...\napp.mount("/sub", inner)\n'
                                  'app.mount("/static", StaticFiles(directory="s"))\n'), ({"GET /sub/x x"}, []))

    def test_other_ways_to_declare(self) -> None:
        self.assertEqual(self.one('FRONT = "/v2"\n@app.api_route(FRONT + "/x", methods=["GET", "POST"])\ndef x(): ...\n'),
                         ({"GET /v2/x x", "POST /v2/x x"}, []))
        self.assertEqual(self.one('def x(): ...\napp.add_api_route("/x", x, methods=["PUT"])\n'), ({"PUT /x x"}, []))
        self.assertEqual(self.one('class Desk:\n  @app.get("/x")\n  def x(self): ...\n'), ({"GET /x Desk.x"}, []))

    def test_what_is_not_certain_is_a_gap(self) -> None:
        mark = '\n@r.get("/x")\ndef x(): ...\n'
        for code, reason in (
            ("@app.get(settings.path)\ndef x(): ...\n", "path_not_literal"),
            ("r = APIRouter()" + mark, "unmapped_route_prefix"),
            ("r = APIRouter(prefix=settings.front)\napp.include_router(r)" + mark, "unmapped_route_prefix"),
            ("r = APIRouter()\napp.include_router(r, prefix=os.environ['FRONT'])" + mark, "unmapped_route_prefix"),
            ("def setup(given):\n  given.include_router(r)\nr = APIRouter()" + mark, "unmapped_route_prefix"),
            ("r = make()" + mark, "unknown_router"),
            ('@app.get("/files/{name:path}")\ndef x(): ...\n', "path_parameter_not_one_part"),
            ('@app.get("/a-{name}")\ndef x(): ...\n', "path_parameter_not_one_part"),
            ('@app.api_route("/x", methods=VERBS)\ndef x(): ...\n', "verb_not_literal"),
            ('app.add_api_route("/x", missing)\n', "handler_unresolved"),
            ("app.include_router(missing)\n", "unknown_router"),
        ):
            with self.subTest(code):
                self.assertEqual(self.one('@app.get("/ok")\ndef ok(): ...\n' + code), ({"GET /ok ok"}, [reason]))

    def test_marks_of_other_libraries_are_left_alone(self) -> None:
        self.assertEqual(self.one('from flask import Flask\nweb = Flask("x")\n@web.get("/x")\ndef x(): ...\n'), (set(), []))
        read = self.read(main='from flask import Flask\nweb = Flask("x")\n@web.get("/x")\ndef x(): ...\n')
        self.assertEqual(self.shown(read), (set(), []))

    def test_the_default_of_a_settings_class(self) -> None:
        main = "from fastapi import FastAPI\nfrom shop.config import settings\napp = FastAPI()\n" \
               '@app.get(f"{settings.front}/x")\ndef x(): ...\n'
        config = 'from pydantic_settings import BaseSettings\nclass Base(BaseSettings):\n    front: str = "/v1"\n' \
                 "class Settings(Base):\n    size: int = 3\n"
        for made in ("settings = Settings()\n", "def get() -> Settings:\n    return made_up()\nsettings = get()\n"):
            with self.subTest(made):
                read = self.read(shop__main=main, shop__config=config + made)
                self.assertEqual(self.shown(read), ({"GET /v1/x x"}, []))
                self.assertEqual((read.routes[0].environment, read.routes[0].settings), ("기본", (("shop/config.py", 3),)))
        for more in ('class Test(Base):\n    front: str = "/test"\n', ""):
            with self.subTest(more):
                code = config if more else config.replace('front: str = "/v1"', "front: str")
                read = self.read(shop__main=main, shop__config=code + more + "settings = Settings()\n")
                self.assertEqual(self.shown(read), (set(), ["path_not_literal"]))

    def test_a_private_setting_is_not_shown(self) -> None:
        main = "from fastapi import FastAPI\nfrom shop.config import settings\napp = FastAPI()\n" \
               '@app.post(f"/in/{settings.bot_token}")\ndef x(): ...\n@app.get(settings.front)\ndef y(): ...\n'
        config = 'class Settings:\n    bot_token: str = "plumharbor"\n    front: str = "/y"\nsettings = Settings()\n'
        read = self.read(shop__main=main, shop__config=config)
        self.assertEqual(self.shown(read), ({"GET /y y"}, ["path_not_literal"]))
        self.assertNotIn("plumharbor", repr(read))

    def test_a_router_of_an_unknown_library_is_named(self) -> None:
        self.assertEqual(self.one('from kites import users\napp.include_router(users.router())\n@app.get("/x")\ndef x(): ...\n'),
                         ({"GET /x x"}, ["unknown_router"]))

    def test_the_language_server_helps_where_the_imports_do_not_lead(self) -> None:
        main = 'from fastapi import FastAPI\nfrom shop.orders import *\napp = FastAPI()\napp.include_router(router)\n'
        orders = 'from fastapi import APIRouter\nrouter = APIRouter()\n@router.get("/x")\ndef x(): ...\n'

        class Server:
            def definition(self, file: str, row: int, column: int) -> list[Place]:
                return [Place("shop/orders.py", 1, 0, 6)] if (file, row, column) == ("shop/main.py", 3, 19) else []

        class Servers:
            def open(self, *_: object) -> Server:
                return Server()

            def done(self, server: object) -> None: ...

        files = {"shop/main.py": main, "shop/orders.py": orders}
        self.assertEqual(self.shown(FastApiRouteReader().read("api", files, MapConfig())), (set(), ["unknown_router", "unmapped_route_prefix"]))
        self.assertEqual(self.shown(FastApiRouteReader(Servers()).read("api", files, MapConfig())), ({"GET /x x"}, []))

    def test_the_settings_give_what_the_code_does_not(self) -> None:
        code = 'from fastapi import APIRouter\nr = APIRouter()\n@r.get("/x")\ndef x(): ...\n'
        config = MapConfig(sources={"api": SourceConfig(file_prefixes={"main.py": "/front"})})
        self.assertEqual(self.shown(self.read(config, main=code)), ({"GET /front/x x"}, []))

    def test_a_request_of_a_screen_reaches_the_function(self) -> None:
        routes = self.read(shop__main=MAIN, shop__api__orders=ORDERS).routes
        call = Call("web", "a.ts", 1, "GET", ("api", "orders", "{}"), "/")
        links, gaps, _ = join([call], routes, MapConfig(bindings={"/": Binding("api")}))
        self.assertEqual(([x.route.handler for x in links], gaps), (["show"], []))

    def test_a_broken_file_is_named_and_the_others_are_read(self) -> None:
        read = self.read(shop__main=MAIN, shop__api__orders=ORDERS, shop__bad="def (:\n")
        self.assertEqual([u.file for u in read.unread], ["shop/bad.py"])
        self.assertEqual(len(read.routes), 3)


class TestFastApiInTheKb(KbCase):
    def test_a_screen_reaches_the_function_and_a_made_up_address_is_listed(self) -> None:
        (self.root / "api" / "src/main/java/Orders.java").unlink()
        commit(self.root / "api", {
            "shop/__init__.py": "",
            "shop/api.py": 'from fastapi import APIRouter\nrouter = APIRouter()\n@router.get("")\ndef find_all(): ...\n'
                           '@router.get("/{order_id}")\ndef find_one(order_id: int): ...\n@router.get(made_up())\ndef lost(): ...\n',
            "shop/main.py": 'from fastapi import FastAPI\nfrom shop.api import router\napp = FastAPI()\n'
                            'app.include_router(router, prefix="/orders")\n',
        })
        self.map()
        self.bind(at="shop/main.py:1")
        self.map()
        handlers = {(src, dst.rpartition("::")[2]) for src, dst in self.edges("routes")}
        self.assertLessEqual({("route.api/GET /v1/orders", "find_all"), ("route.api/GET /v1/orders/{}", "find_one")}, handlers)
        self.assertNotIn("lost", {name for _, name in handlers})
        asked = {(src.rpartition("::")[2], dst) for src, dst in self.edges("requests")}
        self.assertEqual(asked, {("list", "route.api/GET /v1/orders"), ("one", "route.api/GET /v1/orders/{}")})
        self.assertEqual([g["at"] for g in self.gaps("path-not-literal") if "shop/api.py" in g["at"]],
                         ["api:shop/api.py:7"])


if __name__ == "__main__":
    unittest.main()

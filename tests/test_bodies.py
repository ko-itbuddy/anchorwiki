"""The items of a request and of an answer: as their declared types say it, and an open place where nothing does."""

from __future__ import annotations

import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from gungye_wiki.adapters.route_map.bodies import DeclaredBodies  # noqa: E402
from gungye_wiki.adapters.route_map.express_routes import ExpressRouteReader  # noqa: E402
from gungye_wiki.adapters.route_map.fastapi_routes import FastApiRouteReader  # noqa: E402
from gungye_wiki.adapters.route_map.nest_routes import NestRouteReader  # noqa: E402
from gungye_wiki.adapters.route_map.spring_routes import SpringRouteReader  # noqa: E402
from gungye_wiki.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from gungye_wiki.domain.bodies import FIELD, FIELD_UNTYPED, REQUEST, RESPONSE, Body  # noqa: E402
from gungye_wiki.domain.route_map import MapConfig, Route  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402


def bodies_of(reader, files: dict[str, str]) -> dict[str, dict[str, Body]]:
    """Verb -> side -> body, of every route or call that `reader` finds."""
    found = reader.read("shop", files, MapConfig())
    wanted = [*found.routes, *found.calls]
    read = DeclaredBodies().read("shop", files, wanted)
    for one in (f for bodies in read.values() for body in bodies for f in body.fields if f.named_at):
        row, column = one.named_at
        word = files[one.file].splitlines()[row].encode("utf-8")[column:].decode("utf-8")
        name = one.symbol.rpartition(".")[2].lower()
        assert word.lower().startswith((name, f"get{name}", f"is{name}")), (one.symbol, word)  # a server is asked at this place
    return {item.verb: {b.side: b for b in read[item]} for item in wanted}


def said(body: Body) -> dict[str, tuple[bool | None, str]]:
    return {".".join(f.at): (f.nullable, f.if_empty) for f in body.fields}


def details(body: Body) -> list[str]:
    return [o.detail for o in body.open]


def without_a_name(found: dict[str, dict[str, Body]]) -> list[str]:
    return [f.symbol for sides in found.values() for body in sides.values() for f in body.fields if f.named_at is None]


class ForgetfulFiles(dict):
    """Files that nobody may look at."""

    def items(self):
        raise AssertionError("a file was read")

    __iter__ = __getitem__ = keys = values = items


class NothingAsked(unittest.TestCase):
    def test_no_file_is_looked_at(self) -> None:
        self.assertEqual(DeclaredBodies().read("shop", ForgetfulFiles(), []), {})

    def test_a_handler_in_a_language_without_a_reader_is_open(self) -> None:
        route = Route("shop", "app/routes.php", 3, "POST", ("orders",), "show", handler_file="app/Orders.php", handler_lines=(4, 9))
        for body in DeclaredBodies().read("shop", {}, [route])[route]:
            self.assertEqual((body.fields, details(body)), ((), ["no reader for the types of .php"]))

    def test_the_pack_has_a_place_for_what_is_found(self) -> None:
        pack = tomllib.loads((ROOT / "packs/code-repo/types.toml").read_text("utf-8"))
        evidence = tomllib.loads((ROOT / "packs/code-repo/evidence.toml").read_text("utf-8"))
        self.assertIn(FIELD_UNTYPED, pack["gap_reasons"])
        self.assertIn(FIELD, evidence["kinds"]["code"]["node_types"])
        self.assertEqual(set(pack["types"][FIELD]["fields"]), {"path", "symbol", "type", "name", "side", "nullable"})


JAVA = "src/main/java/shop/"
WEB = "import org.springframework.web.bind.annotation.*;\nimport org.springframework.http.ResponseEntity;\nimport jakarta.validation.Valid;\n"


def java(**classes: str) -> dict[str, str]:
    return {f"{JAVA}{name}.java": f"package shop;\n{text}" for name, text in classes.items()}


@NEEDS_PARSERS
class Spring(unittest.TestCase):
    def read(self, handler: str, more: dict[str, str] | None = None, **classes: str) -> dict[str, Body]:
        controller = f"{WEB}import java.util.*;\n@RestController\nclass Orders {{\n  {handler}\n}}\n"
        (found,) = bodies_of(SpringRouteReader(), {**java(Orders=controller, **classes), **(more or {})}).values()
        return found

    REQUEST = """import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import com.fasterxml.jackson.annotation.*;
import java.util.List;
import lombok.Data;
@Data
class OrderRequest extends Base {
  @NotBlank @JsonProperty("receiver_name") private String receiverName;
  private String memo;
  @NotNull private String channel = "web";
  private int count;
  @JsonIgnore private String internal;
  @Valid private List<Line> lines;
  private Address address;
  static final String KIND = "x";
}
"""
    MORE = {
        "Base": "import jakarta.validation.constraints.NotNull;\nimport lombok.Data;\n@Data class Base { @NotNull private Long shopId; }",
        "Line": "import jakarta.validation.constraints.NotNull;\nrecord Line(@NotNull String sku, int quantity) {}",
        "Address": "import jakarta.validation.constraints.NotNull;\nrecord Address(@NotNull String city) {}"}

    def test_items_of_a_checked_request(self) -> None:
        body = self.read('@PostMapping("/orders") void add(@Valid @RequestBody OrderRequest body) {}', OrderRequest=self.REQUEST, **self.MORE)
        self.assertEqual(set(body), {REQUEST})  # `void` has no body
        self.assertEqual(without_a_name({"": body}), [])
        self.assertEqual(said(body[REQUEST]), {
            "shopId": (False, "refused"), "receiver_name": (False, "refused"), "memo": (True, "unconfirmed"), "channel": (False, "differs"),
            "count": (False, "unconfirmed"), "lines": (True, "unconfirmed"), "lines.[].sku": (False, "refused"),
            "lines.[].quantity": (False, "unconfirmed"), "address": (True, "unconfirmed"),
            "address.city": (False, "unconfirmed")})  # no `@Valid` leads to it
        self.assertEqual(body[REQUEST].open, ())
        name = next(f for f in body[REQUEST].fields if f.name == "receiver_name")
        self.assertEqual((name.file, name.line, name.symbol, name.type), (f"{JAVA}OrderRequest.java", 9, "OrderRequest.receiverName", "String"))
        self.assertEqual(name.node_id(REQUEST), f"field.shop/{JAVA}OrderRequest.java::OrderRequest.receiverName request")

    def test_without_valid_nothing_is_refused(self) -> None:
        for handler in ("@RequestBody OrderRequest body", "@Valid @RequestBody OrderRequest body, org.springframework.validation.BindingResult result"):
            body = self.read(f'@PostMapping("/orders") void add({handler}) {{}}', OrderRequest=self.REQUEST, **self.MORE)[REQUEST]
            self.assertEqual({f.if_empty for f in body.fields}, {"unconfirmed"}, handler)

    def test_a_group_or_an_annotation_of_another_library_refuses_nothing(self) -> None:
        for text in ("import jakarta.validation.constraints.NotNull;\nrecord R(@NotNull(groups = Later.class) String name) {}",
                     "import org.jetbrains.annotations.NotNull;\nrecord R(@NotNull String name) {}"):
            body = self.read('@PostMapping("/orders") void add(@Valid @RequestBody R body) {}', R=text)[REQUEST]
            self.assertEqual([f.if_empty for f in body.fields], ["unconfirmed"], text)

    def test_an_answer_through_wrappers_lists_and_generics(self) -> None:
        body = self.read(
            '@GetMapping("/orders") ResponseEntity<Page<OrderDto>> all() { return null; }',
            Page="import java.util.List;\nrecord Page<T>(List<T> content, int total) {}",
            OrderDto="import com.fasterxml.jackson.annotation.*;\n@JsonInclude(JsonInclude.Include.NON_NULL)\nclass OrderDto {\n"
                     "  private String name;\n  @JsonInclude(JsonInclude.Include.ALWAYS) public String memo;\n"
                     "  public String getName() { return name; }\n  public Status getStatus() { return null; }\n}\nenum Status { NEW }\n")[RESPONSE]
        self.assertEqual({k: v[1] for k, v in said(body).items()}, {
            "content": "unconfirmed", "content.[].name": "field-left-out", "content.[].memo": "passed-on",
            "content.[].status": "field-left-out", "total": "unconfirmed"})
        self.assertEqual(body.open, ())

    def test_an_answer_without_a_known_type_is_open(self) -> None:
        for kind, detail in (("ResponseEntity<?>", "?"), ("Map<String, Object>", "Map<String, Object>"), ("Object", "Object"),
                             ("ResponseEntity<Elsewhere>", "Elsewhere"), ("ResponseEntity", "ResponseEntity")):
            body = self.read(f'@GetMapping("/orders") {kind} all() {{ return null; }}')[RESPONSE]
            self.assertEqual((body.fields, details(body)), ((), [detail]))

    def test_a_request_that_is_read_by_hand_is_open(self) -> None:
        body = self.read('@PostMapping("/orders") void add(jakarta.servlet.http.HttpServletRequest raw) {}')[REQUEST]
        self.assertEqual((body.fields, details(body)), ((), ["raw"]))

    def test_names_made_by_a_rule_are_not_guessed(self) -> None:
        handler = '@GetMapping("/orders") R all() { return null; }'
        plain = "record R(String receiverName, @com.fasterxml.jackson.annotation.JsonProperty(\"n\") String name) {}"
        settings = {"src/main/resources/application.properties": "spring.jackson.property-naming-strategy=SNAKE_CASE\n"}
        rule = "import com.fasterxml.jackson.databind.annotation.JsonNaming;\n@JsonNaming(X.class) " + plain
        for text, more in ((plain, settings), (rule, {})):
            body = self.read(handler, more, R=text)[RESPONSE]
            self.assertEqual((list(said(body)), details(body)), (["n"], ["R.receiverName: its name in JSON is not certain"]))

    def test_a_class_above_that_is_not_here_leaves_an_open_place(self) -> None:
        body = self.read('@GetMapping("/orders") R all() { return null; }', R="import far.Base;\nclass R extends Base { public String name; }")[RESPONSE]
        self.assertEqual((list(said(body)), details(body)), (["name"], ["the class above R is not in this source"]))

    def test_a_getter_of_a_record_is_an_item_too(self) -> None:
        body = self.read('@GetMapping("/orders") R all() { return null; }', R="record R(String name, boolean isNew) { public Boolean isOld() { return true; } }")
        self.assertEqual((list(said(body[RESPONSE])), details(body[RESPONSE])), (["name", "old"], ["R.isNew: its name in JSON is not certain"]))

    def test_a_type_that_holds_itself_ends(self) -> None:
        body = self.read('@GetMapping("/orders") R all() { return null; }', R="import java.util.List;\nrecord R(String name, List<R> children) {}")[RESPONSE]
        self.assertEqual(list(said(body)), ["name", "children"])


class FastApi(unittest.TestCase):
    MODELS = """from enum import Enum
from typing import Any, Generic, Optional, TypeVar
from pydantic import BaseModel, Field
T = TypeVar("T")
class Kind(str, Enum):
    NEW = "new"
class Base(BaseModel):
    shop_id: int
class Line(BaseModel):
    sku: str
class Order(Base):
    receiver_name: str = Field(alias="receiverName")
    memo: Optional[str] = None
    channel: str = "web"
    kind: Kind
    lines: list[Line]
    late: "Line | None" = None
    _own: str = ""
class Page(BaseModel, Generic[T]):
    items: list[T]
class Loose(BaseModel):
    extra: dict[str, Any]
"""

    def read(self, handler: str, models: str = MODELS) -> dict[str, Body]:
        app = f"from fastapi import FastAPI, Body, Request\nfrom models import *\nfrom models import Line, Loose, Order, Page\napp = FastAPI()\n{handler}\n"
        (found,) = bodies_of(FastApiRouteReader(), {"main.py": app, "models.py": models}).values()
        return found

    def test_items_of_a_request(self) -> None:
        body = self.read("@app.post('/orders')\ndef add(order: Order) -> None: ...")
        self.assertEqual((set(body), without_a_name({"": body})), ({REQUEST}, []))
        self.assertEqual(said(body[REQUEST]), {
            "shop_id": (False, "refused"), "receiverName": (False, "refused"), "memo": (True, "unconfirmed"), "channel": (False, "differs"),
            "kind": (False, "refused"), "lines": (False, "refused"), "lines.[].sku": (False, "refused"), "late": (True, "unconfirmed"),
            "late.sku": (False, "refused")})
        self.assertEqual(body[REQUEST].open, ())

    def test_a_validator_before_the_check_may_put_something_in(self) -> None:
        models = "from pydantic import BaseModel, field_validator\nclass Order(BaseModel):\n    name: str\n" \
                 "    @field_validator('name', mode='before')\n    def fill(cls, v): return v or 'x'\nLine = Loose = Page = Order\n"
        self.assertEqual(said(self.read("@app.post('/orders')\ndef add(order: Order) -> None: ...", models)[REQUEST]), {"name": (False, "unconfirmed")})

    def test_the_mark_of_the_route_rules_the_answer(self) -> None:
        body = self.read("@app.get('/orders', response_model=Page[Order], response_model_exclude_none=True)\ndef all(): ...")[RESPONSE]
        self.assertEqual({v[1] for v in said(body).values()}, {"field-left-out"})
        self.assertIn("items.[].receiverName", said(body))
        body = self.read("@app.get('/orders', response_model_by_alias=False)\ndef one() -> Order: ...")[RESPONSE]
        self.assertIn("receiver_name", said(body))

    def test_what_has_no_type_is_open(self) -> None:
        for handler, side, detail in (
                ("@app.post('/o')\ndef add(raw: dict) -> None: ...", REQUEST, "dict"),
                ("@app.post('/o')\nasync def add(request: Request) -> None: ...", REQUEST, "request"),
                ("def taken(line: Line): ...\nfrom fastapi import Depends\n@app.post('/o')\ndef add(x=Depends(taken)) -> None: ...", REQUEST, "x"),
                ("@app.get('/o')\ndef one(): ...", RESPONSE, "one"),
                ("@app.get('/o')\ndef one() -> dict: ...", RESPONSE, "dict")):
            body = self.read(handler)[side]
            self.assertEqual((body.fields, details(body)), ((), [detail]), handler)
        body = self.read("@app.post('/o')\ndef add(raw: Loose) -> None: ...")[REQUEST]
        self.assertEqual((said(body), details(body)), ({"extra": (None, "unconfirmed")}, ["dict[str, Any]"]))

    def test_two_parameters_stand_under_their_names(self) -> None:
        body = self.read("@app.put('/o')\ndef put(line: Line, page: Page[Line]) -> None: ...")[REQUEST]
        self.assertEqual(list(said(body)), ["line", "line.sku", "page", "page.items", "page.items.[].sku"])


NEST = """import { Body, Controller, Get, Post, UseInterceptors, ClassSerializerInterceptor } from '@nestjs/common';
import { OrderDto, AddOrder, PartOrder } from './order.dto';
"""
DTO = """import { IsString, IsOptional, ValidateNested } from 'class-validator';
import { Expose, Exclude, Type } from 'class-transformer';
import { PartialType } from '@nestjs/mapped-types';
export class Line { @IsString() sku: string; }
export class AddOrder {
  @IsString() name: string;
  @IsOptional() @IsString() memo?: string;
  @IsString() channel: string = 'web';
  @ValidateNested({ each: true }) @Type(() => Line) lines: Line[];
  plain: Line;
}
export class PartOrder extends PartialType(AddOrder) {}
export class OrderDto { @Expose({ name: 'receiver_name' }) receiverName: string | null; @Exclude() inner: string; id: number; }
"""


@NEEDS_PARSERS
class Nest(unittest.TestCase):
    def read(self, handler: str, pipe: str = "app.useGlobalPipes(new ValidationPipe({ whitelist: true }));") -> dict[str, Body]:
        files = {
            "src/main.ts": "import { NestFactory } from '@nestjs/core';\nimport { ValidationPipe } from '@nestjs/common';\nimport { AppModule } from './app.module';\n"
                           f"async function start() {{ const app = await NestFactory.create(AppModule); {pipe} await app.listen(1); }}\nstart();\n",
            "src/app.module.ts": "import { Module } from '@nestjs/common';\nimport { Orders } from './orders';\n@Module({ controllers: [Orders] })\nexport class AppModule {}\n",
            "src/orders.ts": f"{NEST}@Controller('orders')\nexport class Orders {{\n  {handler}\n}}\n",
            "src/order.dto.ts": DTO}
        (found,) = bodies_of(NestRouteReader(), files).values()
        return found

    def test_the_pipe_refuses_what_its_decorators_say(self) -> None:
        body = self.read("@Post() add(@Body() body: AddOrder): Promise<void> { return null; }")
        self.assertEqual(set(body), {REQUEST})
        self.assertEqual(said(body[REQUEST]), {
            "name": (False, "refused"), "memo": (True, "unconfirmed"), "channel": (False, "differs"), "lines": (False, "unconfirmed"),
            "lines.[].sku": (False, "refused"), "plain": (False, "unconfirmed"), "plain.sku": (False, "unconfirmed")})

    def test_without_a_certain_pipe_nothing_is_refused(self) -> None:
        for pipe in ("", "app.useGlobalPipes(new ValidationPipe({ skipMissingProperties: true }));",
                     "app.useGlobalPipes(new Fill(), new ValidationPipe());"):
            body = self.read("@Post() add(@Body() body: AddOrder): void {}", pipe)[REQUEST]
            self.assertEqual({v[1] for v in said(body).values()}, {"unconfirmed"})
        body = self.read("@Post() add(@Body() body: PartOrder): void {}")[REQUEST]
        self.assertEqual(said(body)["name"], (True, "unconfirmed"))

    def test_names_of_an_answer_need_the_interceptor(self) -> None:
        with_it = self.read("@UseInterceptors(ClassSerializerInterceptor) @Get() all(): Promise<OrderDto[]> { return null; }")[RESPONSE]
        self.assertEqual((said(with_it), with_it.open), ({"[].receiver_name": (True, "unconfirmed"), "[].id": (False, "unconfirmed")}, ()))
        without = self.read("@Get() all(): Promise<OrderDto[]> { return null; }")[RESPONSE]
        self.assertEqual((list(said(without)), len(without.open)), (["[].id"], 2))

    def test_an_answer_without_a_type_is_open(self) -> None:
        body = self.read("@Get() all() { return []; }")[RESPONSE]
        self.assertEqual((body.fields, details(body)), ((), ["all"]))


TYPES = """export interface Order { name: string; memo?: string; note: string | null; both?: string | null; lines: Line[] }
export type Line = { sku: string };
export interface Page<T> { items: T[] }
export interface Bigger extends Order { extra: any }
"""


@NEEDS_PARSERS
class OtherHandlers(unittest.TestCase):
    def express(self, handler: str) -> dict[str, Body]:
        text = "import express, { Request, Response } from 'express';\nimport { Order, Line } from './types';\n" \
               f"const app = express();\n{handler}\n"
        (found,) = bodies_of(ExpressRouteReader(), {"app.ts": text, "types.ts": TYPES}).values()
        return found

    def test_express_with_written_types(self) -> None:
        body = self.express("app.post('/orders', (req: Request<{}, Line, Order>, res: Response<Line>) => { res.json(null); });")
        self.assertEqual((list(said(body[REQUEST]))[:2], list(said(body[RESPONSE]))), (["name", "memo"], ["sku"]))
        body = self.express("app.post('/orders', (req: Request, res: Response) => { const order: Line = req.body; });")
        self.assertEqual((list(said(body[REQUEST])), len(body[RESPONSE].open)), (["sku"], 1))

    def test_express_without_types_is_open(self) -> None:
        body = self.express("app.post('/orders', (req, res) => { res.json(req.body.name); });")
        self.assertEqual([(b.fields, len(b.open)) for b in body.values()], [((), 1), ((), 1)])

    def test_next(self) -> None:
        text = "import { NextResponse } from 'next/server';\nimport { Order, Line } from './types';\n" \
               "export async function POST(request: Request): Promise<NextResponse<Line>> {\n" \
               "  const order = (await request.json()) as Order;\n  return NextResponse.json({ sku: order.name });\n}\n"
        route = Route("shop", "app/orders/route.ts", 3, "POST", ("orders",), "POST", handler_file="app/orders/route.ts", handler_lines=(3, 6))
        request, answer = DeclaredBodies().read("shop", {"app/orders/route.ts": text, "app/orders/types.ts": TYPES}, [route])[route]
        self.assertEqual((list(said(request))[0], list(said(answer))), ("name", ["sku"]))


@NEEDS_PARSERS
class Requests(unittest.TestCase):
    def read(self, text: str, **more: str) -> dict[str, Body]:
        files = {"src/page.ts": f"import axios from 'axios';\nimport {{ Order, Line, Page, Bigger }} from './types';\n{text}\n", "src/types.ts": TYPES,
                 **{f"src/{n}.ts": t for n, t in more.items()}}
        (found,) = bodies_of(TsCallReader(), files).values()
        return found

    def test_axios_with_a_type_argument(self) -> None:
        body = self.read("export async function save(order: Order) { const { data } = await axios.post<Page<Line>>('/orders', order); return data; }")
        self.assertEqual((list(said(body[RESPONSE])), without_a_name({"": body})), (["items", "items.[].sku"], []))
        self.assertEqual(said(body[REQUEST]), {
            "name": (False, "unconfirmed"), "memo": (True, "field-left-out"), "note": (True, "passed-on"), "both": (True, "differs"),
            "lines": (False, "unconfirmed"), "lines.[].sku": (False, "unconfirmed")})

    def test_fetch_with_a_type_for_what_it_gives(self) -> None:
        for text in ("async function f() { const res = await fetch('/a'); const line: Line = await res.json(); return line; }",
                     "async function f() { const res = await fetch('/a'); if (!res.ok) throw 1; return (await res.json()) as Line; }",
                     "async function f(): Promise<Line> { const res = await fetch('/a'); return res.json(); }",
                     "function f(): Promise<Line> { return fetch('/a').then((r) => r.json()); }",
                     "function f() { return fetch('/a').then((r) => r.json()).then((line: Line) => line.sku); }"):
            body = self.read(text)
            self.assertEqual((set(body), list(said(body[RESPONSE]))), ({RESPONSE}, ["sku"]), text)

    def test_a_wrapper_with_a_type_argument(self) -> None:
        wrapper = "export async function send<T>(url: string, body: unknown): Promise<T> {\n" \
                  "  const res = await fetch(url, { method: 'POST', body: JSON.stringify(body) });\n  return res.json();\n}\n"
        body = self.read("import { send } from './net';\nexport const save = (order: Order) => send<Line>('/orders', order);", net=wrapper)
        self.assertEqual((list(said(body[REQUEST]))[0], list(said(body[RESPONSE]))), ("name", ["sku"]))

    def test_options_handed_to_a_wrapper(self) -> None:
        wrapper = "export async function send<T>(url: string, options?: RequestInit): Promise<T> {\n" \
                  "  const res = await fetch(url, { ...options, headers: {} });\n  return res.json();\n}\n"
        body = self.read("import { send } from './net';\nexport const save = (line: Line) => send<Order>('/a', { method: 'PUT', body: JSON.stringify(line) });",
                         net=wrapper)
        self.assertEqual((list(said(body[REQUEST])), list(said(body[RESPONSE]))[0]), (["sku"], "name"))
        self.assertEqual(set(self.read("import { send } from './net';\nexport const all = () => send<Order>('/a');", net=wrapper)), {RESPONSE})

    def test_another_variable_of_the_same_name_says_nothing(self) -> None:
        for text in ("async function f(all) { const res = await fetch('/a'); all.map((res) => res.json() as Line); return res; }",
                     "async function f(put) { const res = await fetch('/a'); const x = await res.json(); put((x: Line) => x as Line); }"):
            body = self.read(text)[RESPONSE]
            self.assertEqual((body.fields, len(body.open)), ((), 1), text)

    def test_what_an_inner_function_gives_back_is_not_the_result_of_the_wrapper(self) -> None:
        wrapper = "export async function load(url: string) {\n  const res = await fetch(url);\n  later(() => res);\n  return { ok: true };\n}\n"
        body = self.read("import { load } from './net';\nexport async function get() { const x = await load('/orders'); return x.data as Line; }",
                         net=wrapper)[RESPONSE]
        self.assertEqual((body.fields, len(body.open)), ((), 1))

    def test_a_wrapper_that_takes_something_out_of_the_answer_is_open(self) -> None:
        wrapper = "export async function load<T>(url: string): Promise<T> {\n  const res = await fetch(url);\n" \
                  "  const whole = await res.json();\n  return whole.data;\n}\n"
        body = self.read("import { load } from './net';\nexport const get = () => load<Line>('/orders');", net=wrapper)[RESPONSE]
        self.assertEqual((body.fields, len(body.open)), ((), 1))

    def test_what_has_no_type_is_open(self) -> None:
        body = self.read("async function f(name) { const r = await axios.post('/a', { name }); return r.data; }")
        self.assertEqual([(b.fields, len(b.open)) for b in body.values()], [((), 1), ((), 1)])
        body = self.read("async function f() { return axios.get<Bigger>('/a'); }")[RESPONSE]
        self.assertEqual((said(body)["extra"], details(body)), ((None, "unconfirmed"), ["any"]))


if __name__ == "__main__":
    unittest.main()

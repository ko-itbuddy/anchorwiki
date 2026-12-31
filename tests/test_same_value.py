"""One value on its way through a request: the item one program sends and the item the other reads. All code here is invented."""

from __future__ import annotations

import hashlib
import json
import sys
import tomllib
import unittest
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain.bodies import REQUEST, RESPONSE, Body, BodyField  # noqa: E402
from gungye_wiki.domain.removal import Deletions  # noqa: E402
from gungye_wiki.domain.reach import Link  # noqa: E402
from gungye_wiki.domain.same_value import one_value, same_items, touched  # noqa: E402
from gungye_wiki.adapters.analyzer.map_definitions import MapDefinitions  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.route_map.bodies import DeclaredBodies  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.application.fields_uc import FieldsOutcome, draw_fields  # noqa: E402
from gungye_wiki.application.gateway import apply_gateway_changes  # noqa: E402
from gungye_wiki.application.db_write_uc import DbFacts, ReadSource, write_db  # noqa: E402
from gungye_wiki.application.map_write_uc import write_map  # noqa: E402
from gungye_wiki.domain.code_facts import SymbolFact  # noqa: E402
from gungye_wiki.domain.code_map import CodeMap, CodePlace, MapLink, MapRoute, SourceIndex  # noqa: E402
from gungye_wiki.domain.model import TOOL_CHECKED, Anchor, Change, Drift, DriftStatus, Locator, Rows, Source  # noqa: E402
from gungye_wiki.ports.lsp import FieldUse, OpenPlace, ServerUse, ValuePlace  # noqa: E402
from gungye_wiki.ports.route_map import SourceFiles  # noqa: E402
from tests.rows_contract import PACK  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402


def item(source: str, *at: str) -> BodyField:
    return BodyField(source, "a.ts", 1, 1, f"T.{at[-1]}", at, "string", None, "unconfirmed")


def body(source: str, side: str, *ats: tuple[str, ...]) -> Body:
    return Body(side, "T", tuple(item(source, *at) for at in ats), ())


class TestPairs(unittest.TestCase):
    def pairs(self, sent: list[Body], read: list[Body]) -> list[tuple[str, str, str, tuple[str, ...], bool]]:
        return [(p.side, p.src.source, p.dst.source, p.src.at, p.only) for p in same_items(sent, read)]

    def test_a_request_leads_to_the_server_and_an_answer_back(self) -> None:
        web, api = ([body(name, side, ("name",)) for side in (REQUEST, RESPONSE)] for name in ("web", "api"))
        self.assertEqual(self.pairs(web, api), [(REQUEST, "web", "api", ("name",), True), (RESPONSE, "api", "web", ("name",), True)])

    def test_only_the_same_place_in_the_same_body_is_the_same_value(self) -> None:
        api = [body("api", RESPONSE, ("name",), ("lines", "[]", "name"), ("Memo",))]
        self.assertEqual(self.pairs([body("web", RESPONSE, ("order", "name"), ("lines", "[]", "name"), ("memo",))], api),
                         [(RESPONSE, "api", "web", ("lines", "[]", "name"), True)])
        self.assertEqual(self.pairs([body("web", REQUEST, ("name",))], api), [])

    def test_a_place_with_two_declarations_is_not_certain(self) -> None:
        two = Body(RESPONSE, "A | B", (item("api", "name"), BodyField("api", "a.ts", 9, 9, "B.name", ("name",), "string", None, "unconfirmed")), ())
        self.assertEqual([p[-1] for p in self.pairs([body("web", RESPONSE, ("name",))], [two])], [False, False])


class TestOneValue(unittest.TestCase):
    def test_all_that_is_tied_to_a_followed_item_and_nothing_else(self) -> None:
        pairs = [("a", "b"), ("c", "b"), ("x", "y")]
        self.assertEqual((one_value(["a"], pairs), one_value([], pairs)), ({"a", "b", "c"}, set()))


class TestTouched(unittest.TestCase):
    def of(self, *links: tuple[str, str, str], follow: tuple[str, ...] = ("name",)) -> tuple[set[str], set[tuple[str, str]]]:
        found = touched([Link(*one, "tool-checked") for one in links], follow)
        return set(found.routes), {(one.src, one.dst) for one in found.requests}

    def test_nothing_followed_touches_nothing(self) -> None:
        self.assertEqual(self.of(("load", "uses_value", "name"), ("GET /a", "routes", "load"), follow=()), (set(), set()))

    def test_the_way_from_the_statement_to_the_screens(self) -> None:
        links = [("load", "uses_value", "name"), ("load", "overrides", "Store.load"), ("show", "calls", "Store.load"), ("GET /a", "routes", "show"),
                 ("page", "requests", "GET /a"), ("GET /page", "routes", "page"), ("screen", "requests", "GET /page"),
                 ("other", "requests", "GET /b"), ("GET /b", "routes", "list"), ("list", "uses_value", "nick")]
        self.assertEqual(self.of(*links), ({"GET /a", "GET /page"}, {("page", "GET /a"), ("screen", "GET /page")}))

    def test_a_request_beside_the_statement_is_read_with_its_route(self) -> None:
        links = [("load", "uses_value", "name"), ("both", "calls", "load"), ("both", "calls", "Mail.send"), ("send", "overrides", "Mail.send"),
                 ("send", "requests", "POST /mail"), ("deep", "requests", "GET /deep"), ("send", "calls", "deep")]
        self.assertEqual(self.of(*links), ({"POST /mail"}, {("send", "POST /mail")}))


API = """package shop; import org.springframework.web.bind.annotation.*;
@RestController
class Orders {
  @GetMapping("/orders")
  Order one() { return load(); }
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
ONE, CART = (CodePlace("api", "Orders.java", f"Orders.{name}()", line, line + 1) for name, line in (("one", 4), ("cart", 6)))
SHOW, SHOW_CART = (CodePlace("web", "src/orders.ts", name, line, line) for name, line in (("show", 3), ("cart", 4)))
SENT, READ = "field.api/Orders.java::Order.receiverName response", "field.web/src/orders.ts::Order.receiverName response"
NAME, NICK = "column.db/shop/orders::receiver_name", "column.db/shop/orders::nick"


class Programs:
    """The code of the two programs, the wiki and the tool that finds a line again, all in memory: a commit is the text itself."""

    dump_format = "sqldump-5"

    def __init__(self) -> None:
        self.files = {"api": {"Orders.java": API}, "web": {"src/orders.ts": WEB}}
        source = {"kind": "code", "main_branch": "main", "settings_json": "{}"}
        self.stored = Rows({"source": [{"name": name, "location": f"../{name}", **source} for name in self.files]})
        self.opened: list[str] = []

    # of git
    def head(self, src) -> str:
        return hashlib.sha256(repr(self.files[src.name]).encode()).hexdigest()

    def blob_sha(self, src, commit: str, path: str) -> str:
        return commit

    def cited_commit_state(self, src: object, sha: str) -> str:
        return ""

    def closed_folders(self, src: object) -> tuple[str, ...]:
        return ()

    def list_files(self, src, commit: str) -> list[str]:
        return [*self.files[src.name]]

    def nothing(self, *_: object) -> dict:
        return {}

    submodules = has_nested = prefetch = ancestry = resolve = is_misread = last_changes = nothing

    # of the evidence
    def anchor(self, src, locator: Locator) -> Anchor:
        lines = self.files[src.name][locator.data["path"]].splitlines()[locator.data["line"] - 1:locator.data["line_end"]]
        return Anchor("code", {"sha256": hashlib.sha256("\n".join(lines).encode()).hexdigest(), "commit": locator.data["commit"], "blob": ""})

    def is_current(self, src, locator: Locator, anchor: Anchor) -> Drift:
        now = self.anchor(src, Locator("code", {**locator.data, "commit": ""}))
        return Drift(DriftStatus.SAME if now.data["sha256"] == anchor.data["sha256"] else DriftStatus.CHANGED)

    # of the wiki
    @contextmanager
    def look(self, dump_dir: str, *tables: str):
        yield self

    change = locked = look

    def everything(self) -> Rows:
        return self.stored.copy()

    def mark(self) -> str:
        return ""

    def deletions(self) -> Deletions:
        return Deletions(())

    def become(self, rows: Rows, *, of: str) -> None:
        self.stored = rows.copy()

    def keep(self, *_: object) -> tuple:
        return ()

    # of the tool that reads definitions
    def definitions(self, src, commit: str, path: str) -> tuple[SymbolFact, ...]:
        return MapDefinitions(self).definitions(src, commit, path)

    def show(self, src, commit: str, path: str) -> str:
        return self.files[src.name][path]

    # of a source
    def load(self, repo: str, root: str, readers) -> SourceFiles:
        self.opened.append(repo)
        return SourceFiles(dict(self.files[repo]))


@NEEDS_PARSERS
class TestInAWiki(unittest.TestCase):
    def setUp(self) -> None:
        self.all = Programs()

    def map(self, exact: bool = True, requests: bool = True) -> None:
        """The rows of the map, and two functions that each use a column."""
        routes = tuple(MapRoute("api", "GET", path, "Orders.java", at.line, at.line_end, at) for path, at in (("/orders", ONE), ("/carts", CART)))
        links = tuple(MapLink(at, at.line, at.line, "api", "GET", path, exact) for path, at in (("/orders", SHOW), ("/carts", SHOW_CART)) if requests)
        index = tuple(SourceIndex(n, self.all.head(Source(n, "code", "")), {"tree": "1"}, {"requests": "full"}) for n in ("web", "api"))
        done = write_map(LocalFS(ROOT), self.all, PACK, faults_of, self.all, self.all, CodeMap(index, routes=routes, links=links), kb_dir="/kb", dump_dir="")
        self.assertTrue(done.ok, done.errors)
        proof = {k: v for k, v in next(e for e in self.rows().table("evidence") if e["row_key"] == f"node:{ONE.node_id}").items() if k != "seq"}
        made = {"origin": "extract", "confidence": TOOL_CHECKED}
        changes = [Change("upsert", "node", {"id": i, "type": "column", "label": i.rpartition("/")[2], "summary": "", "attrs_json": '{"type":"TEXT"}', **made}) for i in (NAME, NICK)]
        changes.append(Change("upsert", "node", {"id": "bind.web//", "type": "binding", "label": "/", "summary": "", "attrs_json": '{"base":"/","client":"web","server":"api"}', **made}))
        changes += [Change("upsert", "edge", {"src": at.node_id, "rel": "uses_value", "dst": to, "attrs_json": '{"if_empty":"passed-on"}', **made})
                    for at, to in ((ONE, NAME), (CART, NICK))]
        changes += [Change("upsert", "evidence", {**proof, "row_key": key, "seq": 1}) for key in (
            "node:bind.web//", f"node:{NAME}", f"node:{NICK}", f"edge:{ONE.node_id}|uses_value|{NAME}", f"edge:{CART.node_id}|uses_value|{NICK}")]
        updated, result = apply_gateway_changes(self.rows(), changes, PACK, faults_of, by_tool=True)
        self.assertTrue(result.ok, result.error)
        self.all.stored = updated

    def draw(self, *follow: str, **more: object) -> FieldsOutcome:
        done = draw_fields(LocalFS(ROOT), self.all, PACK, faults_of, self.all, self.all, lambda given: self.all, DeclaredBodies, self.all.definitions,
                           kb_dir="/kb", dump_dir="", follow=follow, **more)
        self.assertTrue(done.ok, done.errors)
        return done

    def rows(self) -> Rows:
        return self.all.stored

    def bytes(self) -> set[str]:
        return {repr(sorted(row.items())) for table in ("node", "edge", "evidence") for row in self.rows().table(table)}

    def fields(self) -> set[str]:
        return {n["id"] for n in self.rows().table("node") if n["type"] == "field"}

    def same(self) -> dict[tuple[str, str], str]:
        return {(e["src"], e["dst"]): e["confidence"] for e in self.rows().table("edge") if e["rel"] == "same_value"}

    def test_the_same_name_without_a_request_gives_nothing(self) -> None:
        self.map(requests=False)
        self.draw(NAME)
        self.assertEqual((self.same(), self.fields()), ({}, {SENT, *(SENT.replace("receiverName", name) for name in ("nick", "rest"))}))

    def test_nothing_followed_opens_nothing_and_writes_nothing(self) -> None:
        self.map()
        before = self.bytes()
        self.assertTrue(self.draw().silent)
        self.assertEqual((self.all.opened, self.bytes()), ([], before))

    def test_only_the_request_of_the_followed_column_ties_two_items(self) -> None:
        self.map()
        done = self.draw(NAME)
        self.assertEqual((done.routes, done.requests, done.pairs, self.same()), (1, 1, 1, {(SENT, READ): TOOL_CHECKED}))
        self.assertFalse([one for one in self.fields() if "Cart" in one or "Alone" in one])
        cited = [json.loads(e["locator_json"]) for e in self.rows().table("evidence") if e["row_key"] == f"edge:{SENT}|same_value|{READ}"]
        self.assertEqual([(c["path"], c["line"]) for c in cited], [("src/orders.ts", 3), ("Orders.java", 9), ("src/orders.ts", 1)])
        left = [a for n in self.rows().table("node") if n["type"] == "gap" and (a := json.loads(n["attrs_json"]))["reason"] == "field-untyped"]
        self.assertEqual([(g["kind"], g["reason"], g["from"], g["raw"].split()[:2]) for g in left], [("field", "field-untyped", ONE.node_id, ["response", "rest"])])

    def test_a_relation_from_an_id_without_a_file_stays_and_is_named(self) -> None:
        self.map()
        usual = self.draw(NAME)
        asks = next(e for e in self.rows().table("edge") if e["src"] == SHOW.node_id and e["rel"] == "requests")
        shown = next(n for n in self.rows().table("node") if n["id"] == SHOW.node_id)
        proof = {k: v for k, v in next(e for e in self.rows().table("evidence") if e["row_key"] == f"node:{ONE.node_id}").items() if k != "seq"}
        by_hand = {"origin": "agent", "confidence": "heuristic"}
        rows = [("node", {**shown, "id": one, "label": one, **by_hand}) for one in ("function:pond", "function:reed")]
        rows += [("edge", {**asks, "src": "function:pond", **by_hand}), ("edge", {**asks, "src": "function:reed", "rel": "uses_value", "dst": READ, **by_hand})]
        changes = [Change("upsert", table, row) for table, row in rows]
        changes += [Change("upsert", "evidence", {**proof, "row_key": key, "seq": 1}) for key in (
            "node:function:pond", "node:function:reed", f"edge:function:pond|{asks['rel']}|{asks['dst']}", f"edge:function:reed|uses_value|{READ}")]
        self.all.stored, result = apply_gateway_changes(self.rows(), changes, PACK, faults_of, by_tool=True)
        self.assertTrue(result.ok, result.error)
        for full in (False, True):
            done = self.draw(NAME, full=full)
            self.assertEqual((done.without_file, done.routes, done.requests, done.pairs), (("function:pond", "function:reed"), 1, 1, usual.pairs))
            self.assertLessEqual({("function:pond", asks["dst"]), ("function:reed", READ)}, {(e["src"], e["dst"]) for e in self.rows().table("edge")})

    def test_a_request_that_is_not_certain_ties_nothing_for_certain(self) -> None:
        self.map(exact=False)
        self.draw(NAME)
        self.assertEqual(self.same(), {(SENT, READ): "heuristic"})

    def test_a_second_run_reads_nothing_and_a_full_one_changes_nothing(self) -> None:
        self.map()
        self.draw(NAME)
        before, self.all.opened = self.bytes(), []
        self.assertTrue(self.draw(NAME).unchanged)
        self.assertEqual((self.all.opened, self.bytes()), ([], before))
        self.assertFalse(self.draw(NAME, full=True).unchanged)
        self.assertEqual((sorted(self.all.opened), self.bytes()), (["api", "web"], before))
        self.map()  # the next map leaves the items alone
        self.assertEqual(self.bytes(), before)

    def test_a_source_that_changed_is_read_again_after_the_map(self) -> None:
        self.map()
        self.draw(NAME)
        self.all.files["web"]["src/orders.ts"] = WEB.replace("{ receiverName: string; memo", "{ receiver: string; memo")
        done = self.draw(NAME)
        self.assertEqual((list(done.left), set(self.same())), (["web"], {(SENT, READ)}))  # the map has not read it yet
        self.map()
        self.draw(NAME)
        self.assertEqual((self.same(), SENT in self.fields(), READ in self.fields()), ({}, True, False))

    def test_what_is_no_longer_followed_goes_and_comes_back(self) -> None:
        self.map()
        before = self.bytes()
        for _ in range(2):
            self.draw(NAME)
            self.assertEqual(set(self.same()), {(SENT, READ)})
            self.all.opened = []
            self.draw()
            self.assertEqual((self.all.opened, self.bytes()), ([], before))
        self.draw(NICK)
        self.assertEqual(set(self.same()), {(SENT.replace("Order.r", "Cart.r"), READ.replace("Order.r", "Cart.r"))})


class Servers:
    """A language server that names the places it is given; for a language that it has none, it says why."""

    def __init__(self, **uses: FieldUse) -> None:
        self.by_language, self.asked, self.closed = uses, list[tuple[str, int, int]](), 0

    def open(self, source: str, language: str, files: dict[str, str], *, routes: bool = True, values: bool = False):
        self.language = language
        return self if values and not routes and language in self.by_language else None

    def if_empty(self, file: str, row: int, column: int) -> FieldUse:
        self.asked.append((file, row, column))
        return self.by_language[self.language]

    def uses(self) -> list[ServerUse]:
        return [ServerUse("web", "typescript", "ts", "", "missing", "not installed")]

    def done(self, server: object) -> None:
        self.closed += 1


def place(file: str, line: int, word: str, does: str = "uses", seen: int = 0) -> ValuePlace:
    return ValuePlace(file, line - 1, 0, 1, does, word, "test", (seen or line) - 1)


@NEEDS_PARSERS
class TestWhoUsesAnItem(TestInAWiki):
    def uses(self) -> dict[tuple[str, str, str], tuple[str, list[tuple[int, str]]]]:
        said: dict[str, list[tuple[int, str]]] = {}
        for e in self.rows().table("evidence"):
            at = json.loads(e["locator_json"])
            said.setdefault(e["row_key"], []).append((at.get("line", 0), at.get("said", "")))
        return {(e["src"].rpartition("::")[2], e["rel"], e["dst"].rpartition("::")[2]): (json.loads(e["attrs_json"])["if_empty"], said[f"edge:{e['src']}|{e['rel']}|{e['dst']}"])
                for e in self.rows().table("edge") if e["rel"] in ("uses_value", "sets_value") and e["dst"].startswith("field.")}

    def open(self, reason: str) -> list[dict]:
        return [a for n in self.rows().table("node") if n["type"] == "gap" and (a := json.loads(n["attrs_json"]))["reason"] == reason]

    def test_a_followed_column_alone_asks_no_server_and_says_what_is_not_proved(self) -> None:
        self.map()
        servers = Servers()
        self.draw(NAME, servers=servers)
        self.assertEqual((servers.asked, self.uses()), ([], {}))
        self.assertEqual({(g["from"], g["raw"]) for g in self.open("field-not-tied")},
                         {(at.node_id, "which item holds orders.receiver_name") for at in (ONE, SHOW)})
        self.assertIn(SENT, json.loads(next(g for g in self.open("field-not-tied") if g["from"] == ONE.node_id)["candidates"]))

    def test_a_followed_item_and_the_one_it_is_read_as_get_the_words_of_the_places(self) -> None:
        self.map()
        servers = Servers(java=FieldUse((place("Orders.java", 5, "passed-on"), place("Orders.java", 5, "refused", seen=4), place("Orders.java", 9, "unconfirmed", "sets"))),
                          typescript=FieldUse((place("src/orders.ts", 3, "fails"),), (OpenPlace("src/orders.ts", 3, 1, "whole-object"),), ("two files were not read",)))
        done = self.draw(NAME, SENT, servers=servers)
        item = "Order.receiverName response"
        self.assertEqual(self.uses(), {
            ("Orders.one()", "uses_value", item): ("differs", [(5, "refused"), (4, ""), (5, "passed-on")]),
            ("Order", "sets_value", item): ("unconfirmed", [(9, "unconfirmed")]),
            ("show", "uses_value", item): ("fails", [(3, "fails")])})
        self.assertEqual(servers.asked, [("Orders.java", 8, API.splitlines()[8].index("receiverName")), ("src/orders.ts", 0, WEB.index("receiverName"))])
        self.assertEqual((done.uses, servers.closed, done.whole), (3, 2, True))
        self.assertEqual({(g["raw"], tuple(json.loads(g["candidates"]))) for g in self.open("field-use-open")},
                         {("Order.receiverName: whole-object", (READ,)), ("Order.receiverName: two files were not read", (READ,))})
        before, servers.asked = self.bytes(), []
        self.assertTrue(self.draw(NAME, SENT, servers=servers).unchanged)
        self.map()
        self.draw(NAME, SENT, servers=servers, full=True)
        self.assertEqual(self.bytes(), before)
        order = "cla.api/Orders.java::Order"
        self.assertIn(order, {n["id"] for n in self.rows().table("node")})
        self.draw(NAME, servers=servers)
        self.assertEqual((self.uses(), self.open("field-use-open")), ({}, []))
        self.assertLessEqual({ONE.node_id, SHOW.node_id}, (left := {n["id"] for n in self.rows().table("node")}))
        self.assertNotIn(order, left)  # only the item needed its row

    def test_without_a_server_an_open_place_says_so(self) -> None:
        self.map()
        self.draw(NAME, SENT, servers=Servers(java=FieldUse()))
        self.assertEqual([g["raw"] for g in self.open("field-use-open")], ["Order.receiverName: no typescript language server was asked: not installed"])
        self.draw(NAME, SENT, full=True)
        self.assertEqual({g["raw"].partition(": ")[2] for g in self.open("field-use-open")},
                         {f"no {one} language server was asked: the language servers are turned off" for one in ("java", "typescript")})

    def test_a_use_on_another_route_reads_that_one_too_and_then_rests(self) -> None:
        self.map()
        servers = Servers(java=FieldUse((place("Orders.java", 7, "passed-on"),)), typescript=FieldUse())
        done = self.draw(NAME, SENT, servers=servers)
        self.assertEqual((done.routes, done.whole), (2, True))
        self.assertTrue(self.draw(NAME, SENT, servers=servers).unchanged)

    def test_a_rule_of_the_framework_stands_before_the_places_behind_it(self) -> None:
        self.all.files["api"]["Orders.java"] = API.replace("public Object rest", "@com.fasterxml.jackson.annotation.JsonInclude(com.fasterxml.jackson.annotation.JsonInclude.Include.NON_NULL) public String rest")
        self.map()
        self.draw(NAME, SENT.replace("receiverName", "rest"), servers=Servers(java=FieldUse((place("Orders.java", 5, "passed-on", "sets"),))))
        self.assertEqual(self.uses(), {("Orders.one()", "sets_value", "Order.rest response"): ("field-left-out", [(9, "field-left-out"), (5, "passed-on")])})

    def test_the_step_of_the_tables_leaves_the_uses_of_items(self) -> None:
        self.map()
        self.draw(NAME, SENT, servers=Servers(java=FieldUse((place("Orders.java", 5, "passed-on"),)), typescript=FieldUse()))
        before = self.uses()
        facts = DbFacts(sources={"api": ReadSource(self.all.head(Source("api", "code", "")), {"tables": "1"}, {"tables": "full"}, {}, uses=True)})
        done = write_db(LocalFS(ROOT), self.all, PACK, faults_of, self.all, self.all, facts, self.all.definitions, kb_dir="/kb", dump_dir="")
        self.assertEqual((done.ok, done.errors, {key.rpartition("|")[2].partition(".")[0] for key in done.deleted}), (True, (), {"column"}))  # these facts lack them
        self.assertEqual((len(before), self.uses()), (1, before))

    def test_an_item_that_no_body_has_is_told(self) -> None:
        self.map()
        gone = SENT.replace("receiverName", "gone")
        self.assertEqual(self.draw(NAME, gone).unknown, (gone,))


for name in [n for n in vars(TestInAWiki) if n.startswith("test_")]:
    setattr(TestWhoUsesAnItem, name, None)  # they are run once


class TestTheCatalogue(unittest.TestCase):
    def test_the_relation_leads_from_the_sender_to_the_reader(self) -> None:
        types = tomllib.loads((ROOT / "packs/code-repo/types.toml").read_text(encoding="utf-8"))["rels"]["same_value"]
        meant = tomllib.loads((ROOT / "packs/relations.toml").read_text(encoding="utf-8"))["same_value"]
        self.assertEqual((types["src"], types["dst"], types["writer"]), (["field"], ["field"], "tool"))
        self.assertEqual((meant["way"], meant["follows"], meant["between"]), ("one", "dst", [["column", "column"]]))


if __name__ == "__main__":
    unittest.main()

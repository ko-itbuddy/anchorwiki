"""`map.py --kb` on small invented repositories: what is stored, refused, kept and reported."""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.route_map.commit_tree import CommitSourceTree  # noqa: E402
from kagkit.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from kagkit.application.map_kb_uc import MapPlan, translate  # noqa: E402
from kagkit.application.map_uc import Health, RouteMap, build_route_map  # noqa: E402
from kagkit.application.review_uc import add_review_verdict, promote_row  # noqa: E402
from kagkit.domain.model import Source  # noqa: E402
from kagkit.domain.route_map import Binding, Call, Gap, Link, MapConfig, Route, SourceConfig, Unread  # noqa: E402
from kagkit.domain.validator import validate_rows  # noqa: E402
from kagkit.ports.lsp import Place, ServerFailed, ServerUse  # noqa: E402
from scripts import add_source, check, extract, fetch, init, record  # noqa: E402
from scripts import map as map_cli  # noqa: E402
from scripts._wiring import make_vcs_by_kind  # noqa: E402
from test_map_write import CLOCK, PACK, commit, git  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402

WEB = """export function list() {
  return fetch(`${API_URL}/orders`);
}
export function one(id: string) {
  return fetch(`${API_URL}/orders/${id}`);
}
export function gone() {
  return fetch(`${API_URL}/nowhere`);
}
export function dynamic(url: string) {
  return fetch(url);
}
"""
API = """@RestController
@RequestMapping("/orders")
class Orders {
  @GetMapping
  List<Order> list() { return all(); }
  @GetMapping("/{id}")
  Order one(Long id) { return find(id); }
}
"""
SHOP = """<?php
Route::get('carts', 'CartController@show');
Route::get(PATHS['x'], 'CartController@x');
"""
LIST, ONE = "route.api/GET /v1/orders", "route.api/GET /v1/orders/{}"
BIND = "bind.web/API_URL"
SHOP_ONLY = '\n[fallback_ok]\nshop = "test"\n'  # the PHP server is missing in these tests
FALLBACK = SHOP_ONLY + 'web = "test"\napi = "test"\n'
SUFFIXES = {"typescript": (".ts", ".js"), "java": (".java",), "php": (".php",), "python": (".py",)}
PINNED = {"typescript": "1.0", "java": "2.0", "spring": "3.0", "php": "4.0", "python": "5.0"}


class StandIn:
    """Language servers that start and answer "I do not know", or fail the way `states` says."""

    def __init__(self, states: dict[str, str], versions: dict[str, str]) -> None:
        self.states, self.versions = states, {**PINNED, **versions}
        self.account: list[ServerUse] = []
        self.closed = False

    def open(self, source: str, language: str, files: dict[str, str]):
        if not any(name.endswith(SUFFIXES[language]) for name in files):
            return None
        state = self.states.get(language, "used")
        self.account.append(ServerUse(
            source, language, language, self.versions[language] if state != "missing" else "",
            "used" if state == "breaks" else state, "" if state in ("used", "breaks") else "why"))
        return self if state in ("used", "breaks") else None

    def definition(self, file: str, row: int, column: int) -> list:
        source, language = self.account[-1].source, self.account[-1].language
        if self.states.get(language) == "breaks":
            self.account[-1] = ServerUse(source, language, language, self.versions[language], "failed", "no answer")
            raise ServerFailed("no answer")
        return []

    implementations = definition

    def framework_routes(self) -> None:
        return None

    def done(self, server: object) -> None: ...

    def uses(self) -> list[ServerUse]:
        return list(self.account)

    def close(self) -> None:
        self.closed = True


def run(main, *args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(list(args))
        except SystemExit as stop:
            code = int(stop.code or 0)
    return code, out.getvalue(), err.getvalue()


class KbCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.template = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        settings = {"api": {"map": {"prefix": "/v1"}}, "shop": {"map": {"file_prefixes": {"routes/api.php": "/api"}}}}
        kb = str(cls.template / "kb")
        assert run(init.main, "--kb", kb, "--pack", str(ROOT / "packs" / "code-repo"))[0] == 0
        for name, files in (
            ("web", {"src/orders.ts": WEB}), ("api", {"src/main/java/Orders.java": API}), ("shop", {"routes/api.php": SHOP})
        ):
            (cls.template / name).mkdir()
            git(cls.template / name, "init", "-b", "main")
            commit(cls.template / name, files)
            done = run(
                add_source.main, name, f"../{name}", "--kb", kb, "--kind", "code", "--branch", "main",
                "--settings", json.dumps(settings.get(name, {})),
            )
            assert done[0] == 0, done

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(self.template, self.root, dirs_exist_ok=True)
        self.kb = self.root / "kb"
        self.dumps = str(self.kb / "dumps")
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as config:
            config.write(SHOP_ONLY)
        self.states: dict[str, str] = {"php": "missing"}
        self.versions: dict[str, str] = {}
        self.started: list[StandIn] = []
        self.enterContext(mock.patch.object(map_cli, "LocalServers", self.stand_in))
        for module in (map_cli, check):
            self.enterContext(mock.patch.object(module, "pinned_versions", lambda: PINNED))

    def stand_in(self) -> StandIn:
        self.started.append(StandIn(self.states, self.versions))
        return self.started[-1]

    def allow(self, fallback: str) -> None:
        config = self.kb / "kb.toml"
        text = config.read_text(encoding="utf-8")
        config.write_text(text.partition("\n[fallback_ok]")[0] + fallback, encoding="utf-8")

    def index(self, source: str) -> dict[str, str]:
        row = self.rows().get("node", (f"idx.{source}/",))
        return json.loads(row["attrs_json"]) if row else {}

    def map(self, *args: str, code: int = 0) -> tuple[str, str]:
        done = run(map_cli.main, "--kb", str(self.kb), *args)
        self.assertEqual(done[0], code, done)
        return done[1], done[2]

    def extract(self) -> None:
        for command in (fetch.main, extract.main):
            done = run(command, "--kb", str(self.kb))
            self.assertEqual(done[0], 0, done)

    def rows(self):
        return SqlDumpCodec().read(self.dumps)

    def bytes(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in Path(self.dumps).iterdir()}

    def edges(self, rel: str) -> dict[tuple[str, str], str]:
        return {(e["src"], e["dst"]): e["confidence"] for e in self.rows().table("edge") if e["rel"] == rel}

    def gaps(self, reason: str) -> list[dict]:
        return json.loads(self.map("--gaps", "--reason", reason, "--json")[0])

    def record(self, table: str, row: dict, gap: str = "") -> tuple[int, str, str]:
        row = {"origin": "agent", "confidence": "heuristic", **row}
        named = ["--gap", gap] if gap else []
        return run(record.main, table, "--kb", str(self.kb), "--json", json.dumps(row), *named)

    def bind(self) -> None:
        attrs = {"client": "web", "base": "API_URL", "server": "api", "prefix": "/v1"}
        row = {"id": BIND, "type": "binding", "label": "API_URL", "summary": "", "attrs_json": json.dumps(attrs)}
        done = self.record("node", row, self.gaps("base-unbound")[0]["id"])
        self.assertEqual(done[0], 0, done)

    def c15(self, *args: str) -> str:
        return next(x for x in run(check.main, "--kb", str(self.kb), *args)[1].splitlines() if "C15" in x)


STORE = """package p;
interface Store { void save(int x); }
class SqlStore implements Store {
  public void save(int x) { check(); }
  void check() {}
}
class Service {
  Store store;
  int ready = SqlStore.zero();
  void run() { store.save(1); this.done(); other.save(2); String.valueOf(1); }
  void done() { done(); }
}
"""


class Knowing(StandIn):
    """Also answers about STORE: two names it knows, one implementation, one it does not know."""

    def _at(self, word: str, nth: int = 0) -> Place:
        rows = STORE.splitlines()
        row = [i for i, line in enumerate(rows) if word in line][nth]
        return Place("src/Store.java", row, rows[row].index(word), rows[row].index(word) + len(word))

    def definition(self, file: str, row: int, column: int) -> list[Place]:
        rest = STORE.splitlines()[row][column:] if file == "src/Store.java" else ""
        return [self._at("save")] if rest.startswith("save(1)") else []

    def implementations(self, file: str, row: int, column: int) -> list[Place]:
        return [self._at("save", 1)]


@NEEDS_PARSERS
class TestCallsInsideASource(KbCase):
    RUN, SAVE, SQL, CHECK, DONE = (
        f"fn.api/src/Store.java::{n}" for n in ("Service.run", "Store.save", "SqlStore.save", "SqlStore.check", "Service.done"))

    def setUp(self) -> None:
        super().setUp()
        commit(self.root / "api", {"src/Store.java": STORE})

    def stand_in(self) -> StandIn:
        self.started.append(Knowing(self.states, self.versions))
        return self.started[-1]

    def opened(self) -> set[tuple[str, str]]:
        return {(u.source, u.language) for s in self.started for u in s.account}

    def test_certain_calls_and_implementations_are_stored(self) -> None:
        out, _ = self.map()
        sure = "tool-checked"
        self.assertEqual(self.edges("calls"), {(self.RUN, self.SAVE): sure, (self.RUN, self.DONE): sure, (self.SQL, self.CHECK): sure})
        self.assertEqual(self.edges("overrides"), {(self.SQL, self.SAVE): sure})
        self.assertIn("calls inside api: 4 certain, 1 uncertain,", out)
        self.assertIn("function_calls=3 overrides=1", out)
        (gap,) = self.gaps("call-unresolved")
        self.assertEqual((gap["waits"], gap["closed_by"], gap["at"]), (1, "tool", "api:src/Store.java:10"))
        proof = next(e for e in self.rows().table("evidence") if e["row_key"] == f"edge:{self.RUN}|calls|{self.SAVE}")
        self.assertEqual(json.loads(proof["locator_json"])["line"], 10)
        self.assertEqual(self.index("api")["coverage"], "calls=partial requests=full routes=full")

    def test_a_run_without_changes_reads_nothing_and_a_full_one_gives_the_same(self) -> None:
        self.states.clear()
        self.map()
        before = self.bytes()
        self.started.clear()
        self.assertIn("nothing was read: api, shop, web", self.map()[0])
        self.assertEqual((self.opened(), self.bytes()), (set(), before))
        self.map("--full")
        self.assertEqual(self.bytes(), before)

    def test_only_changed_sources_have_their_calls_read_again(self) -> None:
        self.states.clear()
        self.map()
        calls, gaps = self.edges("calls"), self.gaps("call-unresolved")
        of_api = [n for n in self.rows().table("node") if "api/src" in n["id"]]
        self.assertGreater(len(of_api), 4)
        commit(self.root / "web", {"src/more.ts": "function a() { b(); }\nfunction b() {}\n"})
        out, _ = self.map()
        self.assertIn("their calls were not read again: api, shop", out)
        self.assertIn(" lowered=0 ", out)
        self.assertEqual([n for n in self.rows().table("node") if "api/src" in n["id"]], of_api)
        more = ("fn.web/src/more.ts::a", "fn.web/src/more.ts::b")
        self.assertEqual(self.edges("calls"), {**calls, more: "tool-checked"})
        self.assertEqual(self.gaps("call-unresolved"), gaps)
        before = self.bytes()
        self.map("--full")
        self.assertEqual(self.bytes(), before)

    def test_calls_that_are_gone_are_deleted_with_their_functions(self) -> None:
        self.map()
        commit(self.root / "api", {"src/Store.java": STORE.replace("this.done(); ", "")})
        self.map()
        self.assertNotIn((self.RUN, self.DONE), self.edges("calls"))
        self.assertIsNone(self.rows().get("node", (self.DONE,)))
        self.assertIn((self.RUN, self.SAVE), self.edges("calls"))

    def test_a_missing_server_stores_no_calls(self) -> None:
        self.states["java"] = "missing"
        out, err = self.map(code=1)
        self.assertEqual((self.edges("calls"), self.edges("overrides"), self.index("api")), ({}, {}, {}))
        self.assertEqual((out.count("language server api: java"), err.count("java language server missing")), (1, 1))
        self.allow(FALLBACK)
        self.map()
        self.assertEqual([(g["waits"], g["raw"]) for g in self.gaps("no-analyzer") if "api:" in g["at"]], [(1, "java missing")])

    def test_a_python_source_needs_its_server_and_keeps_what_the_map_read(self) -> None:
        commit(self.root / "web", {"tools.py": "class Pack:\n    pass\n\n\ndef pack():\n    return Pack()\n", "bad.py": "def (\n"})
        self.states["python"] = "missing"
        self.assertIn("FAIL map web: python language server missing", self.map(code=1)[1])
        self.states["python"] = "used"
        self.map()
        call = {("fn.web/tools.py::pack", "cla.web/tools.py::Pack"): "tool-checked"}
        self.assertEqual({k: v for k, v in self.edges("calls").items() if "tools.py" in k[0]}, call)
        self.assertEqual([g["at"] for g in self.gaps("parse-error")], ["web:bad.py:1"])
        self.extract()
        self.assertEqual({k: v for k, v in self.edges("calls").items() if "tools.py" in k[0]}, call)
        self.map("--full")
        before = self.bytes()
        self.extract()
        self.map("--full")
        self.assertEqual(self.bytes(), before)

    def test_a_hand_cannot_write_these_relations(self) -> None:
        self.map()
        for rel in ("calls", "overrides"):
            edge = {"src": self.CHECK, "rel": rel, "dst": self.RUN}
            self.assertIn("drawn by tools", self.record("edge", edge)[2])

    def test_check_names_an_index_without_calls(self) -> None:
        with mock.patch.object(map_cli, "make_callers", lambda servers: ()):
            self.map()
        self.assertRegex(self.c15(), r"^WARN .*api: the calls inside it were not read")
        self.assertRegex(self.c15("--gate", "merge"), "^FAIL")
        self.map()
        self.assertNotIn("were not read", self.c15())


@NEEDS_PARSERS
class TestMapIntoKb(KbCase):
    def test_one_binding_turns_waiting_calls_into_links(self) -> None:
        out, _ = self.map()
        self.assertIn("ok map calls=4 routes=3 links=0", out)
        gap = self.gaps("base-unbound")
        self.assertEqual([(g["waits"], g["base"], g["at"]) for g in gap], [(3, "API_URL", "web:src/orders.ts:2")])
        self.assertEqual(self.edges("requests"), {})
        self.assertEqual(
            self.edges("routes"),
            {
                (LIST, "fn.api/src/main/java/Orders.java::Orders.list"): "tool-checked",
                (ONE, "fn.api/src/main/java/Orders.java::Orders.one"): "tool-checked",
            },
        )

        self.bind()
        self.map()
        links = {("fn.web/src/orders.ts::list", LIST), ("fn.web/src/orders.ts::one", ONE)}
        # The binding is a model's and not reviewed: neither are the links that rest on it.
        self.assertEqual(self.edges("requests"), dict.fromkeys(links, "heuristic"))
        self.assertEqual([(g["path"], g["closed_by"]) for g in self.gaps("no-route")], [("/v1/nowhere", "person")])
        self.assertEqual(self.gaps("base-unbound"), [])

        done = add_review_verdict(
            SqlDumpCodec(), CLOCK, self.dumps, PACK, row_key=f"node:{BIND}", verdict="pass", reason="read both"
        )
        self.assertTrue(done.ok, done.error)
        self.assertTrue(promote_row(SqlDumpCodec(), self.dumps, PACK, f"node:{BIND}").ok)
        self.map()
        self.assertEqual(self.edges("requests"), dict.fromkeys(links, "tool-checked"))
        before = self.bytes()
        self.map()
        self.assertEqual(self.bytes(), before)

    def test_parsing_alone_is_stored_only_with_a_reason(self) -> None:
        self.allow("")
        before = self.bytes()
        _, err = self.map("--servers", "off", code=1)
        self.assertEqual(err.count("to accept parsing instead"), 3)
        self.assertEqual((self.bytes(), self.started), (before, []))

        self.allow(FALLBACK.replace('api = "test"\n', ""))
        _, err = self.map("--servers", "off", code=1)
        self.assertIn("FAIL map api: java language server off", err)
        self.assertNotIn("FAIL map web", err)
        self.assertEqual({n["id"] for n in self.rows().table("node") if n["type"] == "source_index"}, {"idx.web/", "idx.shop/"})
        self.assertIn("api: not indexed", self.map("--status", code=1)[0])

        self.allow(FALLBACK.replace('web = "test"\n', ""))
        self.assertIn("web: read by parsing without its language server, and kb.toml", self.c15())

    def test_servers_are_asked_first_and_named_in_the_index(self) -> None:
        self.states.clear()
        out, _ = self.map()
        self.assertIn("language server web: typescript@1.0 used", out)
        self.assertIn("language server api: java@2.0 used", out)
        self.assertTrue(all(s.closed for s in self.started))
        web, api, shop = (self.index(n) for n in ("web", "api", "shop"))
        self.assertEqual((web["methods"], api["methods"], shop["methods"]), (
            "calls=server requests=server routes=none", "calls=server requests=server routes=server",
            "calls=server requests=server routes=server"))
        self.assertIn("lsp.php@4.0", shop["analyzers"].split())
        self.assertIn("lsp.typescript@1.0", web["analyzers"].split())
        self.assertIn("lsp.java@2.0", api["analyzers"].split())
        self.assertEqual(self.gaps("no-analyzer"), [])

    def test_a_server_that_does_not_answer_stores_nothing_of_its_source(self) -> None:
        def of_api() -> list[str]:
            found = self.rows()
            return [json.dumps(r, sort_keys=True) for t in ("node", "edge", "evidence") for r in found.table(t)
                    if "Orders.java" in json.dumps(r) or r.get("source") == "api" or r.get("id") == "idx.api/"]

        self.map()
        commit(self.root / "api", {"src/main/java/Orders.java": API.replace("/orders", "/other")})
        stored = [r for r in of_api() if "gap." not in r]
        self.assertGreater(len(stored), 4)
        for state, said in (("missing", "missing: why"), ("failed", "failed: why"), ("breaks", "failed: no answer")):
            with self.subTest(state):
                self.states["java"] = state
                _, err = self.map(code=1)
                self.assertIn(f"FAIL map api: java language server {said}", err)
                self.assertNotIn("FAIL map web", err)
                self.assertEqual(of_api(), stored)  # not even as a candidate of a waiting call
        self.assertTrue(all(s.closed for s in self.started))

    def test_an_accepted_failure_is_a_gap_until_the_server_is_back(self) -> None:
        self.states.clear()
        self.map()
        first = self.bytes()
        self.states["java"] = "missing"
        self.allow(FALLBACK)
        self.map("--full")
        api = self.index("api")
        self.assertEqual((api["methods"], api["coverage"]), (
            "calls=parse requests=parse routes=parse", "calls=partial requests=partial routes=partial"))
        self.assertNotIn("lsp.", api["analyzers"])
        self.assertEqual([(g["at"], g["raw"]) for g in self.gaps("no-analyzer")], [("api:src/main/java/Orders.java:1", "java missing")])
        self.assertIn("without a language server=1", self.c15())
        self.states.clear()
        self.map()
        self.assertEqual(self.bytes(), first)

    def test_only_the_pinned_version_counts(self) -> None:
        self.allow(FALLBACK)
        self.versions["java"] = "1.9"
        before = self.index("api")
        _, err = self.map(code=1)
        self.assertIn("java language server is 1.9, pinned 2.0; run `anc install java --yes`", err)
        self.assertEqual((before, self.index("api")), ({}, {}))
        self.versions.clear()
        self.map()
        self.assertTrue(self.c15().startswith("WARN"))
        with mock.patch.object(check, "pinned_versions", lambda: {**PINNED, "java": "2.1"}):
            self.assertRegex(self.c15(), r"^FAIL .*api: read by lsp\.java@2\.0, pinned 2\.1")

    def test_the_preview_fails_when_a_server_is_missing(self) -> None:
        source = f"--source=api={self.root / 'api'}"
        code, out, _ = run(map_cli.main, source, "--json")
        self.assertEqual((code, json.loads(out)["coverage"]["servers"][0]["state"]), (0, "used"))
        self.states["java"] = "missing"
        code, out, err = run(map_cli.main, source)
        self.assertEqual(code, 1)
        self.assertIn("api: java missing, why", out)
        self.assertIn("FAIL map api: java language server missing", err)
        self.assertEqual(run(map_cli.main, source, "--servers", "off")[0], 0)

    def test_dry_run_writes_nothing(self) -> None:
        before = self.bytes()
        self.assertIn("dry run, nothing written) calls=4 routes=3", self.map("--dry-run")[0])
        self.assertEqual(self.bytes(), before)

    def test_reads_the_commit_not_the_working_tree(self) -> None:
        (self.root / "web" / "src" / "orders.ts").write_text("fetch('/only/local');\n", encoding="utf-8")
        (self.root / "web" / "src" / "new.ts").write_text("fetch('/new');\n", encoding="utf-8")
        self.map()
        self.assertEqual([g["base"] for g in self.gaps("base-unbound")], ["API_URL"])

    def test_a_file_that_no_longer_parses_keeps_its_rows(self) -> None:
        self.map()
        self.bind()
        self.map()
        links = self.edges("requests")
        self.assertEqual(len(links), 2)
        commit(self.root / "web", {"src/orders.ts": "export function ( {\n", "src/x.ts": "export const x = 1;\n"})
        self.map()
        self.assertEqual(self.edges("requests"), links)
        self.assertEqual([(g["waits"], g["at"], g["closed_by"]) for g in self.gaps("parse-error")], [(1, "web:src/orders.ts:1", "tool")])
        self.assertIn("coverage calls=partial requests=partial", self.map("--status")[0])

    def test_a_named_source_brings_the_servers_it_is_bound_to(self) -> None:
        self.map()
        self.bind()
        commit(self.root / "shop", {"routes/api.php": SHOP + "// later\n"})
        self.map("--source", "web")
        self.assertEqual(len(self.edges("requests")), 2)
        self.assertIn("shop: indexed at", self.map("--status")[0])
        self.assertIn("no registered code source: nobody", self.map("--source", "nobody", code=1)[1])

    def test_check_warns_when_behind_and_fails_at_the_merge_gate(self) -> None:
        self.assertTrue(self.c15().startswith("FAIL"))
        self.map()
        self.assertRegex(self.c15("--gate", "merge"), r"^WARN .*read without a language server=1")
        commit(self.root / "web", {"src/more.ts": "export const x = 1;\n"})
        self.assertRegex(self.c15(), r"^WARN .*web: indexed at .*map\.py")
        self.assertRegex(self.c15("--gate", "merge"), r"^FAIL .*web: indexed at")

    def test_extraction_does_not_hide_an_old_map(self) -> None:
        self.map()
        commit(self.root / "web", {"src/orders.ts": WEB + "// later\n", "tools.py": "def pack():\n    return 1\n"})
        self.extract()
        self.assertRegex(self.c15("--gate", "merge"), r"^FAIL .*web: its files changed after requests, routes were read")
        self.map()
        self.assertTrue(self.c15("--gate", "merge").startswith("WARN C15_sources_indexed 3"))
        before = self.bytes()
        self.extract()
        self.map()
        self.assertEqual(self.bytes(), before)

    def test_hands_fill_a_route_and_a_handler(self) -> None:
        self.map()
        route = {"type": "route", "label": "GET /api/x", "summary": "", "attrs_json": '{"method":"GET","path":"/api/x"}'}
        gap = self.gaps("path-not-literal")[0]["id"]
        code, _, err = self.record("node", {**route, "id": "route.web/GET /api/x"}, gap)
        self.assertEqual(code, 1)
        self.assertIn("must have the id 'route.shop/GET /api/x'", err)
        self.assertEqual(self.record("node", {**route, "id": "route.shop/GET /api/x"}, gap)[0], 0)

        handler = self.gaps("handler-unresolved")[0]
        self.assertEqual((handler["from"], handler["raw"]), ("route.shop/GET /api/carts", "CartController.show"))
        target = next(n["id"] for n in self.rows().table("node") if n["type"] == "function")
        edge = {"src": handler["from"], "rel": "routes", "dst": target}
        self.assertEqual(self.record("edge", edge, handler["id"])[0], 0)
        self.map()
        self.assertEqual(self.gaps("handler-unresolved") + self.gaps("path-not-literal"), [])
        self.assertIn((handler["from"], target), self.edges("routes"))

    def test_a_filled_gap_never_moves_to_its_neighbour(self) -> None:
        def two(first: str) -> dict[str, str]:
            return {"src/two.ts": f"export function f(o) {{\n{first}  fetch('/b', o);\n}}\n"}

        commit(self.root / "web", two("  fetch('/a', o);\n"))
        self.map()
        mine = sorted((g for g in self.gaps("url-dynamic") if "two.ts" in g["id"]), key=lambda g: g["at"])
        self.assertEqual([g["at"] for g in mine], ["web:src/two.ts:2", "web:src/two.ts:3"])
        edge = {"src": mine[0]["from"], "rel": "requests", "dst": LIST}
        self.assertEqual(self.record("edge", edge, mine[0]["id"])[0], 0)
        commit(self.root / "web", two(""))
        self.map()
        self.assertEqual([g["at"] for g in self.gaps("url-dynamic") if "two.ts" in g["id"]], ["web:src/two.ts:2"])

    def test_bad_arguments(self) -> None:
        for args in (
            ["--source", "web=x"], ["--config", "x.toml"], ["--status", "--gaps"], ["--reason", "no-route"], ["--json"],
            ["--gaps", "--reason", "maybe"],
        ):
            with self.subTest(args):
                self.map(*args, code=2)
        self.assertEqual(run(map_cli.main)[0], 2)
        self.assertEqual(run(map_cli.main, "--status")[0], 2)

    def test_commit_tree_leaves_out_links_and_sensitive_names(self) -> None:
        web, sensitive = self.root / "web", "src/client-" + "sec" + "ret.ts"
        commit(web, {sensitive: "fetch('/s');\n", "src/plain.ts": "x", "node_modules/a.ts": "x"})
        # Written into git directly: making a link on disk needs special rights on Windows.
        blob = git(web, "rev-parse", "HEAD:src/plain.ts")
        git(web, "update-index", "--add", "--cacheinfo", f"120000,{blob},src/link.ts")
        git(web, "commit", "-m", "link")
        head = git(web, "rev-parse", "HEAD")
        tree = CommitSourceTree(make_vcs_by_kind()["code"], {"web": (Source("web", "code", str(web), "main"), head)})
        loaded = tree.load("web", "", (TsCallReader(),))
        self.assertEqual(set(loaded.files), {"src/orders.ts", "src/plain.ts"})
        self.assertEqual(
            {(u.file, u.reason) for u in loaded.unread},
            {
                ("src/link.ts", "symlink"), (sensitive, "sensitive_name"), ("node_modules/a.ts", "excluded_directory"),
            },
        )
        self.assertEqual(build_route_map([("web", "")], tree, (TsCallReader(),), MapConfig()).calls, {"web": 4})


class TestTranslate(unittest.TestCase):
    """Pure translation; no parser needed."""

    CALL = Call("web", "a.ts", 2, "GET", ("orders",), "API", "list", "", 3, (1, 4))
    ROUTE = Route("api", "O.java", 5, "GET", ("orders",), "O.list", lines=(4, 5), handler_file="O.java", handler_lines=(4, 7))

    def plan(self) -> MapPlan:
        sources = {n: (Source(n, "code", n), "c" * 40) for n in ("web", "api")}
        config = MapConfig(sources={"web": SourceConfig({"API": Binding("api")})})
        return MapPlan(sources, config, frozenset(), {})

    def translate(self, **parts: object):
        found = RouteMap(
            links=[Link(self.CALL, self.ROUTE)], routes=[self.ROUTE], calls={"web": 1},
            read_by={"web": {"ts-calls": 1}, "api": {"spring-routes": 1}},
        )
        return translate(replace(found, **parts), self.plan(), map_cli.make_readers(), {"web": "test", "api": "test"})

    def test_a_link_and_its_index(self) -> None:
        done = self.translate()
        link = done.map.links[0]
        self.assertEqual((link.caller.qualname, link.caller.line, link.caller.line_end, link.line, link.line_end), ("list", 1, 4, 2, 3))
        self.assertEqual([(i.source, dict(i.coverage)) for i in done.map.indexes], [
            ("web", {"requests": "full", "routes": "none"}), ("api", {"requests": "none", "routes": "full"}),
        ])
        self.assertTrue(done.balanced)

    def test_a_failed_server_leaves_its_callers_waiting_for_a_tool(self) -> None:
        done = self.translate(health=[Health("api", "route", 9, 0)])
        self.assertIn("api", done.failed)
        self.assertEqual((done.map.links, done.map.routes), ((), ()))
        self.assertEqual([(g.reason, g.raw) for g in done.map.gaps], [("target-not-indexed", "api")])
        self.assertEqual([i.source for i in done.map.indexes], ["web"])
        self.assertTrue(done.balanced)

    def test_no_route_is_a_finding_only_when_every_route_was_read(self) -> None:
        missing = Gap("call", "no_route", "web", "a.ts", 2, "GET", "/x", "api", "API", function="list", function_lines=(1, 4))
        done = self.translate(links=[], gaps=[missing])
        self.assertEqual([g.reason for g in done.map.gaps], ["no-route"])
        done = self.translate(links=[], gaps=[missing], unread=[Unread("api", "P.java", "parse_error: syntax error")])
        self.assertEqual(sorted(g.reason for g in done.map.gaps), ["parse-error", "parse-error", "target-not-indexed"])

    def test_a_route_declared_twice_is_a_gap(self) -> None:
        done = self.translate(links=[], calls={}, routes=[self.ROUTE, replace(self.ROUTE, line=9, lines=(9, 9))])
        self.assertEqual(done.map.routes, ())
        self.assertEqual([(g.reason, g.candidates) for g in done.map.gaps], [("route-ambiguous", ("api:O.java:5", "api:O.java:9"))])

    def test_a_lost_call_is_noticed(self) -> None:
        self.assertFalse(self.translate(calls={"web": 2}).balanced)


class TestDatabaseTypes(KbCase):
    def test_pack_takes_the_structure_and_refuses_hands(self) -> None:
        def node(node_id: str, kind: str, attrs: dict) -> dict:
            return {
                "id": node_id, "type": kind, "label": node_id, "summary": "", "attrs_json": json.dumps(attrs),
                "origin": "extract", "confidence": "heuristic",
            }

        rows = self.rows()
        orders, users = "column.main/shop/orders::user_id", "column.main/shop/users::id"
        table = node("table.main/shop/orders", "table", {"database": "main", "schema": "shop", "engine": "InnoDB", "incomplete": False})
        nodes = [
            node("database.main/", "database", {}), node("schema.main/shop", "schema", {"database": "main"}), table,
            node(orders, "column", {"type": "BIGINT", "nullable": False, "has_default": True, "comment": "who"}),
            node(users, "column", {"type": "BIGINT", "key": "primary", "environment": "dev"}),
        ]
        edges = [
            ("database.main/", "has", "schema.main/shop"), ("schema.main/shop", "has", table["id"]),
            (table["id"], "has", orders), (orders, "references", users),
        ]
        for row in nodes:
            rows.upsert("node", row)
        for src, rel, dst in edges:
            rows.upsert("edge", {"src": src, "rel": rel, "dst": dst, "origin": "extract", "confidence": "heuristic"})
        self.assertEqual(validate_rows(rows, PACK), [])
        rows.upsert("edge", {"src": orders, "rel": "has", "dst": users, "origin": "extract", "confidence": "heuristic"})
        self.assertNotEqual(validate_rows(rows, PACK), [])
        code, _, err = self.record("node", {**table, "origin": "agent"})
        self.assertEqual(code, 1)
        self.assertIn("'table' is drawn by tools", err)


if __name__ == "__main__":
    unittest.main()

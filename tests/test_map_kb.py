"""`map.py --kb` on small invented repositories: what is stored, refused, kept and reported."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from time import sleep
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from tests.built_once import copy_of  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.call_graph import reader  # noqa: E402
from tests.living_codec import WikiCodec, read_rows, write_rows  # noqa: E402
from gungye_wiki.adapters.route_map.commit_tree import CommitSourceTree  # noqa: E402
from gungye_wiki.adapters.route_map.copied_values import ValueFiles  # noqa: E402
from gungye_wiki.adapters.route_map.python_clients import PythonClientReader  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import command_scope  # noqa: E402
from gungye_wiki.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from gungye_wiki.adapters.route_map.source_tree import LocalSourceTree  # noqa: E402
from gungye_wiki.application.map_kb_uc import MapPlan, draw_map, translate  # noqa: E402
from gungye_wiki.application.map_write_uc import CODE_GONE, READ_ANEW  # noqa: E402
from gungye_wiki.application.map_uc import Health, RouteMap, build_route_map  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict, promote_row  # noqa: E402
from gungye_wiki.domain.model import Source  # noqa: E402
from gungye_wiki.domain.node_id import evidence_by_key  # noqa: E402
from gungye_wiki.domain.pack_schema import RelSpec  # noqa: E402
from gungye_wiki.domain.refuted import refuted_rows  # noqa: E402
from gungye_wiki.domain.row_hash import row_key_for_row  # noqa: E402
from gungye_wiki.domain.route_map import Binding, Call, Gap, Link, MapConfig, Route, SourceConfig, Unread  # noqa: E402
from gungye_wiki.domain.writer_rules import gap_of_call, unpaired_hand_rows  # noqa: E402
from gungye_wiki.ports.lsp import Place, ServerFailed, ServerUse  # noqa: E402
from scripts import add_source, answer, check, extract, fetch, init, promote, query, record, review  # noqa: E402
from scripts import map as map_cli  # noqa: E402
from scripts._wiring import make_evidence_adapters, make_vcs_by_kind  # noqa: E402
from scripts._wiring import load_kb_context, open_packs  # noqa: E402
from tests import sourced  # noqa: E402
from tests.test_map_write import CLOCK, PACK, commit, git  # noqa: E402
from tests.test_id_migration import _KB, commit as commit_source  # noqa: E402
from tests.test_code_jobs_topics import with_track_jobs  # noqa: E402
from tests.test_route_map import NEEDS_PARSERS  # noqa: E402
from tests.hashes import read_of, sha_of  # noqa: E402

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
SUFFIXES = {"typescript": (".ts", ".js", ".vue"), "java": (".java",), "php": (".php",), "python": (".py",), "luau": (".lua", ".luau")}
PINNED = {"typescript": "1.0", "java": "2.0", "spring": "3.0", "php": "4.0", "python": "5.0", "luau": "6.0"}


class StandIn:
    """Language servers that start and answer "I do not know", or fail the way `states` says."""

    templates = False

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

    def symbols(self, file: str) -> tuple:
        return ()

    def declaration(self, file: str, row: int, column: int) -> str:
        return ""

    def tell(self, what: str) -> None: ...

    def framework_routes(self) -> None:
        return None

    def done(self, server: object) -> None: ...

    def left_out(self, source: str) -> dict[str, str]:
        return {}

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


def _programs_and_kb(template: Path) -> None:
    """The repositories of three programs and a KB that names them."""
    settings = {"api": {"map": {"prefix": "/v1"}}, "shop": {"map": {"file_prefixes": {"routes/api.php": "/api"}}}}
    kb = str(template / "kb")
    assert run(init.main, "--kb", kb, "--pack", str(ROOT / "packs" / "code-repo"))[0] == 0
    for name, files in (
        ("web", {"src/orders.ts": WEB}), ("api", {"src/main/java/Orders.java": API}), ("shop", {"routes/api.php": SHOP})
    ):
        (template / name).mkdir()
        git(template / name, "init", "-b", "main")
        commit(template / name, files)
        done = run(
            add_source.main, name, f"../{name}", "--kb", kb, "--kind", "code", "--branch", "main",
            "--settings", json.dumps(settings.get(name, {})),
        )
        assert done[0] == 0, done


class KbCase(unittest.TestCase):
    template: Path
    @classmethod
    def setUpClass(cls) -> None:
        cls.template = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        copy_of(_programs_and_kb, cls.template)

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(self.template, self.root, dirs_exist_ok=True)
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(self.root / "cache")))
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

    def stand_in(self, **_: object) -> StandIn:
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
        return WikiCodec().read(self.dumps)

    def bytes(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in Path(self.dumps).iterdir()}

    def edges(self, rel: str) -> dict[tuple[str, str], str]:
        return {(e["src"], e["dst"]): e["confidence"] for e in self.rows().table("edge") if e["rel"] == rel}

    def gaps(self, reason: str) -> list[dict]:
        return json.loads(self.map("--gaps", "--reason", reason, "--json")[0])

    def record(self, table: str, row: dict, gap: str = "", *more: str) -> tuple[int, str, str]:
        row = {"origin": "agent", "confidence": "heuristic", **row}
        named = ["--gap", gap] if gap else []
        return run(record.main, table, "--kb", str(self.kb), "--json", json.dumps(row), *named, *more)

    def bind(self, prefix: str = "/v1", server: str = "api", cited: bool = False, at: str = "src/main/java/Orders.java:1") -> str:
        """`cited`: with the line that uses the address, as a model's review needs one; else with the place `at` in the server."""
        attrs = {"client": "web", "base": "API_URL", "server": server, "prefix": prefix}
        row = {"id": BIND, "type": "binding", "label": "API_URL", "summary": "", "attrs_json": json.dumps(attrs)}
        line = "web:src/orders.ts:2" if cited else f"api:{at}"  # no row without a source
        done = self.record("node", row, self.gaps("base-unbound")[0]["id"], "--evidence", line)
        self.assertEqual(done[0], 0, done)
        return done[1]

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
        f"fn.api/src/Store.java::{n}" for n in ("Service.run()", "Store.save(int)", "SqlStore.save(int)", "SqlStore.check()", "Service.done()"))

    def setUp(self) -> None:
        super().setUp()
        commit(self.root / "api", {"src/Store.java": STORE})

    def stand_in(self, **_: object) -> StandIn:
        self.started.append(Knowing(self.states, self.versions))
        return self.started[-1]

    def opened(self) -> set[tuple[str, str]]:
        return {(u.source, u.language) for s in self.started for u in s.account}

    def test_a_miscount_is_named_and_does_not_lose_the_map(self) -> None:
        def c16() -> str:
            return next(x for x in run(check.main, "--kb", str(self.kb))[1].splitlines() if "C16" in x)

        real = reader._resolve
        with mock.patch.object(reader, "_resolve", lambda *a: None if a[2].name == "save" else real(*a)):
            err = self.map()[1]
        said = r"src/Store\.java: \d+ calls read but not accounted for"
        self.assertRegex(err, rf"WARN map api: {said}")
        self.assertIn((self.RUN, self.DONE), self.edges("calls"))
        self.assertRegex(c16(), rf"FAIL C16_hand_relations api: {said}")
        self.assertEqual(self.map()[1].count("not accounted for"), 0)  # read again although nothing changed
        self.assertIn("ok C16", c16())
        self.assertNotIn("unaccounted", self.index("api"))

    def test_certain_calls_and_implementations_are_stored(self) -> None:
        out, _ = self.map()
        sure = "tool-checked"
        self.assertEqual(self.edges("calls"), {(self.RUN, self.SAVE): sure, (self.RUN, self.DONE): sure, (self.SQL, self.CHECK): sure})
        self.assertEqual(self.edges("overrides"), {(self.SQL, self.SAVE): sure})
        self.assertIn("calls inside api: 4 certain, 1 uncertain (1 with candidates),", out)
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

    def preview(self, code: int = 0) -> dict:
        before = self.bytes()
        told = json.loads(self.map("--dry-run", "--json", code=code)[0])
        self.assertEqual(self.bytes(), before)
        return told

    def test_a_dry_run_says_what_would_vanish_and_why(self) -> None:
        self.map()
        self.assertEqual(self.preview(), {"vanishing": [], "not_read": []})
        lines = STORE.splitlines(keepends=True)
        commit(self.root / "api", {"src/Store.java": "".join(x for x in lines if "void done" not in x and "void check" not in x)})
        out, _ = self.map("--dry-run")
        for name in ("Service.done()", "SqlStore.check()"):
            self.assertRegex(out, rf"  function \S*{re.escape(name)} \(src/Store.java\): its code was deleted or changed")
        found = {v["row_key"]: v for v in self.preview()["vanishing"]}
        call = found[f"edge:{self.RUN}|calls|{self.DONE}"]
        self.assertIn(f"node:{call['goes_with']}", found)
        self.map()
        self.assertEqual({k for k in found if self.rows().get("node", (k[5:],))}, set())

    def test_a_dry_run_tells_another_way_of_reading_from_other_code(self) -> None:
        self.map()
        self.versions["java"] = "other"
        with mock.patch.object(map_cli, "pinned_versions", lambda: {**PINNED, "java": "other"}), \
                mock.patch.object(Knowing, "implementations", lambda *_: []):
            found = {v["row_key"]: v["reason"] for v in self.preview()["vanishing"]}
        self.assertEqual(found[f"edge:{self.SQL}|overrides|{self.SAVE}"], READ_ANEW)
        self.versions.clear()
        commit(self.root / "api", {"src/Store.java": STORE.replace("this.done(); ", "").replace("{ done(); }", "{ }")})
        self.assertEqual({v["reason"] for v in self.preview()["vanishing"] if v["row_key"] == f"node:{self.DONE}"}, {CODE_GONE})

    def test_a_dry_run_names_files_it_could_not_read(self) -> None:
        self.map()
        commit(self.root / "api", {"src/Store.java": STORE + "class {{{\n"})
        told = self.preview()
        self.assertEqual([u["file"] for u in told["not_read"]], ["src/Store.java"])
        self.assertEqual([v for v in told["vanishing"] if v["file"] == "src/Store.java"], [])
        self.assertIn("could not be read, their items stay: 1\n  api:src/Store.java: parse_error", self.map("--dry-run")[0])

    def test_a_dry_run_puts_reviewed_items_first(self) -> None:
        self.map()
        key = f"node:{self.DONE}"
        done = run(review.main, "add", "--kb", str(self.kb), "--row-key", key, *read_of(self.kb, key), "--verdict", "pass", "--reason", "read it")
        self.assertEqual(done[0], 0, done)
        lines = STORE.splitlines(keepends=True)
        commit(self.root / "api", {"src/Store.java": "".join(x for x in lines if "void done" not in x and "void check" not in x)})
        first = self.preview()["vanishing"][0]
        self.assertEqual((first["row_key"], first["reviewed"], first["stays"]), (key, True, True))
        self.assertRegex(self.map("--dry-run")[0], r"would vanish: \d+\n  reviewed, would stay as heuristic: function \S*done\(\) ")

    def test_a_dry_run_shows_twenty_and_counts_the_rest(self) -> None:
        names = [f"part{n}" for n in range(21)]
        many = "package p;\nclass Many {\n  void all() { " + " ".join(f"this.{n}();" for n in names) + " }\n"
        commit(self.root / "api", {"src/Many.java": many + "".join(f"  void {n}() {{}}\n" for n in names) + "}\n"})
        self.map()
        commit(self.root / "api", {"src/Many.java": "package p;\nclass Many {\n  void all() { this.kept(); }\n  void kept() {}\n}\n"})
        out, _ = self.map("--dry-run")
        self.assertEqual(out.count("  function "), 20, out)
        self.assertIn("would vanish: 21\n", out)
        self.assertIn("  and 1 more (--json lists all)\n  relations that go with them: 21\n", out)
        self.assertEqual({v["name"].rsplit(".", 1)[-1] for v in self.preview()["vanishing"] if v["kind"] == "function"}, {f"{n}()" for n in names})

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
        self.assertEqual(sorted((g["rel"], g["at"]) for g in self.gaps("parse-error")), [("calls", "web:bad.py:1"), ("requests", "web:bad.py:1")])
        self.extract()
        self.assertEqual({k: v for k, v in self.edges("calls").items() if "tools.py" in k[0]}, call)
        self.map("--full")
        before = self.bytes()
        self.extract()
        self.map("--full")
        self.assertEqual(self.bytes(), before)

    def test_a_file_that_several_readers_want_is_told_once_beside_its_calls(self) -> None:
        commit(self.root / "web", {"main.py": "import httpx\nfrom fastapi import FastAPI\napp = FastAPI()\n\n\n"
                                              '@app.get("/x")\ndef x():\n    return httpx.get("http://one.example/y")\n', "bad.py": "def (\n"})
        self.map()
        read = build_route_map([("web", str(self.root / "web"))], LocalSourceTree(), map_cli.make_readers(), MapConfig())
        self.assertEqual([u.file for u in read.unread if u.file.endswith(".py")], ["bad.py"])
        self.assertEqual(sorted((g["rel"], g["at"], g["waits"]) for g in self.gaps("parse-error")), [("calls", "web:bad.py:1", 1), ("requests", "web:bad.py:1", 1)])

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


GAPS = """package p;
class Mail { void send() {} void stop() {} }
class Post { void send() {} }
class Job<T extends Mail> { T mail;
  void run() { mail.send(); }
  void more() { next(mail.stop());
    mail.stop(); }
  void next(int x) {}
  void two() { a.send(); b.send(); }
  void take(Runnable send) { send(); lib.close(); }
}
"""


class Unsure(StandIn):
    """Knows `next`; says `a parameter` of send() in take(); is told by `sure` what mail.send() is."""

    sure = ""

    def definition(self, file: str, row: int, column: int) -> list[Place]:
        rows = GAPS.splitlines()
        line = (rows + [""] * 9)[row] if file == "src/Jobs.java" else ""
        rest = line[column:]
        if rest.startswith("next(mail"):
            return [Place(file, 7, 7, 11)]
        if rest.startswith("send(); lib"):
            return [Place(file, row, line.index("send)"), line.index("send)") + 4)]
        if rest.startswith("send(); }") and row == 4 and self.sure:
            row = 1 if self.sure == "Mail" else 2
            return [Place(file, row, rows[row].index("send"), rows[row].index("send") + 4)]
        return []

    def implementations(self, file: str, row: int, column: int) -> list[Place]:
        return []


@NEEDS_PARSERS
class TestFillingUncertainCalls(KbCase):
    RUN, MORE, MAIL, POST, STOP = (f"fn.api/src/Jobs.java::{n}" for n in ("Job.run()", "Job.more()", "Mail.send()", "Post.send()", "Mail.stop()"))

    def setUp(self) -> None:
        super().setUp()
        self.sure = ""
        self.states.clear()
        commit(self.root / "api", {"src/Jobs.java": GAPS})
        self.map()

    def stand_in(self, **_: object) -> StandIn:
        server = Unsure(self.states, self.versions)
        server.sure = self.sure
        self.started.append(server)
        return server

    def fillable(self, *args: str) -> dict:
        return json.loads(self.map("--gaps", "--fillable", *args)[0])

    def calls(self) -> list[dict]:
        return self.fillable("--reason", "call-ambiguous", "--limit", "99")["gaps"]

    def send_gap(self) -> dict:
        return next(g for g in self.calls() if g["raw"] == "send")

    def cite(self, line: int, last: int = 0) -> list[dict]:
        where = {"path": "src/Jobs.java", "line": line, "line_end": last or line}
        text = "\n".join((self.root / "api/src/Jobs.java").read_text(encoding="utf-8").splitlines()[line - 1:last or line])
        anchor = {"commit": git(self.root / "api", "rev-parse", "HEAD"), "sha256": hashlib.sha256(text.encode()).hexdigest()}
        return [{"kind": "code", "source": "api", "locator_json": json.dumps(where), "anchor_json": json.dumps(anchor)}]

    def fill(self, gap: dict, dst: str, *more: str, cited: int = 4) -> tuple[int, str, str]:
        row = {**gap["fill"]["row"], "dst": dst}
        if cited:
            more = (*more, "--evidence", json.dumps(self.cite(cited)))
        return run(record.main, gap["fill"]["table"], "--kb", str(self.kb), "--gap", gap["id"], "--json", json.dumps(row), *more)

    def review(self, verdict: str) -> None:
        code, out, err = run(review.main, "next", "--filled", "--kb", str(self.kb))
        item = json.loads(out)
        done = run(review.main, "add", "--kb", str(self.kb), "--row-key", item["row_key"], "--verdict", verdict,
                   "--reason", "read it", "--sha256", item["row_sha256"])
        self.assertEqual(done[0], 0, done)

    def stored_gap(self, gap_id: str) -> dict | None:
        row = self.rows().get("node", (gap_id,))
        return json.loads(row["attrs_json"]) if row else None

    def require_gap(self, gap_id: str) -> dict:
        found = self.stored_gap(gap_id)
        assert found is not None, gap_id
        return found

    def full(self) -> str:
        return self.map("--full")[0]

    def test_each_uncertain_call_is_offered_without_being_stored(self) -> None:
        found = self.calls()
        self.assertEqual(
            sorted((g["raw"], g["from"], [c["id"] for c in g["candidates"]]) for g in found),
            [("send", self.RUN, [self.MAIL, self.POST]), ("stop", self.MORE, [self.STOP]), ("stop", self.MORE, [self.STOP])],
        )  # not: two sends in one line, a parameter, a name of a library
        self.assertEqual(len({g["id"] for g in found}), 3)
        for gap in found:
            self.assertRegex(gap["id"], r"^gap\.api/src/Jobs\.java::Job\.(run|more)\(\)#call:[0-9a-f]{8}$")
            self.assertIsNone(self.stored_gap(gap["id"]))
        self.assertEqual([(g["waits"]) for g in self.gaps("call-unresolved")], [6])

    def test_the_list_comes_in_batches_and_only_for_a_model(self) -> None:
        first = self.fillable("--limit", "2")
        rest = self.fillable("--limit", "99", "--after", first["next"])
        ids = [g["id"] for g in first["gaps"] + rest["gaps"]]
        self.assertEqual((len(first["gaps"]), len(ids), ids), (2, first["open"], sorted(set(ids))))
        self.assertIsNone(rest["next"])
        self.assertEqual({PACK.gap_reasons[g["reason"]] for g in first["gaps"] + rest["gaps"]}, {"model"})
        self.assertEqual(self.fillable("--source", "web", "--reason", "call-ambiguous")["gaps"], [])
        for wrong in (("--gaps", "--limit", "3"), ("--fillable",), ("--gaps", "--fillable", "--limit", "0"),
                      ("--gaps", "--fillable", "--source", "nowhere")):
            self.map(*wrong, code=2)

    def test_a_base_address_comes_with_the_row_to_complete(self) -> None:
        gap = self.fillable("--reason", "base-unbound")["gaps"][0]
        row = gap["fill"]["row"]
        attrs = {**json.loads(row["attrs_json"]), "server": "api", "prefix": "/v1"}
        self.assertEqual(self.record("node", {**row, "attrs_json": json.dumps(attrs)}, gap["id"], *sourced.of_gap(self.kb, gap["id"]))[0], 0)
        self.assertEqual(self.fillable("--reason", "base-unbound")["gaps"], [])

    def judge(self, key: str, verdict: str) -> None:
        kb = ("--kb", str(self.kb))
        item = json.loads(run(review.main, "next", "--row-key", key, *kb)[1])
        done = run(review.main, "add", *kb, "--row-key", key, "--verdict", verdict, "--reason", "read it", "--sha256", item["row_sha256"])
        self.assertEqual(done[0], 0, done)

    def c16(self) -> str:
        return next(x for x in run(check.main, "--kb", str(self.kb))[1].splitlines() if "C16" in x)

    def test_a_row_with_a_masked_value_is_not_shown_to_be_given_back(self) -> None:
        value, word = "abc" + "123" * 4, "pass" + "word"
        rows = self.rows()
        for name, fields, said in (
            ("one", {"summary": f"{word} = {value}"}, "summary"),
            ("two", {"attrs_json": json.dumps({"path": "a.go", word: value})}, f"attrs_json.{word}"),
        ):
            rows.upsert("node", {"id": name, "type": "module", "label": name, "summary": "", "attrs_json": "{}",
                                 "origin": "agent", "confidence": "heuristic", **fields})
            with mock.patch("gungye_wiki.adapters.codec.sqldump.refuse_rows", lambda given, *_: (given, ())):
                WikiCodec().write(self.dumps, rows)  # as an older program or a hand edit left it
            with self.subTest(name):
                code, out, err = run(record.main, "show", "--row", f"node:{name}", "--kb", str(self.kb))
                self.assertEqual((code, out), (1, ""))
                self.assertIn(f": {said} ", err)
                self.assertNotIn(value, err)

    def test_a_call_from_before_gaps_is_refuted_or_kept_with_its_line(self) -> None:
        old = {"src": self.RUN, "rel": "calls", "dst": self.MAIL, "origin": "agent", "confidence": "heuristic"}
        key = f"edge:{self.RUN}|calls|{self.MAIL}"
        self.assertIn("name the open gap", self.record("edge", old)[2])  # nobody writes a new one like that
        rows = self.rows()
        for one in (self.RUN, self.MAIL):
            rows.upsert("node", {"id": one, "type": "function", "label": one, "summary": "", "attrs_json": json.dumps({"path": "src/Jobs.java", "symbol": one.split("::")[-1]}),
                                 "origin": "extract", "confidence": "tool-checked"})
        rows.upsert("evidence", {"row_key": f"node:{self.MAIL}", "seq": 1, **self.cite(2)[0]})
        rows.upsert("edge", old)
        WikiCodec().write(self.dumps, rows)
        before = self.bytes()
        self.assertIn(f"FAIL C16_hand_relations {key}: no gap was filled by it", self.c16())
        self.assertIn("review.py add --verdict refuted", self.c16())
        self.assertIn("record.py show --row", self.c16())
        for shown in (old, {**old, "confidence": "confirmed"}):  # what it prints can be given back
            rows.upsert("edge", shown)
            WikiCodec().write(self.dumps, rows)
            done = run(record.main, "show", "--row", key, "--kb", str(self.kb))
            self.assertEqual((done[0], json.loads(done[1])), (0, old), done)
        self.assertEqual(run(record.main, "show", "--row", f"{key}x", "--kb", str(self.kb))[0], 1)
        self.assertEqual(run(record.main, "show", "--row", "nonsense", "--kb", str(self.kb))[0], 1)
        rows.upsert("edge", old)
        WikiCodec().write(self.dumps, rows)
        self.assertIn("(origin owner) cite the document", self.c16())  # its line alone is refused below
        self.assertIn("from a registered document", self.record(
            "edge", {**old, "origin": "owner"}, "", "--evidence", json.dumps(self.cite(5)))[2])

        self.judge(key, "refuted")
        self.assertIn("ok C16", self.c16())
        for name, data in before.items():
            (Path(self.dumps) / name).write_bytes(data)
        for name in set(self.bytes()) - set(before):
            (Path(self.dumps) / name).unlink()

        passed = run(review.main, "add", "--kb", str(self.kb), "--row-key", key, *read_of(self.kb, key), "--verdict", "pass", "--reason", "x")
        self.assertEqual((passed[0], "has no evidence" in passed[2]), (1, True), passed)  # without its line no review is enough
        self.assertIn("FAIL C16", self.c16())
        self.assertIn("cite the line of the call", self.record("edge", old)[2])
        for wrong in (2, 6):  # the definition; another call
            self.assertIn("calls 'send'", self.record("edge", old, "", "--evidence", json.dumps(self.cite(wrong)))[2])
        self.assertEqual(self.record("edge", old, "", "--evidence", json.dumps(self.cite(5)))[0], 0)
        self.assertIn("FAIL C16", self.c16())  # the line is new to the reviewer
        self.judge(key, "pass")
        done = run(promote.main, key, "--kb", str(self.kb))
        self.assertEqual(done[0], 0, done)
        self.assertIn("ok C16", self.c16())

    def old_call(self, src: str, dst: str, evidence: list[dict], confidence: str = "heuristic") -> dict:
        row = {"src": src, "rel": "calls", "dst": dst, "origin": "agent", "confidence": confidence}
        rows = self.rows()
        rows.upsert("edge", row)
        for n, item in enumerate(evidence, 1):
            rows.upsert("evidence", {"row_key": f"edge:{src}|calls|{dst}", "seq": n, **item})
        WikiCodec().write(self.dumps, rows)
        return {**row, "confidence": "heuristic"}

    def test_which_line_keeps_a_call_from_before_gaps(self) -> None:
        text = """package p;
import q.Fax as Wire;
class Mail { Mail() {}
  void send() {} }
class Fax { void send() {} }
class Job {
  static Job make() { return new Job(); }
  int fact(int n) {
    return fact(n - 1); }
  void run() {
    new Mail();
    x.send(); Wire(); }
}
"""
        commit(self.root / "api", {"src/Jobs.java": text})
        rows = self.rows()
        base = "function.api/src/Jobs.java::"
        spans = {"Mail": (3, 4), "Mail.constructor": (3, 3), "Mail.send": (4, 4), "Fax": (5, 5), "Job": (6, 13), "Job.make": (7, 7),
                 "Job.run": (10, 12)}
        for name, (first, last) in spans.items():
            rows.upsert("node", {"id": base + name, "type": "function", "label": name, "summary": "", "attrs_json": json.dumps({"path": "src/Jobs.java", "symbol": name}),
                                 "origin": "extract", "confidence": "tool-checked"})
            rows.upsert("evidence", {"row_key": f"node:{base}{name}", "seq": 1, **self.cite(first, last)[0]})
        WikiCodec().write(self.dumps, rows)
        for src, dst, places, right in (
            ("Job.run", "Mail.send", ["12"], True), ("Job.run", "Mail.send", ["./12"], True),
            ("Job.run", "Mail.send", ["5"], False), ("Job.run", "Mail.send", ["4"], False), ("Job.run", "Mail.send", ["1-13"], False),
            ("Job.run", "Mail.send", ["11"], False), ("Job.make", "Job", ["7"], True),
            ("Job.run", "Mail.constructor", ["11"], True), ("Job.run", "Fax", ["12"], False), ("Job.run", "Fax", ["12", "2"], True),
        ):
            with self.subTest(src=src, dst=dst, places=places):
                row = self.old_call(base + src, base + dst, [])
                cite = [x for p in places for x in ("--evidence", f"api:{'./' * p.startswith('./')}src/Jobs.java:{p.removeprefix('./')}")]
                code, _, err = run(record.main, "edge", "--kb", str(self.kb), "--json", json.dumps(row), *cite)
                self.assertEqual((code == 0, "cite the line of the call" in err), (right, not right), err)
                left = self.rows()
                key = f"edge:{base}{src}|calls|{base}{dst}"
                self.assertNotIn("./", "".join(e["locator_json"] for e in left.table("evidence")))
                for item in [e for e in left.table("evidence") if e["row_key"] == key]:
                    left.delete("evidence", (key, item["seq"]))
                left.delete("edge", (base + src, "calls", base + dst))
                WikiCodec().write(self.dumps, left)

    def test_a_kept_call_leaves_its_stale_lines_behind(self) -> None:
        rows = self.rows()
        for one in (self.RUN, self.MAIL):
            rows.upsert("node", {"id": one, "type": "function", "label": one, "summary": "", "attrs_json": json.dumps({"path": "src/Jobs.java", "symbol": one.split("::")[-1]}),
                                 "origin": "extract", "confidence": "tool-checked"})
        WikiCodec().write(self.dumps, rows)
        row = self.old_call(self.RUN, self.MAIL, self.cite(6))
        commit(self.root / "api", {"src/Jobs.java": GAPS.replace("next(mail.stop());", "next(0);")})
        key = f"edge:{self.RUN}|calls|{self.MAIL}"
        self.assertEqual(self.record("edge", row, "", "--evidence", "api:src/Jobs.java:5")[0], 0)
        left = [json.loads(e["locator_json"])["line"] for e in self.rows().table("evidence") if e["row_key"] == key]
        self.assertEqual(left, [5])
        self.judge(key, "pass")
        done = run(promote.main, key, "--kb", str(self.kb))
        self.assertEqual(done[0], 0, done)

    def test_the_other_call_of_a_wide_old_row_can_be_kept(self) -> None:
        gap = self.send_gap()
        self.assertEqual(self.fill(gap, self.MAIL)[0], 0)
        rows = self.rows()
        row = {**gap["fill"]["row"], "dst": self.POST, "origin": "agent", "confidence": "confirmed"}
        self.assertEqual(gap_of_call(rows, row, self.cite(5)), gap["id"])
        self.assertEqual(gap_of_call(rows, row, self.cite(9)), "")
        self.assertEqual(gap_of_call(rows, {**row, "dst": "function.api/src/send/x.java::go"}, self.cite(5)), "")

    def test_a_review_alone_does_not_keep_a_call_that_no_line_shows(self) -> None:
        rows = self.rows()
        for one in (self.RUN, self.MAIL):
            rows.upsert("node", {"id": one, "type": "function", "label": one, "summary": "", "attrs_json": json.dumps({"path": "src/Jobs.java", "symbol": one.split("::")[-1]}),
                                 "origin": "extract", "confidence": "tool-checked"})
        WikiCodec().write(self.dumps, rows)
        key = f"edge:{self.RUN}|calls|{self.MAIL}"
        self.old_call(self.RUN, self.MAIL, self.cite(1))
        self.judge(key, "pass")
        done = run(promote.main, key, "--kb", str(self.kb))
        self.assertEqual((done[0], "cite the line of the call" in done[2]), (1, True), done)
        self.old_call(self.RUN, self.MAIL, [], "confirmed")  # promoted by an earlier version
        self.assertRegex(self.c16(), "FAIL C16.*cite the line of the call")

    def test_the_call_of_a_gap_has_no_second_answer(self) -> None:
        gap = self.send_gap()
        self.fill(gap, self.POST)
        self.review("refuted")
        self.assertEqual(self.fill(self.send_gap(), self.MAIL)[0], 0)
        row = {**gap["fill"]["row"], "dst": self.POST}
        before = self.bytes()
        self.assertIn(f"this call is the gap '{gap['id']}'", self.record("edge", row, "", "--evidence", "api:src/Jobs.java:5")[2])
        self.assertEqual(self.bytes(), before)
        rows = self.rows()  # as if an earlier version had let it in
        rows.upsert("edge", {**row, "confidence": "confirmed"})
        for review_row in [r for r in rows.table("review") if r["row_key"].endswith(self.POST)]:
            rows.delete("review", (review_row["row_key"], review_row["round"]))
        WikiCodec().write(self.dumps, rows)
        self.assertRegex(self.c16(), "FAIL C16.*a second answer to the gap")

    def test_another_spelling_of_the_path_is_the_same_line(self) -> None:
        gap = self.send_gap()
        row = json.dumps({**gap["fill"]["row"], "dst": self.MAIL})
        for path in ("src/Jobs.java", "./src/Jobs.java", "src//Jobs.java", "src\\Jobs.java", "src/x/../Jobs.java"):
            stored = json.dumps([{**self.cite(5)[0], "locator_json": json.dumps({"path": path, "line": 5, "line_end": 5})}])
            for value in (f"api:{path}:5", stored):
                with self.subTest(value):
                    done = run(record.main, "edge", "--kb", str(self.kb), "--gap", gap["id"], "--json", row, "--evidence", value)
                    self.assertEqual((done[0], "no cited line shows" in done[2]), (1, True), done)

    def test_filled_reviewed_and_kept_by_the_next_run(self) -> None:
        gap = self.send_gap()
        self.assertEqual(self.fill(gap, self.MAIL), (0, "ok record edge applied=4\n", ""))
        self.assertEqual(self.edges("calls")[(self.RUN, self.MAIL)], "heuristic")
        proof = [e for e in self.rows().table("evidence") if e["row_key"] == f"edge:{self.RUN}|calls|{self.MAIL}"]
        self.assertEqual([json.loads(e["locator_json"])["line"] for e in proof], [5, 2, 4])
        self.assertNotIn(gap["id"], [g["id"] for g in self.calls()])
        status = self.map("--status")[0]
        self.assertRegex(status, r"api: .* drawn by tool=\d+ model=1 person=0 \| open gaps .*call-unresolved=5")
        self.assertRegex(status, r"relations drawn by tool=\d+ model=1 person=0, not reviewed 1 \| open \d+, for a model \d+")
        self.review("pass")
        self.assertTrue(promote_row(WikiCodec(), self.dumps, PACK, faults_of, f"edge:{self.RUN}|calls|{self.MAIL}").ok)
        before = self.bytes()
        self.assertIn(" lowered=0 ", self.full())
        self.assertEqual(self.bytes(), before)
        self.assertEqual(self.edges("calls")[(self.RUN, self.MAIL)], "confirmed")
        commit(self.root / "api", {"src/Jobs.java": "// moved\n" + GAPS.replace("  void two() { a.send(); b.send(); }\n", "")})
        self.assertIn(" lowered=0 ", self.map()[0])
        self.assertEqual(self.require_gap(gap["id"])["state"], "filled")
        self.assertTrue(faults_of(self.rows(), PACK) == [])

    def test_the_rows_of_a_filled_call_have_their_parameters(self) -> None:
        self.assertEqual(self.fill(self.send_gap(), self.MAIL)[0], 0)
        stored = {n: json.loads(self.rows().get("node", (n,))["attrs_json"]).get("signature") for n in (self.RUN, self.MAIL)}
        self.assertEqual({n: bool(said) for n, said in stored.items()}, {self.RUN: True, self.MAIL: True})
        before = self.bytes()
        self.full()
        self.assertEqual(self.bytes(), before)

    def test_what_is_refused(self) -> None:
        gap, before = self.send_gap(), self.bytes()
        edge = {k: v for k, v in gap["fill"]["row"].items()}
        for row, name, why in (
            ({**edge, "dst": self.STOP}, gap["id"], "not among the 2 candidates"),
            ({**edge, "dst": self.MAIL, "src": self.POST}, gap["id"], "starts at"),
            ({**edge, "dst": self.MAIL, "origin": "extract"}, gap["id"], "is for tools"),
            ({**edge, "dst": self.MAIL}, gap["id"][:-8] + "00000000", "does not exist"),
            ({**edge, "dst": self.MAIL}, "", "--gap"),
        ):
            with self.subTest(why):
                self.assertIn(why, self.record("edge", row, name, "--evidence", json.dumps(self.cite(4)))[2])
        commit(self.root / "api", {"src/Jobs.java": GAPS + "// changed\n"})
        self.assertIn("changed since it was mapped", self.fill(gap, self.MAIL)[2])
        self.assertIn("run the map first", self.fillable()["not_listed"]["api"])
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.bytes(), before)

    def test_the_line_that_decides_the_receiver_has_to_be_cited(self) -> None:
        gap, before = self.send_gap(), self.bytes()
        for line, what in ((0, "none"), (5, "the call itself"), (2, "the target itself"), (8, "a line about something else")):
            with self.subTest(what):
                code, _, err = self.fill(gap, self.MAIL, cited=line)
                self.assertEqual(code, 1)
                self.assertIn("no cited line shows that 'mail.send' at src/Jobs.java:5 is 'Mail.send()' of src/Jobs.java", err)
                self.assertIn("that names 'Jobs' or 'Mail' or 'mail')", err)
        self.assertEqual(self.bytes(), before)
        self.assertEqual(self.fill(gap, self.MAIL)[0], 0)
        self.assertNotIn("WARN", self.c16())
        self.assertEqual(self.fill(gap, self.MAIL, cited=0)[0], 0)  # the row cites it already

    def test_check_warns_about_a_stored_row_without_that_line(self) -> None:
        gap = self.send_gap()
        with mock.patch("gungye_wiki.application.gap_uc.call_problem", lambda *_: ""):  # as an earlier version did
            self.assertEqual(self.fill(gap, self.MAIL, cited=0)[0], 0)
        said = self.c16()
        self.assertTrue(said.startswith("WARN C16_hand_relations 1; 1 row(s) do not cite the line they rest on"), said)
        self.assertIn("no cited line shows that 'mail.send'", said)
        self.assertEqual(self.fill(gap, self.MAIL)[0], 0)
        self.assertTrue(self.c16().startswith("ok"), self.c16())

    def test_the_row_goes_stale_with_that_line(self) -> None:
        self.fill(self.send_gap(), self.MAIL)
        self.review("pass")
        key = f"edge:{self.RUN}|calls|{self.MAIL}"
        self.assertTrue(promote_row(WikiCodec(), self.dumps, PACK, faults_of, key).ok)
        commit(self.root / "api", {"src/Jobs.java": GAPS.replace("{ T mail;", "{ Post mail;")})
        said = next(x for x in run(check.main, "--kb", str(self.kb))[1].splitlines() if "C7" in x)
        self.assertTrue(said.startswith("FAIL") and key in said, said)

    def test_without_the_list_of_this_machine(self) -> None:
        gap = self.send_gap()
        (self.kb / ".state" / "open-calls.json").unlink()
        self.assertIn("run map.py --full", self.fillable()["not_listed"]["api"])
        self.assertIn("does not exist", self.fill(gap, self.MAIL)[2])
        before = self.bytes()
        self.map("--full")
        self.assertEqual(self.bytes(), before)
        self.assertEqual(self.send_gap(), gap)

    def test_refuted_opens_the_gap_again(self) -> None:
        gap = self.send_gap()
        self.fill(gap, self.POST)
        self.review("refuted")
        self.assertIn("ok review next none", run(review.main, "next", "--filled", "--kb", str(self.kb))[1])
        again = self.send_gap()
        self.assertEqual(([c["id"] for c in again["candidates"]], again["refuted"]), ([self.MAIL], [self.POST]))
        for place in ("5", "4"):  # lines that it cited already are no new evidence
            self.assertIn("was refuted by review", self.fill(gap, self.POST, "--evidence", f"api:src/Jobs.java:{place}")[2])
        self.assertIn("was refuted by review", self.fill(gap, self.POST)[2])
        before = self.bytes()
        self.full()
        self.assertEqual(self.bytes(), before)
        self.assertEqual(self.fill(again, self.MAIL)[0], 0)
        self.assertEqual(self.require_gap(gap["id"])["filled_by"], f"edge:{self.RUN}|calls|{self.MAIL}")
        self.assertIn("model=1 person=0", self.map("--status")[0])
        self.assertTrue(unpaired_hand_rows(self.rows(), PACK)[0] == [])
        before = self.bytes()
        self.full()
        self.assertEqual(self.bytes(), before)

    def none(self, gap: dict, code: int = 0) -> tuple:
        done = run(record.main, "none", "--gap", gap["id"], "--kb", str(self.kb), "--evidence", "api:src/Jobs.java:4")
        self.assertEqual(done[0], code, done)
        return done

    def test_none_of_these_needs_the_line_that_says_so(self) -> None:
        gap, before = self.send_gap(), self.bytes()
        jobs = ("record.py", "none", "--gap", gap["id"], "--kb", str(self.kb))[1:]
        for places, why in (((), "'mail'"), (("5",), "'mail'"), (("2",), "'mail'"), (("99",), "nothing in these lines"), (("5-4",), "go from 5 to 4")):
            with self.subTest(places):
                cite = [x for p in places for x in ("--evidence", f"api:src/Jobs.java:{p}")]
                code, _, err = run(record.main, *jobs, *cite)
                self.assertEqual((code, why in err), (1, True), err)
        self.assertEqual(self.bytes(), before)
        self.none(gap)
        proof = [e for e in self.rows().table("evidence") if e["row_key"] == f"node:{gap['id']}"]
        self.assertEqual([json.loads(e["locator_json"])["line"] for e in proof], [5, 4])
        self.assertIn("ok C16", self.c16())
        rows = self.rows()
        rows.delete("evidence", (f"node:{gap['id']}", 2))
        WikiCodec().write(self.dumps, rows)
        self.assertRegex(self.c16(), "WARN C16.*add --evidence")  # stored by an earlier version
        self.none(gap)
        self.assertIn("ok C16", self.c16())

    def test_a_comment_or_a_string_decides_nothing(self) -> None:
        text = GAPS.replace("class Job<", "// the mail of the Job\n/* mail\n mail */ class Job<").replace(
            "  void more()", "  String s = \"mail\"; T other;\n  void more()")
        commit(self.root / "api", {"src/Jobs.java": text})
        self.map()
        gap = self.send_gap()
        for line in (4, 5, 8, 6):
            with self.subTest(text.splitlines()[line - 1]):
                code, _, err = self.fill(gap, self.MAIL, cited=line)
                self.assertEqual(code, 1 if line != 6 else 0, err)
                if line != 6:
                    self.assertIn("no comment or string", err)

    def test_evidence_is_a_place_and_the_program_works_out_the_rest(self) -> None:
        gap = self.send_gap()
        row = json.dumps({**gap["fill"]["row"], "dst": self.MAIL})
        (self.root / "api/src/Jobs.java").write_text("// local, not committed\n" + GAPS, encoding="utf-8")
        done = run(record.main, "edge", "--kb", str(self.kb), "--gap", gap["id"], "--json", row, "--evidence", "api:src/Jobs.java:4")
        self.assertEqual(done[0], 0, done)
        git(self.root / "api", "checkout", "-q", "--", ".")
        stored = [e for e in self.rows().table("evidence") if e["row_key"] == f"edge:{self.RUN}|calls|{self.MAIL}"]
        cited = next(e for e in stored if json.loads(e["locator_json"])["line"] == 4)
        self.assertEqual(json.loads(cited["anchor_json"])["sha256"], json.loads(self.cite(4)[0]["anchor_json"])["sha256"])
        for wrong, why in (("nowhere:a.java:4", "no source 'nowhere' is registered; there are: "), ("api:src/Jobs.java", "names no place"),
                           ("api:src/Gone.java:4", "cannot cite api:src/Gone.java"), ("api:src/Jobs.java:x", "names no place")):
            with self.subTest(wrong):
                code, _, err = run(record.main, "edge", "--kb", str(self.kb), "--json", row, "--evidence", wrong)
                self.assertEqual((code, why in err), (2, True), err)

    def test_none_of_these_is_kept_until_there_is_another_candidate(self) -> None:
        gap = self.send_gap()
        self.assertIn("none of 2 candidate(s)", self.none(gap)[1])
        self.assertNotIn(gap["id"], [g["id"] for g in self.calls()])
        self.assertEqual(json.loads(self.require_gap(gap["id"])["candidates"]), [self.MAIL, self.POST])
        self.assertIn("is none, not open", self.none(gap, 1)[2])
        self.assertIn("is none, not open", self.fill(gap, self.MAIL)[2])
        self.assertRegex(self.map("--status")[0], r"api: .* model=0 person=0 \| open gaps .*call-unresolved=5(.|\n)*not reviewed 1 ")
        before = self.bytes()
        self.full()
        self.assertEqual(self.bytes(), before)
        self.review("pass")
        self.assertTrue(promote_row(WikiCodec(), self.dumps, PACK, faults_of, f"node:{gap['id']}").ok)
        self.assertRegex(self.map("--status")[0], r"not reviewed 0 ")
        commit(self.root / "api", {"src/Jobs.java": "// moved\n" + GAPS.replace("class Post { void send() {} }", "class Post { }")})
        self.map()  # fewer candidates and other lines: still none of them
        self.assertEqual(self.rows().get("node", (gap["id"],))["confidence"], "confirmed")
        self.assertEqual((faults_of(self.rows(), PACK), unpaired_hand_rows(self.rows(), PACK)[0]), ([], []))
        commit(self.root / "api", {"src/Jobs.java": GAPS + "class Fax { void send() {} }\n"})
        self.map()
        again = self.send_gap()
        self.assertEqual((again["id"], len(again["candidates"])), (gap["id"], 3))
        self.assertEqual(self.rows().get("node", (gap["id"],))["confidence"], "tool-checked")
        before = self.bytes()
        self.full()
        self.assertEqual(self.bytes(), before)
        self.none(again)
        self.assertEqual(self.require_gap(gap["id"])["state"], "none")

    def test_none_of_these_can_be_refuted(self) -> None:
        gap = self.send_gap()
        self.none(gap)
        self.review("refuted")
        again = self.send_gap()
        self.assertTrue(again["none_refuted"])
        self.assertIn("fill it instead", self.none(again, 1)[2])
        more = ("--evidence", "api:src/Jobs.java:4", "--evidence", "api:src/Jobs.java:1")
        done = run(record.main, "none", "--gap", gap["id"], "--kb", str(self.kb), *more)
        self.assertEqual((done[0], "fill it instead" in done[2]), (1, True), done)
        before = self.bytes()
        self.full()
        self.assertEqual(self.bytes(), before)
        self.assertEqual(self.fill(again, self.MAIL)[0], 0)
        before = self.bytes()
        self.full()
        self.assertEqual(self.bytes(), before)

    def test_the_call_that_meant_none_of_these_is_gone(self) -> None:
        for reviewed in (False, True):
            with self.subTest(reviewed=reviewed):
                gap = self.send_gap()
                self.none(gap)
                if reviewed:
                    self.review("pass")
                    self.assertTrue(promote_row(WikiCodec(), self.dumps, PACK, faults_of, f"node:{gap['id']}").ok)
                commit(self.root / "api", {"src/Jobs.java": GAPS.replace("mail.send(); }", "}")})
                self.map()
                left = self.stored_gap(gap["id"])
                self.assertEqual(left and left["state"], "void" if reviewed else None)
                self.assertEqual(faults_of(self.rows(), PACK), [])
                before = self.bytes()
                self.full()
                self.assertEqual(self.bytes(), before)
                commit(self.root / "api", {"src/Jobs.java": GAPS})
                self.map()
                self.assertEqual(self.send_gap()["id"], gap["id"])

    def test_none_is_only_for_a_listed_call(self) -> None:
        before = self.bytes()
        self.assertIn("no uncertain call", self.none({"id": self.gaps("base-unbound")[0]["id"]}, 1)[2])
        self.assertIn("no uncertain call", self.none({"id": "gap.nowhere"}, 1)[2])
        with self.assertRaises(SystemExit):
            record.main(["none", "--kb", str(self.kb)])
        self.assertEqual(self.bytes(), before)

    def test_a_refuted_binding_joins_nothing(self) -> None:
        self.bind()
        self.map()
        links = self.edges("requests")
        self.assertTrue(links)
        self.assertTrue(add_review_verdict(
            WikiCodec(), CLOCK, self.dumps, PACK, faults_of, row_key=f"node:{BIND}", verdict="refuted", reason="another server").ok)
        gone = refuted_rows(self.rows())
        self.assertLessEqual({f"edge:{a}|requests|{b}" for a, b in links}, gone)
        self.map()
        self.assertEqual(self.edges("requests"), {})
        self.assertIn("API_URL", [g["base"] for g in self.fillable("--reason", "base-unbound")["gaps"]])

    def test_a_stub_is_no_candidate(self) -> None:
        commit(self.root / "api", {"src/test/FakeMail.java": "class FakeMail { void send() {} }\n"})
        self.map()
        self.assertEqual([c["id"] for c in self.send_gap()["candidates"]], [self.MAIL, self.POST])

    def test_the_call_is_gone(self) -> None:
        gap = self.send_gap()
        self.fill(gap, self.MAIL)
        commit(self.root / "api", {"src/Jobs.java": GAPS.replace("mail.send(); }", "}")})
        out, _ = self.map()
        self.assertEqual(self.require_gap(gap["id"])["state"], "void")
        self.assertIn(" contradicted=0 ", out)
        commit(self.root / "api", {"src/Jobs.java": GAPS})
        self.map()
        self.assertEqual(self.require_gap(gap["id"])["state"], "filled")

    def test_the_target_is_gone(self) -> None:
        gap = self.send_gap()
        self.fill(gap, self.POST)
        commit(self.root / "api", {"src/Jobs.java": GAPS.replace("class Post { void send() {} }", "class Post { }")})
        self.assertIn(self.POST, " ".join([*self.map()[0].splitlines()]))
        self.assertEqual(self.require_gap(gap["id"])["state"], "open")
        again = self.send_gap()
        self.assertEqual([c["id"] for c in again["candidates"]], [self.MAIL])
        self.assertIn("model=0", self.map("--status")[0])
        self.assertEqual(self.fill(again, self.MAIL)[0], 0)
        self.assertEqual(unpaired_hand_rows(self.rows(), PACK), ([], 2))
        self.assertIn("model=1 person=0", self.map("--status")[0])
        before = self.bytes()
        self.full()
        self.assertEqual(self.bytes(), before)

    def test_a_refuted_call_that_is_gone_is_no_contradiction(self) -> None:
        gap = self.send_gap()
        self.fill(gap, self.POST)
        self.review("refuted")
        self.sure = "Mail"
        self.assertIn(" contradicted=0 ", self.full())
        self.assertEqual(self.require_gap(gap["id"])["state"], "void")
        self.assertEqual(unpaired_hand_rows(self.rows(), PACK), ([], 1))

    def test_a_tool_proves_another_target(self) -> None:
        gap = self.send_gap()
        self.fill(gap, self.POST)
        self.review("pass")
        self.assertTrue(promote_row(WikiCodec(), self.dumps, PACK, faults_of, f"edge:{self.RUN}|calls|{self.POST}").ok)
        self.sure = "Mail"
        out = self.full()
        self.assertIn(f"  contradicted edge:{self.RUN}|calls|{self.POST}", out)
        self.assertEqual(self.require_gap(gap["id"])["state"], "contradicted")
        calls = self.edges("calls")
        self.assertEqual((calls[(self.RUN, self.POST)], calls[(self.RUN, self.MAIL)]), ("heuristic", "tool-checked"))

    def test_another_call_in_the_statement_is_no_contradiction(self) -> None:
        for gap in [g for g in self.calls() if g["raw"] == "stop"]:
            self.assertEqual(self.fill(gap, self.STOP)[0], 0)
        out = self.full()  # `next(mail.stop())` also holds a call the tool is sure of
        self.assertIn(" contradicted=0 ", out)
        self.assertEqual(self.edges("calls")[(self.MORE, self.STOP)], "heuristic")

    def test_a_tool_proves_the_same_target(self) -> None:
        gap = self.send_gap()
        self.fill(gap, self.MAIL)
        self.sure = "Mail"
        self.full()
        self.assertEqual(self.edges("calls")[(self.RUN, self.MAIL)], "tool-checked")
        self.assertIsNone(self.stored_gap(gap["id"]))


@NEEDS_PARSERS
class TestCopiedValues(unittest.TestCase):
    def test_drift_retires_only_stale_value_joins(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        kb, repo = _KB(root), root / "shop"
        kb_pack = with_track_jobs(open_packs(TomlPackLoader(), [ROOT / "packs" / "code-repo"]))
        if "joined" not in kb_pack.rels:
            joined = RelSpec("joined", "조인하는", ("module",), ("module",), writer="tool")
            kb_pack = replace(kb_pack, rels={**kb_pack.rels, "joined": joined})
        pack = replace(kb_pack, gap_reasons={**kb_pack.gap_reasons, "copied-values-drift": "model"})
        kb.pack = pack
        kb.codec = WikiCodec(pack=pack)

        def copies(value: str) -> dict[str, str]:
            return {"status.csv": f"value\n{value}\n", "seed.sql": f"INSERT INTO status (value) VALUES ('{value}');\n"}

        commit_source(repo, {**copies("open"),
                             "status.py": "from enum import Enum\nclass Status(Enum):\n    OPEN = 'open'\n",
                             "parent.py": "from typing import Protocol\nclass Store(Protocol): pass\n",
                             "child.py": "from parent import Store\nclass Impl(Store): pass\n"})
        kb.source("shop", repo)
        extracted = kb.extract(jobs=True)
        self.assertTrue(extracted.ok, extracted.errors)

        @command_scope()
        def draw() -> None:
            vcs = make_vcs_by_kind()["code"]
            done = draw_map(kb.fs, kb.codec, pack, faults_of, vcs, make_evidence_adapters(kb.dir)["code"],
                            lambda pinned: CommitSourceTree(vcs, pinned), (PythonClientReader(),),
                            kb_dir=str(kb.dir), dump_dir=kb.dumps, extras=map_cli._extras, extra_files=ValueFiles(),
                            fallback_ok={"shop": "Read this test fixture without a language server"})
            self.assertTrue(done.written.ok, done)
            self.assertFalse(done.written.refused, done.written.refused)

        def joins() -> dict[tuple[str, str], int]:
            rows = kb.rows()
            evidence = evidence_by_key(rows)
            return {(row["src"], row["dst"]): len(evidence[row_key_for_row("edge", row)])
                    for row in rows.table("edge") if row["rel"] == "joined"}

        child, parent = "mod.shop/child.py", "mod.shop/parent.py"
        protocol = {(child, parent): 1, (parent, child): 1}
        csv, code, sql = ("mod.shop/" + path for path in ("status.csv", "status.py", "seed.sql"))
        draw()
        surviving = {**protocol, (sql, csv): 2}
        self.assertEqual(joins(), {**surviving, (csv, code): 2, (sql, code): 2})
        commit_source(repo, copies("closed"))
        draw()
        self.assertEqual(joins(), surviving)
        gaps = [json.loads(row["attrs_json"]) for row in kb.rows().table("node") if row["type"] == "gap"]
        self.assertCountEqual([(gap["reason"], gap["rel"]) for gap in gaps if gap["rel"] == "joined"],
                              [("copied-values-drift", "joined")] * 2)


class TestMapIntoKb(KbCase):
    def test_one_binding_turns_waiting_calls_into_links(self) -> None:
        out, _ = self.map()
        self.assertIn("ok map calls=4 routes=3 links=0", out)
        self.assertIn("WAIT map web: 3 calls wait for API_URL: which server is it?\n  to answer", out)
        self.assertNotIn("WAIT", self.map("--dry-run")[0])
        gap = self.gaps("base-unbound")
        self.assertEqual([(g["waits"], g["base"], g["at"]) for g in gap], [(3, "API_URL", "web:src/orders.ts:2")])
        self.assertEqual(self.edges("requests"), {})
        self.assertEqual(
            self.edges("routes"),
            {
                (LIST, "fn.api/src/main/java/Orders.java::Orders.list()"): "tool-checked",
                (ONE, "fn.api/src/main/java/Orders.java::Orders.one(Long)"): "tool-checked",
            },
        )

        self.bind(cited=True)
        self.assertNotIn("WAIT", self.map()[0])
        links = {("fn.web/src/orders.ts::list", LIST), ("fn.web/src/orders.ts::one", ONE)}
        # The binding is a model's and not reviewed: neither are the links that rest on it.
        self.assertEqual(self.edges("requests"), dict.fromkeys(links, "heuristic"))
        self.assertEqual([(g["path"], g["closed_by"]) for g in self.gaps("no-route")], [("/v1/nowhere", "person")])
        self.assertEqual(self.gaps("base-unbound"), [])

        done = add_review_verdict(
            WikiCodec(), CLOCK, self.dumps, PACK, faults_of, row_key=f"node:{BIND}", expected_sha256=sha_of(self.dumps, f"node:{BIND}"), verdict="pass", reason="read both"
        )
        self.assertTrue(done.ok, done.error)
        self.assertTrue(promote_row(WikiCodec(), self.dumps, PACK, faults_of, f"node:{BIND}").ok)
        self.map()
        self.assertEqual(self.edges("requests"), dict.fromkeys(links, "tool-checked"))
        before = self.bytes()
        sleep(1.1)
        self.map()
        self.assertEqual(self.bytes(), before)

    def test_removed_fastapi_guard_is_retired(self) -> None:
        def context(*args, **kwargs):
            ctx = load_kb_context(*args, **kwargs)
            if "guards" in ctx.pack.rels:
                return ctx
            guard = RelSpec("guards", "guards", ("function",), ("route",), writer="tool")
            pack = replace(ctx.pack, rels={**ctx.pack.rels, "guards": guard})
            return replace(ctx, pack=pack, codec=WikiCodec(pack=pack))

        self.enterContext(mock.patch.object(map_cli, "load_kb_context", context))
        route = ('import fastapi\napp = fastapi.FastAPI()\ndef check(): pass\n'
                 '@app.get("/guarded", dependencies=[fastapi.Depends(check)])\ndef read(): pass\n')
        commit(self.root / "api", {"guarded.py": route})
        self.map()
        self.assertEqual([left for left, _ in self.edges("guards")], ["fn.api/guarded.py::check"])
        commit(self.root / "api", {"guarded.py": route.replace(", dependencies=[fastapi.Depends(check)]", "")})
        self.map()
        self.assertEqual(self.edges("guards"), {})
        self.assertFalse(any("|guards|" in e["row_key"] for e in self.rows().table("evidence")))

    def confirm(self) -> tuple[int, str, str]:
        passed = run(review.main, "add", "--kb", str(self.kb), "--row-key", f"node:{BIND}", *read_of(self.kb, f"node:{BIND}"), "--verdict", "pass", "--reason", "x")
        self.assertEqual(passed[0], 0, passed)
        return run(promote.main, f"node:{BIND}", "--kb", str(self.kb))

    def test_a_prefix_that_no_call_fits_is_not_confirmed(self) -> None:
        self.map()
        self.assertEqual(run(fetch.main, "--kb", str(self.kb))[0], 0)
        said = "0 of the 3 calls to 'API_URL' in 'web' match a route of 'api' with the prefix '/api'; " \
            "the prefix '/v1' fits more (2 of 3)"
        self.assertIn(f"note record promote.py will refuse this binding: {said}", self.bind("/api", cited=True))
        code, _, err = self.confirm()
        self.assertEqual((code, said in err), (1, True), err)
        self.assertEqual(self.rows().get("node", (BIND,))["confidence"], "heuristic")
        self.map()  # the wrong binding is in use now: the calls it left without a route still count
        code, _, err = run(promote.main, f"node:{BIND}", "--kb", str(self.kb))
        self.assertEqual((code, said in err), (1, True), err)

        (self.kb / ".state" / "requests.json").unlink()
        self.assertIn("not known on this machine", run(promote.main, f"node:{BIND}", "--kb", str(self.kb))[2])

    def by_a_person(self) -> tuple[int, str, str]:
        with mock.patch("scripts.review._typed_by_person", lambda *_: True):
            passed = run(review.main, "add", "--kb", str(self.kb), "--row-key", f"node:{BIND}", "--verdict", "pass",
                         "--reason", "x", "--by-person")
        self.assertEqual(passed[0], 0, passed)
        return run(promote.main, f"node:{BIND}", "--kb", str(self.kb))

    def test_a_binding_that_cites_nothing_needs_a_person(self) -> None:
        commit(self.root / "web", {"src/orders.ts": "export function list() {\n  return fetch(`${API_URL}/orders`);\n}\n"})
        self.map()
        self.assertEqual(run(fetch.main, "--kb", str(self.kb))[0], 0)
        self.assertNotIn("note record", self.bind())  # every call fits, and still nothing shows the server
        ctx = load_kb_context(str(self.kb), sources="skip")
        rows = read_rows(ctx.codec, str(ctx.dump_dir))  # as stored earlier, when a row could cite nothing
        rows.set_table("evidence", [e for e in rows.table("evidence") if e["row_key"] != f"node:{BIND}"])
        self.assertFalse(write_rows(ctx.codec, str(ctx.dump_dir), rows))
        passed = run(review.main, "add", "--kb", str(self.kb), "--row-key", f"node:{BIND}", *read_of(self.kb, f"node:{BIND}"), "--verdict", "pass", "--reason", "x")
        self.assertEqual((passed[0], "has no evidence" in passed[2]), (1, True), passed)
        self.assertEqual(run(promote.main, f"node:{BIND}", "--kb", str(self.kb))[0], 1)
        self.assertEqual(self.by_a_person()[0], 0)

    def test_a_partial_fit_needs_a_person(self) -> None:
        self.map()
        self.assertEqual(run(fetch.main, "--kb", str(self.kb))[0], 0)
        said = "2 of the 3 calls to 'API_URL' in 'web' match a route of 'api' with the prefix '/v1'; a partial fit needs a person"
        self.assertIn(said, self.bind(cited=True))
        code, _, err = self.confirm()
        self.assertEqual((code, said in err), (1, True), err)
        self.assertEqual(self.by_a_person()[0], 0)

    def test_an_address_that_every_call_fits_and_a_tie(self) -> None:
        commit(self.root / "web", {"src/orders.ts": "export function list() {\n  return fetch(`${API_URL}/orders`);\n}\n"})
        self.map()
        self.assertEqual(run(fetch.main, "--kb", str(self.kb))[0], 0)
        self.assertNotIn("note record", self.bind(cited=True))
        commit(self.root / "api", {"src/main/java/Old.java": API.replace("Orders", "Old").replace('"/orders"', '"/old/orders"')})
        self.map()
        code, _, err = self.confirm()
        self.assertEqual((code, "the prefix '/v1/old' fits as well (1 of 1), and that needs a person" in err), (1, True), err)
        self.assertEqual(self.by_a_person()[0], 0)

    def test_a_foreign_host_needs_a_setting_of_the_server_or_a_person(self) -> None:
        config = "src/main/resources/application.properties"
        web = "export function list() {\n  return fetch('https://api.example.org/v1/orders');\n}\n"
        commit(self.root / "web", {"src/orders.ts": web})
        commit(self.root / "api", {config: "# api.example.org\nweb.origin=https://my-api.example.org\npublic.url=https://api.example.org\n"})
        self.map()
        self.assertEqual(run(fetch.main, "--kb", str(self.kb))[0], 0)
        gap = next(g for g in json.loads(self.map("--gaps", "--fillable")[0])["gaps"] if "example.org" in g.get("base", ""))
        row, node = gap["fill"]["row"], gap["fill"]["row"]["id"]
        attrs = {**json.loads(row["attrs_json"]), "server": "api", "prefix": gap["prefixes"][0]["prefix"]}
        row = {**row, "attrs_json": json.dumps(attrs)}

        def record_it(*cited: tuple[str, str, int]) -> str:
            proofs = []
            for source, path, line in cited or (("web", "src/orders.ts", 1),):  # no row without a source; this line shows no server
                text = (self.root / source / path).read_text(encoding="utf-8").splitlines()[line - 1]
                proofs.append({"kind": "code", "source": source, "locator_json": json.dumps({"path": path, "line": line, "line_end": line}),
                               "anchor_json": json.dumps({"commit": git(self.root / source, "rev-parse", "HEAD"),
                                                          "sha256": hashlib.sha256(text.encode()).hexdigest()})})
            done = run(record.main, "node", "--kb", str(self.kb), "--gap", gap["id"], "--json", json.dumps(row),
                       "--evidence", json.dumps(proofs))
            self.assertEqual(done[0], 0, done)
            return done[1]

        def promoted(*who: str) -> tuple[int, str]:
            passed = run(review.main, "add", "--kb", str(self.kb), "--row-key", f"node:{node}", *read_of(self.kb, f"node:{node}"), "--verdict", "pass", "--reason", "x", *who)
            self.assertEqual(passed[0], 0, passed)
            code, _, err = run(promote.main, f"node:{node}", "--kb", str(self.kb))
            return code, err

        said = "names the host 'api.example.org', and no cited line of 'api' says that this is 'api'"
        # the client's own line, a comment, another host that ends the same
        self.assertIn(said, record_it())
        self.assertIn(said, record_it(("web", "src/orders.ts", 2), ("api", config, 1), ("api", config, 2)))
        code, err = promoted()
        self.assertEqual((code, said in err, "or it needs a person" in err), (1, True, True), err)
        with mock.patch("scripts.review._typed_by_person", lambda *_: True):
            self.assertEqual(promoted("--by-person")[0], 0)
        self.assertNotIn("note record", record_it(("api", config, 3)))
        self.assertEqual(self.rows().get("node", (node,))["confidence"], "heuristic")
        self.assertEqual(promoted()[0], 0)
        self.assertNotIn(said, run(check.main, "--kb", str(self.kb))[1])

    def test_not_even_a_person_confirms_what_another_prefix_fits_better(self) -> None:
        commit(self.root / "api", {"src/main/java/Old.java": API.replace("Orders", "Old").replace('"/orders"', '"/old/orders"')
                                   .replace('  @GetMapping("/{id}")\n  Order one(Long id) { return find(id); }\n', "")})
        self.map()
        self.assertEqual(run(fetch.main, "--kb", str(self.kb))[0], 0)
        self.bind("/v1/old")
        code, _, err = self.by_a_person()
        self.assertEqual((code, "1 of the 3 calls" in err, "'/v1' fits more (2 of 3)" in err), (1, True, True), err)

    def test_a_link_says_that_a_model_reviewed_its_address(self) -> None:
        commit(self.root / "web", {"src/orders.ts": "export function list() {\n  return fetch(`${API_URL}/orders`);\n}\n"})
        self.map()
        self.assertEqual(run(fetch.main, "--kb", str(self.kb))[0], 0)
        self.bind(cited=True)
        self.assertEqual(self.confirm()[0], 0)
        self.map()
        plan = self.root / "plan.json"
        plan.write_text(json.dumps({"question": "q", "steps": [
            {"op": "Path", "args": {"a": "fn.web/src/orders.ts::list", "b": LIST}, "out": "p"}]}), encoding="utf-8")

        def shown() -> tuple[str, str, list]:
            asked = [run(m, "--plan", str(plan), "--kb", str(self.kb), *more) for m, more in (
                (query.main, ()), (answer.main, ()), (answer.main, ("--format", "json")))]
            self.assertEqual([a[0] for a in asked], [0, 0, 0], asked)
            lines = [next(x for x in a[1].splitlines() if "requests" in x and LIST in x) for a in asked[:2]]
            return lines[0], lines[1], json.loads(asked[2][1])["edges"][0].get("rests_on")

        note = f"[address reviewed by a model only: {BIND}]"
        first, second, data = shown()
        self.assertEqual(("[tool-checked]" in first, note in first, note in second), (True, True, True), (first, second))
        self.assertEqual(data, [{"id": BIND, "checked_by": "model"}])
        self.assertEqual(self.by_a_person()[0], 0)
        first, second, data = shown()
        self.assertEqual(("[address" in first, "[address" in second, data), (False, False, None))

    def test_a_binding_to_a_server_without_an_index_is_not_confirmed(self) -> None:
        self.allow("")  # shop cannot be read: its language server is missing
        self.map(code=1)
        self.assertEqual(run(fetch.main, "--kb", str(self.kb))[0], 0)
        self.assertIn("server 'shop' is not indexed", self.bind("", "shop", cited=True))
        code, _, err = self.confirm()
        self.assertEqual((code, "server 'shop' is not indexed" in err), (1, True), err)

    def test_the_settings_of_the_server_offer_the_prefix(self) -> None:
        folder = self.root / "api"
        commit(folder, {"src/main/resources/application.properties": "a=b\nserver.servlet.context-path=/v1/\n"})
        kb = str(self.kb)
        run(add_source.main, "api", "../api", "--kb", kb, "--kind", "code", "--branch", "main", "--settings", "{}")
        self.map()
        gap = next(g for g in json.loads(self.map("--gaps", "--fillable")[0])["gaps"] if g["rel"] == "binding")
        setting = "api:src/main/resources/application.properties:2 /v1"
        self.assertEqual(gap["prefixes"][0], {"server": "api", "prefix": "/v1", "matches": 2, "of": 3, "settings": [setting]})
        self.bind()
        proof = [json.loads(e["locator_json"]) for e in self.rows().table("evidence") if e["row_key"] == f"node:{BIND}"]
        self.assertIn(("src/main/resources/application.properties", 2), [(p["path"], p["line"]) for p in proof])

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
        times = "row_time.sql"  # what changed and came back says so since now
        self.assertEqual({**self.bytes(), times: b""}, {**first, times: b""})

    def test_only_the_pinned_version_counts(self) -> None:
        self.allow(FALLBACK)
        self.versions["java"] = "1.9"
        before = self.index("api")
        _, err = self.map(code=1)
        self.assertIn("java language server is 1.9, pinned 2.0; run `gye install java --yes`", err)
        self.assertEqual((before, self.index("api")), ({}, {}))
        self.versions.clear()
        self.map()
        self.assertTrue(self.c15().startswith("WARN"))
        with mock.patch.object(check, "pinned_versions", lambda: {**PINNED, "java": "2.1"}):
            self.assertRegex(self.c15(), r"^FAIL .*api: read by lsp\.java@2\.0, pinned 2\.1")

    def test_with_another_server_of_php_only_php_is_read_anew_and_once(self) -> None:
        self.states.clear()
        self.map()
        self.versions["php"] = "5.0"
        with mock.patch.object(map_cli, "pinned_versions", lambda: {**PINNED, "php": "5.0"}):
            self.started.clear()
            self.map()
            self.assertEqual({use.source for server in self.started for use in server.account}, {"shop"})
            self.assertIn("lsp.php@5.0", self.index("shop")["analyzers"].split())
            self.started.clear()
            self.map()
            self.assertEqual([use.source for server in self.started for use in server.account], [])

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
        self.assertEqual(sorted((g["rel"], g["waits"], g["at"], g["closed_by"]) for g in self.gaps("parse-error")),
                         [(rel, 1, "web:src/orders.ts:1", "tool") for rel in ("calls", "requests")])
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
        self.assertEqual(self.record("node", {**route, "id": "route.shop/GET /api/x"}, gap, *sourced.of_gap(self.kb, gap))[0], 0)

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

    def translate(
        self, *, links: list[Link] | None = None, routes: list[Route] | None = None, calls: dict[str, int] | None = None,
        health: list[Health] | None = None, gaps: list[Gap] | None = None, unread: list[Unread] | None = None,
    ):
        found = RouteMap(
            links=[Link(self.CALL, self.ROUTE)] if links is None else links,
            routes=[self.ROUTE] if routes is None else routes, calls={"web": 1} if calls is None else calls,
            health=health or [], gaps=gaps or [], unread=unread or [],
            read_by={"web": {"ts-calls": 1}, "api": {"spring-routes": 1}},
        )
        return translate(found, self.plan(), map_cli.make_readers(), {"web": "test", "api": "test"})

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
        self.assertEqual(sorted(g.reason for g in done.map.gaps), ["parse-error", "target-not-indexed"], "a file is told once")
        coverage = {i.source: dict(i.coverage) for i in done.map.indexes}
        self.assertEqual(coverage["api"], {"requests": "partial", "routes": "partial"}, "and still counts for both kinds")

    def test_a_file_that_was_not_read_may_hold_a_caller(self) -> None:
        found = RouteMap(unread=[Unread("api", "P.java", "parse_error: syntax error"), Unread("api", "Q.java", "sensitive_name")], read_by={"api": {"spring-routes": 1}})
        done = translate(found, self.plan(), map_cli.make_readers(), {}, callers=map_cli.make_callers())
        self.assertEqual([(g.rel, g.waits) for g in done.map.gaps if g.reason == "parse-error"], [("requests", 1), ("calls", 1)], "a caller may stand in it")

    def test_a_route_declared_twice_is_a_gap(self) -> None:
        done = self.translate(links=[], calls={}, routes=[self.ROUTE, replace(self.ROUTE, line=9, lines=(9, 9))])
        self.assertEqual(done.map.routes, ())
        self.assertEqual([(g.reason, g.candidates) for g in done.map.gaps], [("route-ambiguous", ("api:O.java:5", "api:O.java:9"))])

    def test_a_message_without_a_known_queue_is_a_gap_of_its_own_kind(self) -> None:
        gap = Gap("call", "name_not_literal", "web", "a.ts", 3, detail="name_not_literal: topic", base="mq:kafka", rel="publishes")
        done = self.translate(links=[], gaps=[gap], calls={"web": 1})
        self.assertEqual([(g.kind, g.reason, g.rel) for g in done.map.gaps], [("message", "queue-dynamic", "publishes")])
        self.assertTrue(done.balanced)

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
        self.assertEqual(faults_of(rows, PACK), [])
        rows.upsert("edge", {"src": orders, "rel": "has", "dst": users, "origin": "extract", "confidence": "heuristic"})
        self.assertNotEqual(faults_of(rows, PACK), [])
        code, _, err = self.record("node", {**table, "origin": "agent"})
        self.assertEqual(code, 1)
        self.assertIn("'table' is drawn by tools", err)


if __name__ == "__main__":
    unittest.main()

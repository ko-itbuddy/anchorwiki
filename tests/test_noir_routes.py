"""OWASP Noir adds the APIs of frameworks that no reader of ours reads: marked, never certain, and silence is no proof.

The reports are recorded from Noir 1.6.0 for invented code, cut to the fields that count. One test runs the real program."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.libraries.registry import declared, known
from gungye_wiki.adapters.system.on_path import on_path
from gungye_wiki.adapters.route_map import noir
from gungye_wiki.adapters.route_map.express_routes import ExpressRouteReader
from gungye_wiki.adapters.route_map.noir import LEFT_TO_US, READ_BY_US, Noir, find_noir, read_report
from gungye_wiki.adapters.route_map.source_tree import LocalSourceTree
from gungye_wiki.adapters.route_map.ts_calls import TsCallReader
from gungye_wiki.application.map_kb_uc import MapPlan, translate
from gungye_wiki.application.map_uc import build_route_map
from gungye_wiki.domain.definition_text import route_summary
from gungye_wiki.domain.found_rows import marks_of
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.route_map import Binding, MapConfig, Route, SourceConfig, show_path
from gungye_wiki.ports.route_map import ProgramRead
from scripts import add_source, build, fetch, init, map as draw, query
from scripts._wiring import load_kb_context
from tests.test_ddl_kb import commit, git
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]
GO = """package main
import "github.com/gin-gonic/gin"
func listOrders(c *gin.Context) { c.JSON(200, nil) }

func main() {
	r := gin.Default()
	api := r.Group("/api")
	api.GET("/orders", listOrders)
	api.POST("/orders/:id/lines", func(c *gin.Context) {})
	env := r.Group(os.Getenv("PREFIX"))
	env.GET("/users", listOrders)
	r.Any("/any", listOrders)
}
"""
EVERY = "CONNECT DELETE GET HEAD OPTIONS PATCH POST PUT TRACE".split()
FILES = {"cmd/main.go": GO, "go.mod": "module example.com/shop\nrequire github.com/gin-gonic/gin v1.9.1\n"}


def endpoint(verb: str, url: str, line: int, handler: tuple[str, int] | None = ("listOrders", 3), file: str = "cmd/main.go", tech: str = "go_gin",
             **more: object) -> dict[str, object]:
    path = f"source/{file}"
    told = {"handler": {"name": handler[0], "path": path, "line": handler[1]}} if handler else {}
    return {**told, "url": url, "method": verb, "protocol": "http", "params": [], "details": {
        "code_paths": [{"path": path, "line": line}], "technology": tech, "origins": [{"technology": tech, "kind": "code", "project": "."}]}, **more}


def report(*endpoints: dict[str, object], errors: tuple[dict[str, str], ...] = ()) -> str:
    return json.dumps({"endpoints": endpoints, "passive_results": [], "errors": errors, "scan_technologies": ["go_gin"]})


SHOP = report(
    endpoint("GET", "/api/orders", 8), endpoint("POST", "/api/orders/:id/lines", 9, ("closure", 9)),
    endpoint("GET", "/users", 11, resolution={"prefix": "unresolved"}), *(endpoint(verb, "/any", 12) for verb in EVERY))
BROKEN = report(errors=({"tech": "go_gin", "message": "skipped 1 file: source/cmd/main.go; first error: too deep"},))


class Recorded(Noir):
    """Noir with a report that was recorded."""

    def __init__(self, said: str = SHOP, code: int = 0) -> None:
        super().__init__("/none/noir", "1.6.0")
        self.said = (said, code)

    def read(self, repo: str, files: dict[str, str]) -> ProgramRead:
        found = read_report(*self.said, repo, files, self.version, "source/")
        found.file = min(files)
        return found


def of(said: str, code: int = 0, files: dict[str, str] | None = None) -> ProgramRead:
    return read_report(said, code, "api", files or FILES, "1.6.0", "source/")


class ReportTest(unittest.TestCase):
    def test_routes_and_what_is_not_certain(self) -> None:
        found = of(SHOP)
        self.assertEqual([(r.verb, show_path(r.path), r.file, r.line, r.handler, r.handler_file, r.handler_lines) for r in found.routes], [
            ("GET", "/api/orders", "cmd/main.go", 8, "listOrders", "cmd/main.go", (3, 3)),
            ("POST", "/api/orders/{}/lines", "cmd/main.go", 9, "closure", "", (0, 0)),
            ("ANY", "/any", "cmd/main.go", 12, "listOrders", "cmd/main.go", (3, 3)),
        ])
        self.assertEqual({r.read_by for r in found.routes}, {"OWASP Noir 1.6.0"})
        self.assertEqual([(g.path, g.line, g.detail, g.read_by) for g in found.gaps], [("/users", 11, "prefix unresolved", "OWASP Noir 1.6.0")])
        self.assertEqual((found.problem, found.left_out), ("", 0))

    def test_an_error_is_said_and_what_was_read_stays(self) -> None:
        self.assertEqual(of(BROKEN, 2).problem, "skipped 1 file: cmd/main.go; first error: too deep")
        partly = of(report(endpoint("GET", "/api/orders", 8), errors=({"tech": "x", "message": "lost one"},)))
        self.assertEqual((len(partly.routes), partly.problem), (1, "lost one"))
        for said, code in (("", 1), ("no list", 0), ("[]", 0), ('{"endpoints": 1, "errors": []}', 0), (report(), 2)):
            with self.subTest(said=said, code=code):
                self.assertIn(f"code {code}", of(said, code).problem)

    def test_addresses(self) -> None:
        for url, path in {
            "/a/{id}": "/a/{}", "/a/{id:int}/b": "/a/{}/b", "/a/<int:id>/": "/a/{}", "/a/<id>": "/a/{}", "/": "/",
            "/a/<path:rest>": None, "/a/*rest": None, "/a/{*rest}": None, "/a/{id}.json": None, "/a/:id?": None, "/^b/(x)$": None,
            "http://x.example/a": None,
        }.items():
            with self.subTest(url):
                found = of(report(endpoint("GET", url, 8)))
                self.assertEqual([show_path(r.path) for r in found.routes], [path] if path else [])
                self.assertEqual([g.path for g in found.gaps], [] if path else [url])

    def test_a_handler_counts_only_where_its_line_shows_it(self) -> None:
        for handler, expected in ((("orders#listOrders", 3), ("listOrders", "cmd/main.go")), (("listOrders", 4), ("listOrders", "")),
                                  (("listOrders", 400), ("listOrders", "")), (None, ("", ""))):
            with self.subTest(handler):
                route = of(report(endpoint("GET", "/a", 8, handler))).routes[0]
                self.assertEqual((route.handler, route.handler_file), expected)

    def test_what_is_no_api_of_the_code_is_counted(self) -> None:
        spec = endpoint("GET", "/a", 8)
        spec["details"]["origins"] = [{"technology": "oas3", "kind": "spec"}]  # type: ignore[index]
        found = of(report(spec, endpoint("GET", "/ours", 8, tech="js_express"), endpoint("SEND", "/m", 8, protocol="mqtt"),
                          endpoint("GET", "/gone", 8, file="gone.go"), endpoint("GET", "/late", 80), {"url": "/x"}))
        self.assertEqual((found.routes, found.gaps, found.left_out), ([], [], 6))

    def test_every_framework_that_we_read_is_left_to_us(self) -> None:
        read = declared()
        ours = {one.name for one in known() if one.does == "routes" and read.get(one.eco, frozenset()) & {*one.imports, *one.packages}}
        self.assertEqual(ours, set(READ_BY_US))


class CallTest(unittest.TestCase):
    """How Noir is started."""

    def started(self, **result: object) -> tuple[ProgramRead, mock.Mock]:
        with mock.patch.dict(os.environ, NOIR_AI_KEY="k", NOIR_HOME="/mine", HTTPS_PROXY="p"), \
                mock.patch.object(noir.subprocess, "run", **result) as ran:
            return Noir("/full/noir", "1.6.0").read("api", FILES), ran

    def test_without_ai_or_requests_and_without_the_settings_of_the_user(self) -> None:
        laid: dict[str, str] = {}

        def ran(command: list[str], cwd: str, **_: object) -> subprocess.CompletedProcess[str]:
            laid.update({p.relative_to(cwd).as_posix(): p.read_text(encoding="utf-8") for p in Path(cwd).rglob("*") if p.is_file()})
            return subprocess.CompletedProcess(command, 0, SHOP, "")

        found, run_ = self.started(side_effect=ran)
        command, given = run_.call_args.args[0], run_.call_args.kwargs
        self.assertEqual(command[:6], ["/full/noir", "scan", "source", "-f", "json", "--strict"])
        self.assertEqual(command[-2:], ["--exclude-techs", ",".join(LEFT_TO_US)])
        self.assertFalse([word for word in command if word.startswith(("--ai", "--probe", "--export", "-u", "--url"))])
        self.assertNotIn("shell", given)
        self.assertEqual({given["env"][name] for name in ("NOIR_HOME", "HOME", "USERPROFILE")}, {given["cwd"]})
        self.assertFalse({"NOIR_AI_KEY", "HTTPS_PROXY"} & set(given["env"]))
        self.assertEqual(laid, {f"source/{name}": text for name, text in FILES.items()})
        self.assertFalse(Path(given["cwd"]).exists())
        self.assertEqual((len(found.routes), found.file, found.problem), (3, "cmd/main.go", ""))

    def test_a_program_that_does_not_answer_is_a_problem(self) -> None:
        for error in (subprocess.TimeoutExpired("noir", 1), OSError(2, "gone")):
            with self.subTest(error):
                found, _ = self.started(side_effect=error)
                self.assertTrue(found.problem)
                self.assertEqual((found.routes, found.file), ([], "cmd/main.go"))

    def test_a_file_outside_of_the_folder_is_not_written(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder, "in")
            root.mkdir()
            self.assertEqual(noir._lay_out({"../out.go": "", "a/b.go": "x"}, root), ["../out.go"])
            self.assertEqual(sorted(p.name for p in Path(folder).rglob("*.go")), ["b.go"])

    def test_it_is_off_without_the_program_and_by_the_setting(self) -> None:
        with mock.patch.object(noir, "on_path", return_value=None), mock.patch.dict(os.environ, GUNGYE_WIKI_NOIR=""):
            self.assertIsNone(find_noir())
        with mock.patch.object(noir, "on_path", return_value="/full/noir"), mock.patch.dict(os.environ, GUNGYE_WIKI_NOIR="off"):
            self.assertIsNone(find_noir())
        for said, there in (("1.6.0\n", True), ("nargo version = 1.0\n", False), ("", False)):
            with self.subTest(said), mock.patch.object(noir, "on_path", return_value="/full/noir"), mock.patch.dict(os.environ, GUNGYE_WIKI_NOIR=""), \
                    mock.patch.object(noir.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, said, "")):
                self.assertEqual(find_noir() is not None, there)


class MapTest(unittest.TestCase):
    CONFIG = MapConfig(sources={"web": SourceConfig(bindings={"/": Binding("api", "")})})

    def drawn(self, program: Noir | None, api: dict[str, str] | None = None, before: dict[str, list[Route]] | None = None):
        top = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, files in {"web": {"a.ts": "export function load() { return fetch('/api/orders'); }\n"}, "api": api or FILES}.items():
            for path, text in files.items():
                (top / name / path).parent.mkdir(parents=True, exist_ok=True)
                (top / name / path).write_text(text, encoding="utf-8")
        self.readers = (TsCallReader(), ExpressRouteReader())
        return build_route_map([(n, str(top / n)) for n in ("web", "api")], LocalSourceTree(), self.readers, self.CONFIG,
                               program=program, before=before)

    def rows(self, found):
        sources = {n: (Source(name=n, kind="code", location=f"/{n}"), "c" * 40) for n in ("web", "api")}
        plan = MapPlan(sources, self.CONFIG, frozenset({("web", "/")}), {})
        return translate(found, plan, self.readers, {"web": "test"}).map

    def test_a_request_reaches_an_api_that_no_reader_reads(self) -> None:
        found = self.drawn(Recorded())
        self.assertEqual([(x.call.file, x.route.file, x.route.line) for x in found.links], [("a.ts", "cmd/main.go", 8)])
        rows = self.rows(found)
        self.assertEqual([(x.template, x.exact) for x in rows.links], [("/api/orders", False)])  # also with a reviewed binding
        self.assertEqual({(r.exact, r.read_by) for r in rows.routes}, {(False, "OWASP Noir 1.6.0")})
        self.assertIn(("path-not-literal", "/users", "OWASP Noir 1.6.0"), [(g.reason, g.key.path, g.tool) for g in rows.gaps])
        index = next(i for i in rows.indexes if i.source == "api")
        self.assertEqual((index.coverage["routes"], index.methods["routes"], index.analyzers["noir"]), ("partial", "none", "1.6.0"))

    def test_nothing_changes_without_it(self) -> None:
        found = self.drawn(None)
        self.assertEqual((found.routes, found.programs, found.links), ([], {}, []))
        text = json.dumps(draw.as_data(found, {})) + draw.as_text(found, {})
        self.assertNotIn("read_by", text)
        self.assertNotIn("Noir", text)

    def test_a_failure_is_a_gap_and_never_no_api(self) -> None:
        found = self.drawn(Recorded(BROKEN, 2))
        self.assertIn(("program", "parse-error", "OWASP Noir 1.6.0"), [(g.kind, g.reason, g.raw) for g in self.rows(found).gaps])
        said = "\n".join(draw.program_lines(found))
        self.assertIn("could not read all of it: skipped 1 file", said)
        self.assertIn("does not show that there is none", said)

    def test_what_it_found_before_stays_until_it_runs_whole(self) -> None:
        old = Route("api", "cmd/main.go", 8, "GET", ("api", "orders"), "", read_by="OWASP Noir 1.6.0", left=True)
        gone = Route("api", "cmd/main.go", 9, "GET", ("old",), "", read_by="OWASP Noir 1.6.0", left=True)
        for program, paths, links in ((None, ["/api/orders", "/old"], 1), (Recorded(BROKEN, 2), ["/api/orders", "/old"], 1),
                                      (Recorded(report(endpoint("GET", "/new", 8))), ["/new"], 0)):
            with self.subTest(paths):
                found = self.drawn(program, before={"api": [old, gone]})
                self.assertEqual([show_path(r.path) for r in found.routes], paths)
                self.assertEqual(len(found.links), links)
                rows = self.rows(found)
                self.assertEqual(dict(rows.left), {"api": None} if links else {})
                self.assertEqual((len(rows.routes), len(rows.links)), (0, 1) if links else (1, 0))
                said = "\n".join(draw.program_lines(found))
                self.assertEqual(said.count("2 APIs that it found before were not looked at again"), 1 if links else 0)

    def test_the_same_api_never_stands_twice(self) -> None:
        server = "import express from 'express';\nconst app = express();\napp.get('/api/orders', (q, r) => r.end());\n"
        said = report(endpoint("GET", "/api/orders", 8), endpoint("GET", "/other", 3, None, "server.ts", "js_http"), endpoint("GET", "/new", 9))
        found = self.drawn(Recorded(said), {**FILES, "server.ts": server})
        self.assertEqual([(show_path(r.path), r.file, r.read_by) for r in found.routes],
                         [("/api/orders", "server.ts", ""), ("/new", "cmd/main.go", "OWASP Noir 1.6.0")])
        self.assertEqual(found.programs["api"].known, 2)


class ShownTest(unittest.TestCase):
    def test_the_row_says_who_read_it_and_what_that_is_worth(self) -> None:
        row = {"type": "route", "origin": "extract", "summary": route_summary("GET /a", "a.go", read_by="OWASP Noir 1.6.0")}
        self.assertIn("[read by OWASP Noir 1.6.0: the server may never register it, and a prefix", marks_of(row))
        for other in ({"summary": route_summary("GET /a", "a.go", "dev")}, {"origin": "human"}, {"type": "function"}):
            self.assertEqual(marks_of({**row, **other}), "")


class StoredTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(self.top / "c"), GUNGYE_WIKI_CACHE_DIR=str(self.top / "k")))
        self.kb, api = self.top / "kb", self.top / "api"
        shutil.copytree(ROOT / "packs/code-repo", self.top / "pack")
        self.run_it(init, "--pack", str(self.top / "pack"))
        api.mkdir()
        git(api, "init", "-b", "main")
        commit(api, FILES)
        self.run_it(add_source, "api", str(api), "--kind", "code", "--branch", "main")
        self.run_it(fetch)

    def run_it(self, command, *args: str) -> str:
        done = run(command, *args, "--kb", str(self.kb))
        out = "".join(map(str, done[1:]))
        self.assertEqual(done[0], 0, out)
        return out

    def drawn(self, program: Noir | None) -> str:
        with mock.patch.object(draw, "find_noir", return_value=program):
            return self.run_it(draw, "--servers", "off")

    def test_the_row_says_who_read_it_and_is_not_confirmed(self) -> None:
        self.assertIn("OWASP Noir 1.6.0 read api: 3 APIs, and 1 more whose address is open", self.drawn(Recorded()))
        ctx = load_kb_context(str(self.kb))
        with ctx.codec.look(str(ctx.dump_dir)) as look:
            rows = [n for n in look.everything().table("node") if n["type"] == "route"]
        self.assertEqual({(n["origin"], n["confidence"]) for n in rows}, {("extract", "heuristic")})
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertIn(" (read by OWASP Noir 1.6.0)", row["summary"])

    def test_a_list_of_routes_shows_it(self) -> None:
        self.drawn(Recorded())
        self.run_it(build)
        self.assertRegex(self.run_it(query, "--type", "route"), r"\[heuristic.*GET /api/orders.*read by OWASP Noir 1\.6\.0: the server may never register it")

    def rows(self) -> dict[str, list[dict[str, object]]]:
        ctx = load_kb_context(str(self.kb))
        with ctx.codec.look(str(ctx.dump_dir)) as look:
            rows = look.everything()
        return {name: [r for r in rows.table(name) if r.get("type") != "source_index"] for name in ("node", "edge", "evidence")}

    def names(self) -> list[str]:
        return sorted(str(n["label"]) for n in self.rows()["node"] if n["type"] == "route")

    def test_without_noir_what_it_found_stays_as_it_is(self) -> None:
        self.drawn(Recorded())
        before = self.rows()
        out = self.drawn(None)
        self.assertEqual(out.count("NOTE map api: OWASP Noir did not run this time: 3 APIs that it found before were not looked at again; "
                                   "their stored rows were left as they are"), 1)
        self.assertEqual(self.rows(), before)

    def test_what_noir_no_longer_lists_leaves_only_after_a_whole_run(self) -> None:
        self.drawn(Recorded())
        commit(self.top / "api", {"other.go": "package main\n"})  # a source that is as it was is not read again
        self.run_it(fetch)
        self.assertIn("did not read all of it this time", self.drawn(Recorded(BROKEN, 2)))
        self.assertEqual(self.names(), ["ANY /any", "GET /api/orders", "POST /api/orders/{}/lines"])
        self.drawn(Recorded(report(endpoint("GET", "/api/orders", 8))))
        self.assertEqual(self.names(), ["GET /api/orders"])

    def test_an_api_goes_with_its_file(self) -> None:
        self.drawn(Recorded())
        (self.top / "api/cmd/main.go").unlink()
        commit(self.top / "api", {"other.go": "package main\n"})
        self.run_it(fetch)
        self.drawn(None)
        self.assertEqual(self.names(), [])


@unittest.skipUnless(on_path("noir"), "OWASP Noir is not installed")
class RealTest(unittest.TestCase):
    def test_the_program_itself(self) -> None:
        with mock.patch.dict(os.environ, GUNGYE_WIKI_NOIR=""):
            program = find_noir()
        assert program is not None
        found = program.read("api", FILES)
        self.assertEqual(found.problem, "")
        self.assertIn(("GET", "/api/orders", 8, "listOrders"), [(r.verb, show_path(r.path), r.line, r.handler) for r in found.routes])
        self.assertNotIn("/users", [show_path(r.path) for r in found.routes])


if __name__ == "__main__":
    unittest.main()

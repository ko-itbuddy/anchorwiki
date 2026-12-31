"""The route map on small invented repositories: exact links and reason codes."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own
from tests import in_program  # noqa: E402
from hosted import HOST, use_host  # noqa: E402

from gungye_wiki.adapters.route_map.laravel_routes import LaravelRouteReader  # noqa: E402
from gungye_wiki.adapters.route_map.source_tree import LocalSourceTree  # noqa: E402
from gungye_wiki.adapters.route_map.spring_routes import SpringRouteReader  # noqa: E402
from gungye_wiki.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from gungye_wiki.domain.route_map import (  # noqa: E402
    Binding,
    Call,
    MapConfig,
    Route,
    SourceConfig,
    join,
    show_path,
)

FIXTURES = ROOT / "tests" / "fixtures" / "route_map"
HAS_PARSERS = all(importlib.util.find_spec(m) for m in ("tree_sitter_typescript", "yaml"))
NEEDS_PARSERS = unittest.skipUnless(HAS_PARSERS, "parsers missing: uv run --extra map")


def calls_of(files: dict[str, str]) -> tuple[set[tuple[str, str, str]], set[str]]:
    """({(base, verb, path)}, gap reasons) of invented client files."""
    read = TsCallReader().read("web", files, MapConfig())
    return {(c.base, c.verb, show_path(c.path)) for c in read.calls}, {g.reason for g in read.gaps}


def routes_of(reader, files: dict[str, str]) -> tuple[set[str], set[str]]:
    read = reader.read("api", files, MapConfig())
    return {f"{r.verb} {show_path(r.path)} {r.handler}" for r in read.routes}, {g.reason for g in read.gaps}


def write(folder: Path, files: dict[str, str]) -> Path:
    for name, content in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(content, encoding="utf-8", newline="\n")
    return folder


def run_map(*args: str) -> subprocess.CompletedProcess[str]:
    """The preview by parsing; what the servers change is tested in test_map_kb and test_lsp."""
    return in_program.start("map", ["--servers=off", *args])


class TestLocalSourceTree(unittest.TestCase):
    def test_symlink_root_is_skipped_before_walk(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        target = write(root / "outside", {"app.ts": "const value = 1;"})
        link = root / "linked-root"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"symlinks unavailable: {error}")
        with patch("gungye_wiki.adapters.route_map.source_tree.os.walk") as walk:
            loaded = LocalSourceTree().load("test", str(link), (TsCallReader(),))
        walk.assert_not_called()
        self.assertEqual(loaded.files, {})
        self.assertEqual([(item.file, item.reason) for item in loaded.unread], [(".", "symlink")])


class TestJoin(unittest.TestCase):
    ROUTES = [
        Route("shop", "r.php", 1, "GET", ("api", "items", "feed"), "Feed.index", ordered=True),
        Route("shop", "r.php", 2, "GET", ("api", "items", "{}"), "Item.show", ordered=True),
        Route("other", "o.java", 3, "GET", ("items", "{}"), "Other.show"),
    ]

    def joined(self, call: Call, config: MapConfig) -> tuple[list[str], list[str]]:
        links, gaps, _ = join([call], self.ROUTES, config)
        return [x.route.handler for x in links], [g.reason for g in gaps]

    def test_never_links_without_a_binding(self) -> None:
        call = Call("web", "a.ts", 1, "GET", ("items", "{}"), "API_URL")
        links, gaps, _ = join([call], self.ROUTES, MapConfig())
        self.assertEqual((links, gaps[0].reason), ([], "unbound_base"))
        self.assertIn('"API_URL"', gaps[0].detail)
        self.assertEqual(gaps[0].candidates, ("shop:r.php:2", "other:o.java:3"))

    def test_bound_server_and_exact_path(self) -> None:
        config = MapConfig(sources={"web": SourceConfig({"API_URL": Binding("shop", "/api")})})
        feed = Call("web", "a.ts", 1, "GET", ("items", "feed"), "API_URL")
        self.assertEqual(self.joined(feed, config), (["Feed.index"], []))
        one = Call("web", "a.ts", 2, "GET", ("items", "{}"), "API_URL")
        self.assertEqual(self.joined(one, config), (["Item.show"], []))

    def test_parameter_route_declared_first_is_ambiguous(self) -> None:
        routes = [
            Route("shop", "r.php", 1, "GET", ("items", "{}"), "Item.show", ordered=True),
            Route("shop", "r.php", 2, "GET", ("items", "feed"), "Feed.index", ordered=True),
        ]
        config = MapConfig({"/": Binding("shop")})
        links, gaps, _ = join([Call("web", "a.ts", 1, "GET", ("items", "feed"))], routes, config)
        self.assertEqual((links, gaps[0].reason), ([], "ambiguous_route"))


@NEEDS_PARSERS
class TestFixtureMap(unittest.TestCase):
    data: dict

    @classmethod
    def setUpClass(cls) -> None:
        # A copy: inside this repository the fixtures would be read from origin.
        cls.folder = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        shutil.copytree(FIXTURES, cls.folder, dirs_exist_ok=True)
        sources = [f"--source={name}={cls.folder / name}" for name in ("web", "orders", "catalog")]
        done = run_map(*sources, f"--config={cls.folder / 'map.toml'}", "--json")
        assert done.returncode == 0, done.stderr
        cls.data = json.loads(done.stdout)

    def test_links_are_exactly_these(self) -> None:
        links = {
            (c["line"], c["verb"], r["handler"])
            for c, r in ((x["call"], x["route"]) for x in self.data["links"])
        }
        self.assertEqual(
            links,
            {
                (4, "GET", "ItemController.index"), (8, "PATCH", "ItemController.update"),
                (9, "POST", "TagController.store"), (12, "GET", "ReviewController.show"),
                (8, "GET", "OrderController.list"), (9, "GET", "OrderController.show"),
                (10, "POST", "OrderController.create"), (11, "DELETE", "OrderController.cancel"),
                (16, "POST", "OrderController.search"), (18, "GET", "HealthController.health"),
            },
        )

    def test_gaps_carry_reason_codes(self) -> None:
        gaps = {(g["side"], g["line"], g["reason"]) for g in self.data["gaps"]}
        self.assertEqual(
            gaps,
            {
                ("call", 12, "partial_segment"), ("call", 13, "non_literal_path"),
                ("call", 14, "non_literal_path"), ("call", 15, "unbound_base"),
                ("call", 17, "dynamic_verb"), ("call", 19, "no_route"),
                ("call", 20, "verb_mismatch"), ("route", 28, "constant_reference"),
                ("route", 21, "dynamic_registration"), ("route", 24, "non_literal_path"),
            },
        )

    def test_coverage(self) -> None:
        coverage = self.data["coverage"]
        self.assertEqual(
            coverage["scanned"],
            {"web": {"typescript": 3}, "orders": {"java": 2}, "catalog": {"php": 3}},
        )
        self.assertIn({"repo": "catalog", "file": "README.md", "reason": "no_reader", "span": [0, 0]}, coverage["not_read"])
        self.assertEqual({s["status"] for s in coverage["sites"]}, {"ok"})


@NEEDS_PARSERS
class TestClientReaders(unittest.TestCase):
    def test_angular_service_with_interceptor_and_fields(self) -> None:
        files = {
            "src/app.config.ts": "import { prefix } from './prefix';\n"
                                 "export const c = [withInterceptors([prefix])];",
            "src/prefix.ts": "export const prefix: HttpInterceptorFn = (req, next) =>\n"
                             "  next(req.clone({ url: `${environment.api}${req.url}` }));",
            "src/bells.service.ts": """
                import { HttpClient } from '@angular/common/http';
                export class Bells {
                  private url = '/bells';
                  constructor(private http: HttpClient) {}
                  one(id) { return this.http.get<Bell>(this.url + '/' + id); }
                  async ring(id) { await this.http.post<Bell>(`/bells/${id}/ring`, {}).toPromise(); }
                  find(name) { let u = this.url; if (name) { u += '?q=' + name; } return this.http.get(u); }
                  feed(mine) { return this.http.get('/bells' + (mine ? '/mine' : '')); }
                }""",
        }
        calls, gaps = calls_of(files)
        base = "environment.api"
        self.assertEqual(calls, {(base, "GET", "/bells/{}"), (base, "POST", "/bells/{}/ring"), (base, "GET", "/bells")})
        self.assertEqual(gaps, {"url_dynamic"})

    def test_react_axios_instance_wrapper_hooks_and_swr(self) -> None:
        files = {
            "src/api/client.js": """
                import axios from 'axios';
                const http = axios.create({ baseURL: process.env.REACT_APP_API });
                export function request(path, options) { return http.request({ url: path, ...options }); }
                export const lanterns = {
                  list: () => request('/lanterns'),
                  light: id => request(`/lanterns/${id}/light`, { method: 'post' }),
                };""",
            "src/hooks/useLantern.tsx": """
                import useSWR from 'swr';
                import { request } from '@/api/client';
                const load = url => fetch(url).then(r => r.json());
                export function useLantern(id: string) {
                  useQuery({ queryFn: () => request(`/lanterns/${id}`, { method: 'delete' }) });
                  return useSWR('/session', load);
                }""",
        }
        calls, gaps = calls_of(files)
        base = "process.env.REACT_APP_API"
        self.assertEqual(gaps, set())
        self.assertEqual(
            calls,
            {
                (base, "GET", "/lanterns"), (base, "POST", "/lanterns/{}/light"),
                (base, "DELETE", "/lanterns/{}"), ("/", "GET", "/session"),
            },
        )

    def test_vue_fetch_wrapper_and_module_level_call(self) -> None:
        files = {
            "src/config.js": "export const HOST = import.meta.env.VITE_HOST || 'https://api.example.test';",
            "src/send.js": """
                import { HOST } from '@/config';
                function send(method, path) { return fetch(`${HOST}/${path}`, { method }); }
                export default {
                  get(resource, id = '') { return send('GET', id ? `${resource}/${id}` : resource); },
                };""",
            "src/views/Kites.vue": """<template><a>fetch('/no')</a></template>
                <script setup>
                import api from '../send';
                import gone from './missing';
                fetch('/ping');
                const fly = id => { api.get('kites'); api.get('kites', `${id}/tail`); api.get('kites', id); };
                </script>""",
        }
        read = TsCallReader().read("web", files, MapConfig())
        base = "import.meta.env.VITE_HOST"
        self.assertEqual(
            {(c.base, show_path(c.path), c.line, c.function) for c in read.calls},
            {(base, "/kites", 6, "fly"), (base, "/kites/{}/tail", 6, "fly"), ("/", "/ping", 5, "")},
        )
        self.assertEqual(
            {(g.side, g.reason, g.line) for g in read.gaps},
            {("call", "url_dynamic", 6), ("import", "unresolved_import", 4)},
        )

    def test_superagent_object_and_literal_base(self) -> None:
        files = {"agent.js": """
            import make from 'superagent-promise';
            import raw from 'superagent';
            const agent = make(raw, Promise);
            const ROOT = 'https://api.example.test/v2';
            const send = { del: url => agent.del(`${ROOT}${url}`) };
            export const Drums = { drop: id => send.del(`/drums/${id}`) };"""}
        self.assertEqual(calls_of(files), ({("https://api.example.test/v2", "DELETE", "/drums/{}")}, set()))

    def test_what_stays_a_gap(self) -> None:
        text = (
            "http.get('/unknown/client'); fetch(url); fetch(`${API}/${kind}`); fetch('/a/' + pick());\n"
            "fetch('relative'); fetch('/b', options); const s = \"fetch('/in/a/string')\";\n"
        )
        calls, gaps = calls_of({"a.js": text})
        self.assertEqual(calls, set())
        self.assertEqual(
            gaps, {"unknown_client", "non_literal_path", "relative_path", "dynamic_verb"})


@NEEDS_PARSERS
class TestServerReaders(unittest.TestCase):
    def test_laravel_prefix_from_provider_and_bootstrap(self) -> None:
        provider = """<?php
            class RouteServiceProvider { function map() {
                Route::prefix('api/v2')->middleware('api')->group(base_path('routes/api.php'));
            } }"""
        api = "<?php Route::get('kites/{kite?}', 'KiteController@show'); Artisan::command('x')->describe('y');"
        found = routes_of(LaravelRouteReader(), {"app/Providers/RouteServiceProvider.php": provider,
                                                 "routes/api.php": api})
        self.assertEqual(found, ({"GET /api/v2/kites KiteController.show",
                                  "GET /api/v2/kites/{} KiteController.show"}, set()))
        bootstrap = """<?php return Application::configure()->withRouting(
            api: __DIR__.'/../routes/api.php', apiPrefix: 'svc')->create();"""
        found = routes_of(LaravelRouteReader(), {"bootstrap/app.php": bootstrap, "routes/api.php": api})
        self.assertIn("GET /svc/kites KiteController.show", found[0])
        found = routes_of(LaravelRouteReader(), {"routes/api.php": api})
        self.assertEqual(found, (set(), {"unmapped_route_prefix"}))

    def test_the_line_that_sets_a_prefix(self) -> None:
        def prefixes(reader, files: dict[str, str]) -> list[tuple[str, str, int]]:
            return [(p.path, p.file, p.line) for p in reader.read("s", files, MapConfig()).prefixes]

        api = "<?php Route::get('kites', 'KiteController@show');"
        provider = "<?php\nclass P { function map() {\n Route::prefix('api/v2')\n  ->middleware('api')\n" \
                   "  ->group(base_path('routes/api.php'));\n Route::middleware('web')->group(base_path('routes/web.php'));\n} }"
        self.assertEqual(prefixes(LaravelRouteReader(), {
            "app/Providers/RouteServiceProvider.php": provider, "routes/api.php": api, "routes/web.php": api,
        }), [("/api/v2", "app/Providers/RouteServiceProvider.php", 3)])
        bootstrap = "<?php\nreturn Application::configure()->withRouting(\n api: __DIR__.'/../routes/api.php',\n apiPrefix: 'svc',\n)->create();"
        self.assertEqual(prefixes(LaravelRouteReader(), {"bootstrap/app.php": bootstrap, "routes/api.php": api}),
                         [("/svc", "bootstrap/app.php", 4)])
        yaml = "server:\n  servlet:\n    context-path: /tower\nspring:\n  mvc:\n    servlet:\n      path: /in\n"
        name = "src/main/resources/application.yml"
        self.assertEqual(prefixes(SpringRouteReader(), {name: yaml}), [("/tower", name, 3), ("/in", name, 7)])

    def test_spring_generated_interface_and_context_path(self) -> None:
        files = {
            "pom.xml": "<plugin><artifactId>openapi-generator-maven-plugin</artifactId><configuration>"
                       "<inputSpec>${project.basedir}/src/main/resources/openapi.yml</inputSpec>"
                       "<generatorName>spring</generatorName><useTags>true</useTags></configuration></plugin>",
            "src/main/resources/application.properties": "server.servlet.context-path=/tower\n",
            "src/main/resources/openapi.yml": "openapi: 3.0.1\npaths:\n  /bells/{id}:\n    get:\n"
                                              "      tags:\n        - bells\n      operationId: getBell\n"
                                              "  /gongs:\n    get:\n      tags: [bells]\n"
                                              "      operationId: listGongs\n",
            "src/main/java/demo/BellController.java": """
                @RestController
                @RequestMapping("api")
                class BellController implements BellsApi {
                  @Override public Bell getBell(Integer id) { return null; }
                }""",
        }
        self.assertEqual(
            routes_of(SpringRouteReader(), files),
            ({"GET /tower/api/bells/{} BellController.getBell"}, {"handler_unresolved"}),
        )

    def test_what_a_build_script_says_of_its_spec(self) -> None:
        api = "openapi: 3.0.1\npaths:\n  /gongs:\n    get:\n      operationId: listGongs\n"
        controller = '@RestController @RequestMapping("/") class GongsController implements GongsApi { public void listGongs() {} }'
        scripts = {
            "assigned": 'openApiGenerate { generatorName = "spring"\n // inputSpec = "old.yml"\n'
                        ' inputSpec = "$projectDir/api.yml" }',
            "set": 'openApiGenerate { generatorName.set("spring"); /* inputSpec.set("old.yml") */\n'
                   ' inputSpec.set(file("api.yml")) }',
        }
        for case, script in scripts.items():
            found = routes_of(SpringRouteReader(), {"build.gradle": script, "api.yml": api, "GongsController.java": controller})
            self.assertEqual(found, ({"GET /gongs GongsController.listGongs"}, set()), case)
        broken = {"pom.xml": "<plugin>openapi spring <inputSpec>api.yml", "api.yml": api}
        self.assertEqual([u.file for u in SpringRouteReader().read("s", broken, MapConfig()).unread], ["pom.xml"])

    def test_a_mapping_is_counted_where_it_is_code(self) -> None:
        source = 'class K {\n // @GetMapping("/a")\n String help = "@PostMapping";\n' \
                 ' @org.springframework.web.bind.annotation.GetMapping("/{id:[0-9]{2}}") void get() {}\n}'
        self.assertEqual(SpringRouteReader().count_sites({"K.java": source}), 1)

    def test_line_ranges_of_calls_routes_and_handlers(self) -> None:
        files = {"a.ts": "const o = { q: fetch('/top') };\nclass Kites {\n  load = async () => {\n"
                         "    [1].map(n =>\n      fetch('/kites', {\n        method: 'POST',\n      }));\n  };\n"
                         "  one(u) { return fetch(u); }\n}\n"}
        read = TsCallReader().read("web", files, MapConfig())
        self.assertEqual(
            {(show_path(c.path), c.function, c.line, c.line_end, c.function_lines) for c in read.calls},
            {("/top", "", 1, 1, (0, 0)), ("/kites", "Kites.load", 5, 7, (3, 8))},
        )
        self.assertEqual([(g.function, g.line_end, g.function_lines) for g in read.gaps], [("Kites.one", 9, (9, 9))])

        java = "@RestController\nclass Kites {\n  @GetMapping(\n    \"/kites\")\n  Kite all() {\n    return null;\n  }\n}\n"
        route = SpringRouteReader().read("api", {"src/main/java/Kites.java": java}, MapConfig()).routes[0]
        self.assertEqual((route.line, route.lines), (5, (3, 5)))
        self.assertEqual((route.handler_file, route.handler_lines), ("src/main/java/Kites.java", (3, 7)))

    def test_laravel_handler_is_found_only_through_its_import(self) -> None:
        controller = "<?php\nnamespace App\\Http\\Controllers;\nclass KiteController {\n  function show() {}\n}\n"
        routes = ("<?php\nuse App\\Http\\Controllers\\KiteController;\n"
                  "Route::get('a', [KiteController::class, 'show']);\n"
                  "Route::controller(KiteController::class)->group(function () { Route::get('b', 'show'); });\n"
                  "Route::get('c', [\\App\\Http\\Controllers\\KiteController::class, 'show']);\n"
                  "Route::get('d', [KiteController::class, 'inherited']);\n"
                  "Route::get('e', 'KiteController@show');\n"
                  "Route::get('f', [Other\\KiteController::class, 'show']);\n")
        path = "app/Http/Controllers/KiteController.php"
        read = LaravelRouteReader().read("api", {"routes/web.php": routes, path: controller}, MapConfig())
        at = {show_path(r.path): (r.handler_file, r.handler_lines) for r in read.routes}
        found, unknown = (path, (4, 4)), ("", (0, 0))
        self.assertEqual(at, {"/a": found, "/b": found, "/c": found, "/d": unknown, "/e": unknown, "/f": unknown})


@NEEDS_PARSERS
class TestCommand(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def git(self, cwd: Path, *args: str) -> None:
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.test",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.test")
        subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)

    def test_source_with_origin_is_read_from_the_pushed_state(self) -> None:
        use_host(self, self.folder)
        origin, work = self.folder / "origin.git", self.folder / "work"
        self.git(self.folder, "init", "--quiet", "--bare", "-b", "main", str(origin))
        self.git(self.folder, "clone", "--quiet", f"{HOST}origin.git", str(work))
        write(work, {"a.ts": "fetch('/pushed');"})
        self.git(work, "add", ".")
        self.git(work, "commit", "--quiet", "-m", "one")
        self.git(work, "push", "--quiet", "origin", "HEAD:main")
        write(work, {"a.ts": "fetch('/only/local');"})
        done = run_map(f"--source=web={work}", "--json")
        self.assertEqual(done.returncode, 0, done.stderr)
        data = json.loads(done.stdout)
        self.assertEqual([g["path"] for g in data["gaps"]], ["/pushed"])
        self.assertIn("web", data["coverage"]["read_at_origin_commit"])
        origin.rename(self.folder / "moved.git")  # not deleted: Windows refuses to delete git's read-only files
        self.assertEqual(run_map(f"--source=web={work}").returncode, 4)

    def test_sites_without_any_fact_fail(self) -> None:
        for text, code in (("api.get(1);\n", 1), ("// api.get(1)\n", 0)):  # a comment calls nothing
            with self.subTest(text=text):
                write(self.folder, {"a.ts": text})
                done = run_map(f"--source=web={self.folder}")
                self.assertEqual(done.returncode, code)
                self.assertEqual("FAIL map web" in done.stderr, bool(code))

    def test_bad_arguments_and_nothing_written(self) -> None:
        write(self.folder, {"a.ts": "fetch('/a');"})
        config = self.folder.parent / f"{self.folder.name}.toml"
        config.write_text('[bindings]\n"/" = { server = "nobody" }\n', encoding="utf-8")
        self.addCleanup(config.unlink)
        self.assertEqual(run_map(f"--source=web={self.folder}", f"--config={config}").returncode, 2)
        self.assertEqual(run_map("--source=web=/nonexistent-dir").returncode, 2)
        self.assertEqual(run_map(f"--source=web={self.folder}").returncode, 0)
        self.assertEqual([p.name for p in self.folder.iterdir()], ["a.ts"])


if __name__ == "__main__":
    unittest.main()

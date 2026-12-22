"""Calls inside one source: certain by parsing, more with a language server, never guessed."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.call_graph.reader import (  # noqa: E402
    AngularTemplateReader,
    JavaCallReader,
    PhpCallReader,
    PythonCallReader,
    TsFunctionCallReader,
)
from kagkit.adapters.lsp.pool import LocalServers  # noqa: E402
from kagkit.adapters.route_map.laravel_routes import LaravelRouteReader  # noqa: E402
from kagkit.domain.route_map import MapConfig  # noqa: E402
from kagkit.ports.lsp import Place, ServerFailed  # noqa: E402
from tests.test_lsp import HAS_PARSERS, NEEDS_JAVA, NEEDS_TS, _ready  # noqa: E402

JAVA = {
    "src/p/Repo.java": "package p;\ninterface Repo { void save(Item item); }\n",
    "src/p/SqlRepo.java": "package p;\nclass SqlRepo implements Repo { public void save(Item item) {} }\n",
    "src/p/Item.java": "package p;\nclass Item {}\n",
    "src/p/Other.java": "package p;\nclass Other { void save(Item item) {} void send() {} }\n",
    "src/p/Service.java":
        "package p;\nimport lib.Unknown;\nclass Service {\n  Repo repo;\n  Unknown unknown;\n"
        "  void run() {\n    check();\n    repo.save(new Item());\n    unknown.send();\n    unknown.get().save(null);\n  }\n"
        "  void check() {}\n}\n",
}
TS = {
    "tsconfig.json": '{"compilerOptions": {"paths": {"#lib/*": ["./lib/*"]}}}',
    "lib/api.ts": "export class Api { load() {} }\nexport function start() {}\nexport default function main() {}\n",
    "app.ts": "import first, { Api, start as go } from '#lib/api';\nimport { load } from 'elsewhere';\n"
              "export class App {\n  constructor(private api: Api, private other: any) {}\n"
              "  run(start: () => void) {\n    go();\n    first();\n    this.api.load();\n    start();\n"
              "    this.other.load();\n    load();\n    this.stop();\n  }\n  stop() {}\n}\n",
}
PHP = {
    "app/Base.php": "<?php\nnamespace App;\nabstract class Base { use Sends; function done() {} }\n",
    "app/Sends.php": "<?php\nnamespace App;\ntrait Sends { function send() {} }\n",
    "app/Other.php": "<?php\nnamespace App;\nclass Other { function send() {} function find() {} }\n",
    "app/Http/Controllers/Kites.php":
        "<?php\nnamespace App\\Http\\Controllers;\nuse App\\Base;\nclass Kites extends Base {\n"
        "  function show($x) {\n    $this->own();\n    $this->send();\n    $this->done();\n    $x->find();\n  }\n"
        "  function own() {}\n}\n",
    "routes/web.php":
        "<?php\nuse App\\Http\\Controllers\\Kites;\nuse Lib\\Gone;\nRoute::get('a', [Kites::class, 'show']);\n"
        "Route::get('b', [Kites::class, 'send']);\nRoute::get('c', [Gone::class, 'send']);\n",
}
ANGULAR = {
    "app/list.component.ts":
        "import { Component } from '@angular/core';\nimport { Router } from '@angular/router';\n"
        "import { Base } from './base';\n"
        "@Component({ selector: 'x-list', imports: [Gone], templateUrl: './list.component.html' })\n"
        "export default class ListComponent extends Base {\n  constructor(private router: Router) { super(); }\n"
        "  remove(id: number) {}\n  open() {}\n}\n",
    "app/base.ts": "export class Base { back() {} }\n",
    "app/list.component.html":
        "<!-- (click)=\"remove(1)\" -->\n<b (click)=\"remove(1)\">한글 {{ title() }}</b>\n"
        "<b (click)=\"back()\"></b>\n<x-y #open (done)=\"open()\"></x-y>\n",
    "app/inline.component.ts":
        "import { Component } from '@angular/core';\n@Component({ selector: 'x-in', template: `\n"
        "  <b (click)=\"go()\"></b>` })\nexport class InlineComponent { go() {} }\n",
}
PYTHON = {
    "pkg/__init__.py": "",
    "pkg/store.py": "class Store:\n    def save(self):\n        pass\n\n\ndef helper():\n    pass\n",
    "pkg/other.py": "class Other:\n    def save(self):\n        pass\n",
    "pkg/app.py": "from pkg.store import Store, helper as h\n\n\ndef run(unknown):\n    store = Store()\n    store.save()\n"
                  "    h()\n    unknown.save()\n",
}


def calls(facts, rel: str = "calls") -> dict[tuple[str, int], object]:
    """(file, line) -> target of the calls there; a call without one is left out."""
    return {(f.path, r.line): r.target for f in facts for r in f.refs if r.rel == rel and r.target is not None}


def reasons(facts) -> dict[int, str]:
    return {r.line: r.reason for f in facts for r in f.refs if r.target is None}


class Failing:
    """Servers whose server answers once and then stops."""

    def __init__(self) -> None:
        self.asked = self.finished = 0

    def open(self, source, language, files):
        return self

    def done(self, server) -> None:
        self.finished += 1

    def definition(self, file, row, column):
        self.asked += 1
        if self.asked > 1:
            raise ServerFailed("stopped")
        return [Place("src/p/Other.java", 1, 19, 23)]

    def implementations(self, file, row, column):
        return []


@unittest.skipUnless(HAS_PARSERS, "parsers missing")
class TestParsingOnly(unittest.TestCase):
    def test_only_what_the_text_itself_makes_certain(self) -> None:
        self.assertEqual(calls(JavaCallReader().read("s", JAVA)), {
            ("src/p/Service.java", 7): ("src/p/Service.java", "Service.check")})
        self.assertEqual(calls(PhpCallReader().read("s", PHP)), {
            ("app/Http/Controllers/Kites.php", 6): ("app/Http/Controllers/Kites.php", "Kites.own")})
        self.assertEqual(calls(TsFunctionCallReader().read("s", TS)), {("app.ts", 12): ("app.ts", "App.stop")})
        self.assertEqual(calls(AngularTemplateReader().read("s", ANGULAR)), {
            ("app/list.component.html", 2): ("app/list.component.ts", "ListComponent.remove"),
            ("app/inline.component.ts", 3): ("app/inline.component.ts", "InlineComponent.go")})
        self.assertEqual(calls(PythonCallReader().read("s", PYTHON)), {
            ("pkg/app.py", 5): ("pkg/store.py", "Store"), ("pkg/app.py", 7): ("pkg/store.py", "helper")})

    def test_an_inner_function_has_its_own_this(self) -> None:
        facts = TsFunctionCallReader().read("s", {"a.js": (
            "class A {\n  go() {}\n  run() {\n    list.each(function () { this.go(); });\n"
            "    list.each(() => this.go());\n  }\n}\n")})
        self.assertEqual(calls(facts), {("a.js", 5): ("a.js", "A.go")})

    def test_nothing_of_a_server_that_stops_is_kept(self) -> None:
        servers = Failing()
        self.assertEqual(calls(JavaCallReader(servers).read("s", JAVA)), calls(JavaCallReader().read("s", JAVA)))
        self.assertEqual((servers.asked, servers.finished), (2, 1))

    def test_bundles_and_broken_files_are_named_not_skipped_silently(self) -> None:
        facts = TsFunctionCallReader().read("s", {"a.js": "x();" * 2000, "b.js": "function (", "c.js": "function c() {}\n"})
        self.assertEqual([f.error for f in facts], ["generated_file", "parse_error: syntax error", ""])

    def test_laravel_controllers_written_as_text_need_a_known_namespace(self) -> None:
        def places(property_: str) -> list[str]:
            files = {
                "app/Providers/RouteServiceProvider.php":
                    f"<?php\nclass RouteServiceProvider {{\n  {property_}\n  function map() {{\n    Route::prefix('api')"
                    "->namespace($this->namespace)->group(base_path('routes/api.php'));\n  }\n}\n",
                "routes/api.php": "<?php\nRoute::group(['namespace' => 'V1'], function () {\n"
                                  "  Route::get('kites', 'KiteController@index');\n"
                                  "  Route::resource('tags', 'TagController', ['only' => ['show']]);\n});\n",
                "app/Http/Controllers/V1/KiteController.php":
                    "<?php\nnamespace App\\Http\\Controllers\\V1;\nclass KiteController { function index() {} }\n",
                "app/Http/Controllers/V1/TagController.php":
                    "<?php\nnamespace App\\Http\\Controllers\\V1;\nclass TagController { function show() {} }\n"}
            return [r.handler_file for r in LaravelRouteReader().read("s", files, MapConfig()).routes]

        folder = "app/Http/Controllers/V1/"
        self.assertEqual(places("protected $namespace = 'App\\Http\\Controllers';"),
                         [folder + "KiteController.php", folder + "TagController.php"])
        self.assertEqual(places("protected $namespace = SOME_NAME;"), ["", ""])


class RealServers(unittest.TestCase):
    def setUp(self) -> None:
        self.servers = LocalServers()
        self.addCleanup(self.servers.close)

    def used(self) -> None:
        self.assertEqual({(u.state, u.reason) for u in self.servers.uses()}, {("used", "")})


@NEEDS_JAVA
class TestJavaCalls(RealServers):
    def test_types_decide_and_an_unknown_type_stays_open(self) -> None:
        facts = JavaCallReader(self.servers).read("s", JAVA)
        found = calls(facts)
        self.used()
        self.assertEqual(found[("src/p/Service.java", 7)], ("src/p/Service.java", "Service.check"))
        self.assertIn(("src/p/Repo.java", "Repo.save"), {
            r.target for f in facts for r in f.refs if r.line == 8})
        self.assertNotIn(("src/p/Service.java", 9), found)
        self.assertNotIn(("src/p/Service.java", 10), found)
        self.assertEqual(calls(facts, "implements"), {("src/p/SqlRepo.java", 2): ("src/p/Repo.java", "Repo.save")})


@NEEDS_TS
class TestTypeScriptCalls(RealServers):
    def test_aliases_and_fields_but_no_look_alikes(self) -> None:
        facts = TsFunctionCallReader(self.servers).read("s", TS)
        self.used()
        self.assertEqual(calls(facts), {
            ("app.ts", 6): ("lib/api.ts", "start"), ("app.ts", 7): ("lib/api.ts", "main"),
            ("app.ts", 8): ("lib/api.ts", "Api.load"), ("app.ts", 12): ("app.ts", "App.stop")})
        self.assertEqual(set(reasons(facts)), {9, 10, 11})

    def test_the_same_files_share_one_server(self) -> None:
        for _ in range(2):
            TsFunctionCallReader(self.servers).read("s", TS)
        self.assertEqual(len(self.servers.uses()), 1)
        TsFunctionCallReader(self.servers).read("another", TS)
        self.assertEqual(len(self.servers.uses()), 2)
        self.assertEqual(len(self.servers._running), 1)


@unittest.skipUnless(_ready("angular"), "Angular language server or parsers missing")
class TestAngularTemplates(RealServers):
    def test_inherited_members_and_template_variables(self) -> None:
        facts = AngularTemplateReader(self.servers).read("s", ANGULAR)
        self.used()
        self.assertEqual(calls(facts), {
            ("app/list.component.html", 2): ("app/list.component.ts", "ListComponent.remove"),
            ("app/list.component.html", 3): ("app/base.ts", "Base.back"),
            ("app/inline.component.ts", 3): ("app/inline.component.ts", "InlineComponent.go")})


@unittest.skipUnless(_ready("php"), "PHP language server or parsers missing")
class TestPhpCalls(RealServers):
    def test_parents_and_traits_but_no_look_alikes(self) -> None:
        facts = PhpCallReader(self.servers).read("s", PHP)
        self.used()
        kites = "app/Http/Controllers/Kites.php"
        self.assertEqual(calls(facts), {
            (kites, 6): (kites, "Kites.own"), (kites, 7): ("app/Sends.php", "Sends.send"),
            (kites, 8): ("app/Base.php", "Base.done")})

    def test_a_route_leads_to_an_inherited_method(self) -> None:
        read = LaravelRouteReader(self.servers).read("s", PHP, MapConfig())
        self.used()
        self.assertEqual([r.handler_file for r in read.routes],
                         ["app/Http/Controllers/Kites.php", "app/Sends.php", ""])


@unittest.skipUnless(_ready("python"), "Python language server or parsers missing")
class TestPythonCalls(RealServers):
    def test_a_value_of_unknown_type_stays_open(self) -> None:
        found = calls(PythonCallReader(self.servers).read("s", PYTHON))
        self.used()
        self.assertEqual(found, {
            ("pkg/app.py", 5): ("pkg/store.py", "Store"), ("pkg/app.py", 6): ("pkg/store.py", "Store.save"),
            ("pkg/app.py", 7): ("pkg/store.py", "helper")})


if __name__ == "__main__":
    unittest.main()

import ast
import json
import unittest
from unittest.mock import patch

from kagkit.adapters.call_graph.overrides import concrete
from kagkit.adapters.call_graph.sites import parse_code, python_code
from kagkit.adapters.route_map.broker_configs import configured_messages, rabbit_bindings
from kagkit.adapters.route_map.copied_values import compare
from kagkit.adapters.route_map.middleware_chain import UNKNOWN, middleware
from kagkit.adapters.route_map import service_waits
from kagkit.adapters.route_map.service_waits import waits
from kagkit.adapters.route_map.syntax import walk
from kagkit.application.map_uc import RouteMap
from kagkit.domain.doc_fences import inspect
from kagkit.domain.renamed_drift import classify
from kagkit.domain.route_map import Call, Route
from scripts.map import _extras, as_data, as_text


class ExtraCodeRelationsTest(unittest.TestCase):
    def test_preview_includes_external_http_hosts_and_join_drift(self):
        found = RouteMap()
        calls = [Call("shop", "app.py", 3, "GET", (), base="https://example.invalid")]
        files = {"status.csv": "value\nopen\n", "seed.sql": "INSERT INTO status (value) VALUES ('closed');"}
        _extras(found, "shop", files, calls, ())
        external, = found.uses
        self.assertEqual((external.rel, external.type, external.name, external.attrs),
                         ("requests", "external_system", "example.invalid", {"kind": "http"}))
        self.assertEqual(json.loads(json.dumps(as_data(found, {})))["external_systems"][0]["name"], external.name)
        self.assertIn("shop:app.py:3 -> example.invalid", as_text(found, {}))
        self.assertEqual([(gap.reason, gap.rel) for gap in found.gaps], [("copied-values-drift", "joined")])

    def test_broker_requires_exact_destination_and_vhost(self):
        raw = {
            "exchanges": [{"name": "orders", "type": "direct", "vhost": "/"}],
            "queues": [{"name": "ready", "vhost": "/"}, {"name": "other", "vhost": "secondary"}],
            "bindings": [{"source": "orders", "destination": dest, "destination_type": "queue",
                          "vhost": "/", "routing_key": "created"} for dest in ("ready", "other", "read")],
        }
        self.assertEqual(len(rabbit_bindings(json.dumps(raw))), 1)
        data = '[[bindings]]\nrole = "publishes"\ntopic = "orders.created"\n'
        self.assertEqual(len(list(configured_messages("shop", {"kafka.toml": data, "unrelated.toml": data}))), 1)

    def test_middleware_names_local_dependency_and_marks_dynamic_target(self):
        code = ("from fastapi import Depends\n"
                "def check(): pass\n"
                "def read(user=Depends(check), other=Depends(choose())): pass\n")
        route = Route("sample", "http.py", 3, "GET", (), "read")
        routes, gaps = middleware([route], {"http.py": code})
        self.assertEqual([item.name for item in routes[0].before], ["check"])
        self.assertEqual([item.detail for item in gaps], [UNKNOWN])

    def test_only_related_values_are_compared(self):
        files = {"status.py": "from enum import Enum\nclass Status(Enum):\n    OPEN = 'open'\n",
                 "status.csv": "value\nopen\n", "seed.sql": "INSERT INTO status (value) VALUES ('closed');",
                 "other.csv": "value\nopen\n"}
        pairs = compare(files)
        self.assertEqual(sorted(same for _, _, same in pairs), [False, False, True])

    def test_middleware_names_spring_bean_and_laravel_class(self):
        java = ('import org.springframework.stereotype.Component;\n'
                'import org.springframework.security.access.prepost.PreAuthorize;\n'
                '@Component("auth") class Auth { boolean check() { return true; } }\n'
                'class Web { @PreAuthorize("@auth.check()") Object read() { return null; } }')
        php = ('<?php\nuse Illuminate\\Support\\Facades\\Route;\n'
               'class Auth {}\nRoute::get("/read", "read")->middleware(Auth::class);')
        routes = [Route("sample", path, 4, "GET", (), "read") for path in ("Web.java", "web.php")]
        resolved, gaps = middleware(routes, {"Web.java": java, "web.php": php})
        self.assertEqual([[item.name for item in route.before] for route in resolved], [["Auth.check"], ["Auth"]])
        self.assertEqual(gaps, [])

    def test_concrete_override_and_callbacks(self):
        files = {"api.py": "class Base:\n    def get(self, item): return item\n",
                 "app.py": ("from api import Base\nclass Shop(Base):\n    def get(self, item): return item\n"
                            "class Other:\n    def get(self, item): return item\n"
                            "list(map(transform, items))\n")}
        code = {path: python_code(text) for path, text in files.items()}
        self.assertEqual(len(concrete(files, code).get("app.py", [])), 1)
        self.assertIn("transform", {site.name for site in code["app.py"].sites})

    def test_wait_flags_fences_and_rename(self):
        code = "import asyncio\nasync def run():\n    await request()\n    asyncio.create_task(request())\n    request()\n"
        calls = [Call("shop", "app.py", line, "GET", ()) for line in (3, 4, 5)]
        self.assertEqual(list(waits(calls, {"app.py": code}).values()), [True, False, UNKNOWN])
        refs, opened = inspect("See `src/a.py:2` https://host/src/a.py:1 ../src/a.py:1\n~~~python\nfalse.py:2", {"src/a.py": 2})
        self.assertEqual([(item.path, item.line, item.document_line) for item in refs], [("src/a.py", 2, 1)])
        self.assertEqual(opened, 2)
        self.assertEqual(classify({"old.py": b"pass"}, {"new.py": b"pass"}), {"old.py": ("이름이 바뀜", "new.py")})
        self.assertEqual(classify({"old.py": b"pass"}, {"a.py": b"pass", "b.py": b"pass"}), {})

    def test_named_fastapi_dependencies_parse_once(self):
        code = ("import fastapi as fa\nimport fastapi\ndef check(): pass\n"
                "def read(user=fa.Depends(check), other=fastapi.Depends(choose())): pass\n"
                "def list_items(user=fastapi.Depends(check)): pass\n")
        routes = [Route("shop", "web.py", line, "GET", (), name)
                  for line, name in ((4, "read"), (5, "list_items"))]
        with patch("ast.parse", wraps=ast.parse) as parse:
            found, gaps = middleware(routes, {"web.py": code})
        self.assertEqual(parse.call_count, 1)
        self.assertEqual([[before.name for before in route.before] for route in found], [["check"], ["check"]])
        self.assertEqual([gap.detail for gap in gaps], [UNKNOWN])

    def test_waits_use_call_columns_and_parse_once(self):
        code = "import asyncio\nasync def run():\n    await request(); asyncio.create_task(request())\n"
        line = code.splitlines()[2]
        calls = [Call("shop", "web.py", 3, "GET", (), column=col)
                 for col in (line.index("request"), line.rindex("request"))]
        with patch("ast.parse", wraps=ast.parse) as parse:
            found = waits(calls, {"web.py": code})
        self.assertEqual(parse.call_count, 1)
        self.assertEqual(list(found.values()), [True, False])

    def test_typescript_waits_use_columns_on_the_same_line(self):
        code = 'async function f() { await fetch("/a"); void fetch("/b"); }'
        for ext in ("ts", "js", "tsx"):
            with self.subTest(extension=ext):
                path = f"web.{ext}"
                calls = [Call("shop", path, 1, "GET", (), column=col)
                         for col in (code.index("fetch"), code.rindex("fetch"))]
                self.assertEqual(list(waits(calls, {path: code}).values()), [True, False])

    def test_waits_use_method_columns_for_multiline_typescript_and_same_line_java(self):
        ts = 'async function f() { await client.get(\n    "/a"); void client.get("/b"); }'
        ts_calls = [
            Call("shop", "web.ts", 1, "GET", (), column=ts.index("get"), line_end=2),
            Call("shop", "web.ts", 2, "GET", (), column=ts.splitlines()[1].index("get")),
        ]
        self.assertEqual(list(waits(ts_calls, {"web.ts": ts}).values()), [True, False])
        java_line = 'client.getForObject("/a", String.class); other.toString();'
        java = ("import org.springframework.web.client.RestTemplate;\n"
                f"class Web {{ void f(RestTemplate client, Object other) {{\n{java_line}\n}} }}")
        java_calls = [Call("shop", "Web.java", 3, "GET", (), column=java_line.index(method))
                      for method in ("getForObject", "toString")]
        self.assertEqual(list(waits(java_calls, {"Web.java": java}).values()), [True, UNKNOWN])

    def test_waits_visit_typescript_and_java_trees_once_for_call_indexing(self):
        fixtures = (
            ("web.ts", "async function f() {", 'await fetch("/a");', "}"),
            ("Web.java", "import org.springframework.web.client.RestTemplate;\n"
                         "class Web { void f(RestTemplate client) {",
             'client.getForObject("/a", String.class);', "} }"),
        )
        for path, header, statement, tail in fixtures:
            with self.subTest(file=path):
                visits = []
                passes = []
                for size in (10, 20):
                    code = "\n".join([header, *([statement] * size), tail])
                    first = len(header.splitlines()) + 1
                    calls = [Call("shop", path, line, "GET", (), column=0 if path.endswith(".java") else 6)
                             for line in range(first, first + size)]
                    count = 0

                    def count_walk(root):
                        nonlocal count
                        for node in walk(root):
                            count += 1
                            yield node

                    with (patch.object(service_waits, "walk", side_effect=count_walk) as ts_walk,
                          patch.object(service_waits, "invocations", wraps=service_waits.invocations) as invocations,
                          patch("kagkit.adapters.route_map.java_code.walk", side_effect=count_walk)):
                        self.assertEqual(list(waits(calls, {path: code}).values()), [True] * size)
                    visits.append(count)
                    passes.append(ts_walk.call_count if path.endswith(".ts") else invocations.call_count)
                self.assertEqual(passes, [1, 1])
                self.assertGreater(visits[1], visits[0])
                self.assertLessEqual(visits[1], 2 * visits[0])

    def test_broker_vhosts_and_config_lines(self):
        raw = {
            "exchanges": [{"name": "orders", "type": "direct", "vhost": "staff"}],
            "queues": [{"name": "ready", "vhost": host} for host in ("staff", "/")],
            "bindings": [{"source": "orders", "destination": "ready", "destination_type": "queue",
                          "vhost": host, "routing_key": "created"} for host in ("staff", "/")],
        }
        self.assertEqual([(item.vhost, item.queue) for item in rabbit_bindings(json.dumps(raw))], [("staff", "ready")])
        entry = '[[bindings]]\nrole = "publishes"\ntopic = "orders.created"\n'
        found = configured_messages("shop", {"kafka.toml": entry + "\n" + entry})
        self.assertEqual([item.spot.line for item in found], [1, 5])

    def test_exported_typescript_classes_override(self):
        path = "api.ts"
        source = ("export class Base { get(item: string): string { return item; } }\n"
                  "export class Shop extends Base { get(item: string): string { return item; } }")
        self.assertEqual(len(concrete({path: source}, {path: parse_code(path, source, "typescript")})[path]), 1)

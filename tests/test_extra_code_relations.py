"""Check how code readers find additional relations and report gaps."""

import ast
import json
import sys
import unittest
from pathlib import Path
from textwrap import indent
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401

from gungye_wiki.adapters.call_graph.overrides import concrete
from gungye_wiki.adapters.call_graph.sites import parse_code, python_code
from gungye_wiki.adapters.route_map.broker_configs import configured_messages, rabbit_bindings
from gungye_wiki.adapters.route_map.copied_values import compare
from gungye_wiki.adapters.route_map.middleware_chain import UNKNOWN, middleware
from gungye_wiki.adapters.route_map import service_waits
from gungye_wiki.adapters.route_map.python_clients import PythonClientReader
from gungye_wiki.adapters.route_map.service_waits import waits
from gungye_wiki.adapters.route_map.spring_clients import SpringClientReader
from gungye_wiki.adapters.route_map.syntax import parse_loosely, walk
from gungye_wiki.adapters.route_map.ts_calls import TsCallReader
from gungye_wiki.application.map_uc import RouteMap
from gungye_wiki.domain.doc_fences import inspect
from gungye_wiki.domain.renamed_drift import classify
from gungye_wiki.domain.route_map import Call, MapConfig, Route
from scripts.map import _extras, as_data, as_text


class CountedJavaNode:
    def __init__(self, node, counts):
        self.node = node
        self.counts = counts

    def __eq__(self, other):
        return isinstance(other, CountedJavaNode) and self.node == other.node

    def __hash__(self):
        return hash(self.node)

    def __getattr__(self, name):
        value = getattr(self.node, name)
        if callable(value):
            return lambda *args: self._wrap(value(*args))
        return self._wrap(value)

    def _wrap(self, value):
        if isinstance(value, type(self.node)):
            self.counts["nodes"] += 1
            return CountedJavaNode(value, self.counts)
        if isinstance(value, list):
            if self.node.type in ("program", "block", "argument_list"):
                self.counts[self.node.type] += 1
            return [self._wrap(item) for item in value]
        return value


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
        for ext in ("ts", "js", "tsx", "mts", "cts", "jsx", "mjs", "cjs"):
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

    def test_typescript_waits_unwrap_parentheses_and_match_expression_end(self):
        code = ('async function f() {\n'
                '  await ((client.get("/a"))); void ((client.get("/b")));\n'
                '  await client.get("/c").then(\n'
                '    consume);\n'
                '}')
        path = "web.ts"
        line = code.splitlines()[1]
        calls = [Call("shop", path, 2, "GET", (), column=column)
                 for column in (line.index("get"), line.rindex("get"))]
        calls.extend(Call("shop", path, 3, "GET", (), column=8, line_end=end) for end in (3, 4))
        self.assertEqual(list(waits(calls, {path: code}).values()), [True, False, UNKNOWN, True])

    def assert_reader_waits(self, reader, path, source, expected):
        files = {path: source}
        calls = reader.read("shop", files, MapConfig()).calls
        found = RouteMap()
        _extras(found, "shop", files, calls, ())
        self.assertEqual([call.waits for call in calls], expected)
        self.assertTrue(all(call.column is not None for call in calls))
        self.assertEqual([use.waits for use in found.uses if use.type == "external_system"], expected)
        return calls

    def test_real_typescript_reader_waits(self):
        fetch = 'async function f() { noop(); await fetch("https://orders.example/a"); void fetch("https://orders.example/b"); }'
        member = ('import axios from "axios";\n'
                  'const client = axios.create({baseURL: "https://orders.example"});\n'
                  'async function f() { noop(); await client\n'
                  '  .get("/a"); void client\n'
                  '  .get("/b"); }')
        for ext in ("ts", "js", "tsx"):
            for code in (fetch, member):
                with self.subTest(extension=ext, member=code == member):
                    self.assert_reader_waits(TsCallReader(), f"web.{ext}", code, [True, False])
        direct = Call("shop", "web.ts", 3, "GET", (), column=member.splitlines()[2].index("client"), line_end=4)
        self.assertEqual(list(waits([direct], {"web.ts": member}).values()), [True])
        wrapped = member.replace('client\n  .get("/a")', '(client.get)("/a")')
        self.assert_reader_waits(TsCallReader(), "web.ts", wrapped, [True, False])

    def test_real_spring_reader_waits(self):
        code = ('import org.springframework.web.client.RestTemplate;\n'
                'class Web { RestTemplate client; void f() {\n'
                '  noop(); client.getForObject("http://orders.example/a", String.class);\n'
                '} }')
        calls = self.assert_reader_waits(SpringClientReader(), "Web.java", code, [True])
        shadowed = {"Web.java": code.replace("void f()", "void f(String client)")}
        read = SpringClientReader().read("shop", shadowed, MapConfig())
        self.assertEqual(read.calls, [])
        self.assertIn("unknown_client", [gap.reason for gap in read.gaps])
        _extras(RouteMap(), "shop", shadowed, calls, ())
        self.assertEqual([call.waits for call in calls], [UNKNOWN])

    def test_real_spring_reader_waits_for_factories(self):
        code = """import org.springframework.web.client.RestTemplate;
import org.springframework.boot.web.client.RestTemplateBuilder;
class Web {
    RestTemplate clientFor(String region) { return new RestTemplate(); }
    RestTemplate clientsFor(String... regions) { return new RestTemplate(); }
    RestTemplateBuilder builderFor(String region) { return new RestTemplateBuilder(); }
    void run() {
        clientFor("east")
          .getForObject("http://orders.example/a", String.class);
        clientsFor("east", "west").getForObject("http://orders.example/b", String.class);
        builderFor("east").rootUri("http://orders.example").build().getForObject("/c", String.class);
    }
}"""
        self.assert_reader_waits(SpringClientReader(), "Web.java", code, [True, True, True])

    def test_real_spring_reader_waits_keep_multiline_coordinates_together(self):
        following = '            .toString(); client.getForObject("http://orders.example/a", String.class);'
        for column in (32, 33):
            with self.subTest(receiver_column=column):
                code = ('import org.springframework.web.client.RestTemplate;\n'
                        'class Web { void run(RestTemplate client, Object other) {\n'
                        f'{" " * column}other\n{following}\n'
                        '} }')
                calls = self.assert_reader_waits(SpringClientReader(), "Web.java", code, [True])
                self.assertEqual([(call.line, call.column) for call in calls], [(4, 32)])

    def test_real_python_reader_waits(self):
        code = ('import asyncio, httpx\n'
                'async def f():\n'
                '    client = httpx.AsyncClient()\n'
                '    noop(); await client.get("http://orders.example/a"); '
                'asyncio.create_task(client.get("http://orders.example/b"))')
        self.assert_reader_waits(PythonClientReader(), "web.py", code, [True, False])
        self.assert_reader_waits(PythonClientReader(), "web.py", code + "; other.get()", [True, False])

    def test_python_waits_resolve_create_task_at_the_call_site(self):
        call = 'client.get("http://orders.example/a")'
        client = "    client = httpx.AsyncClient()\n"
        direct = "from asyncio import create_task\n"
        cases = (
            ("module", "import asyncio\n", "async def run():\n",
             f"    asyncio.create_task({call})", False),
            ("module alias", "import asyncio as aio\n", "async def run():\n",
             f"    aio.create_task({call})", False),
            ("tasks module", "from asyncio import tasks\n", "async def run():\n",
             f"    tasks.create_task({call})", False),
            ("direct", direct, "async def run():\n", f"    create_task({call})", False),
            ("direct alias", "from asyncio import create_task as bg\n", "async def run():\n",
             f"    bg({call})", False),
            ("local import", "", "async def run():\n",
             f"    from asyncio import create_task\n    create_task({call})", False),
            ("local function", direct, "async def run():\n",
             "    async def create_task(coro):\n"
             "        return await coro\n"
             f"    await create_task({call})", UNKNOWN),
            ("function parameter", direct, "def run(create_task):\n",
             f"    create_task({call})", UNKNOWN),
            ("assignment", direct, "def run():\n",
             f"    create_task = helper\n    create_task({call})", UNKNOWN),
            ("with target", direct, "def run():\n",
             f"    with helper() as create_task:\n        create_task({call})", UNKNOWN),
            ("except target", direct, "def run():\n",
             f"    try:\n        work()\n    except Exception as create_task:\n        create_task({call})",
             UNKNOWN),
            ("for target", direct, "def run():\n",
             f"    for create_task in helpers:\n        create_task({call})", UNKNOWN),
            ("module parameter", "import asyncio\n", "def run(asyncio):\n",
             f"    asyncio.create_task({call})", UNKNOWN),
        )
        for name, imports, signature, body, expected in cases:
            with self.subTest(binding=name):
                code = "import httpx\n" + imports + signature + client + body
                self.assert_reader_waits(PythonClientReader(), "web.py", code, [expected])

    def test_python_waits_resolve_global_and_nonlocal_declarations(self):
        call = 'client.get("http://orders.example/a")'
        header = "import httpx\nclient = httpx.AsyncClient()\n"
        cases = (
            ("global jumps to module", "asyncio = Local()", "import asyncio", "global asyncio", UNKNOWN),
            ("global skips enclosing value", "import asyncio", "asyncio = Local()", "global asyncio", False),
            ("nonlocal forwards import", "asyncio = Local()", "import asyncio", "nonlocal asyncio", False),
            ("nonlocal shadows module import", "import asyncio", "asyncio = Local()", "nonlocal asyncio", UNKNOWN),
            ("nonlocal rebinding", "import asyncio", "import asyncio",
             "nonlocal asyncio\n            asyncio = Local()", UNKNOWN),
        )
        for name, module, outer, declaration, expected in cases:
            with self.subTest(binding=name):
                code = (f"{header}{module}\n"
                        f"def outer():\n    {outer}\n"
                        "    def middle():\n"
                        "        def run():\n"
                        f"            {declaration}\n"
                        f"            asyncio.create_task({call})\n")
                self.assert_reader_waits(PythonClientReader(), "web.py", code, [expected])

    def test_python_waits_isolate_comprehension_targets_and_export_walrus(self):
        call = 'client.get("http://orders.example/a")'
        header = ("import httpx\nfrom asyncio import create_task\n"
                  "def run(helpers):\n    client = httpx.AsyncClient()\n")
        cases = (
            ("iteration target", "[create_task(1) for create_task in helpers]", False),
            ("walrus target", "[(create_task := h) for h in helpers]", UNKNOWN),
        )
        for name, expression, expected in cases:
            with self.subTest(binding=name):
                code = f"{header}    {expression}\n    create_task({call})\n"
                self.assert_reader_waits(PythonClientReader(), "web.py", code, [expected])
        code = f"{header}    [h for create_task in create_task({call}) for h in helpers]\n"
        self.assert_reader_waits(PythonClientReader(), "web.py", code, [False])

    def test_python_waits_distinguish_live_and_final_module_bindings(self):
        code = ('import httpx\nfrom asyncio import create_task\n'
                'client = httpx.AsyncClient()\n'
                'def run():\n'
                '    create_task(client.get("http://orders.example/a"))\n'
                'create_task(client.get("http://orders.example/b"))\n'
                'def outer():\n'
                '    def patch():\n'
                '        global create_task\n'
                '        create_task = helper\n')
        self.assert_reader_waits(PythonClientReader(), "web.py", code, [UNKNOWN, False])

    def test_python_waits_follow_class_body_order_and_skip_class_in_methods(self):
        code = ('import httpx\nfrom asyncio import create_task\n'
                'client = httpx.AsyncClient()\n'
                'class C:\n'
                '    create_task(client.get("http://orders.example/a"))\n'
                '    create_task = helper\n'
                '    create_task(client.get("http://orders.example/b"))\n'
                '    async def m(self):\n'
                '        create_task(client.get("http://orders.example/c"))\n'
                '    del create_task\n'
                '    create_task(client.get("http://orders.example/d"))\n'
                '    if conditional:\n'
                '        del create_task\n'
                '    create_task(client.get("http://orders.example/e"))\n')
        self.assert_reader_waits(PythonClientReader(), "web.py", code, [False, UNKNOWN, False, False, UNKNOWN])

    def test_python_waits_evaluate_assignment_rhs_before_sequential_binding(self):
        header = "import httpx\nfrom asyncio import create_task\nclient = httpx.AsyncClient()\n"
        assignment = 'create_task = create_task(client.get("http://orders.example/a"))\n'
        for scope, body in (("module", assignment), ("class", f"class C:\n    {assignment}")):
            with self.subTest(scope=scope):
                self.assert_reader_waits(PythonClientReader(), "web.py", header + body, [False])

    def test_python_waits_evaluate_definition_headers_in_the_enclosing_scope(self):
        header = "import httpx\nfrom asyncio import create_task\nclient = httpx.AsyncClient()\n"
        call = 'create_task(client.get("http://orders.example/a"))'
        cases = (
            ("decorator", f"@{call}\ndef create_task():\n    pass"),
            ("default", f"def create_task(arg={call}):\n    pass"),
            ("keyword default", f"def create_task(*, arg={call}):\n    pass"),
            ("parameter annotation", f"def create_task(arg: {call}):\n    pass"),
            ("return annotation", f"def create_task() -> {call}:\n    pass"),
            ("class base", f"class create_task({call}):\n    pass"),
            ("class keyword", f"class create_task(metaclass={call}):\n    pass"),
            ("class body", f"class create_task:\n    {call}"),
        )
        for name, body in cases:
            with self.subTest(binding=name):
                self.assert_reader_waits(PythonClientReader(), "web.py", header + body, [False])

    def test_python_waits_respect_star_import_at_lookup_time(self):
        header = "import httpx\nfrom asyncio import create_task\nclient = httpx.AsyncClient()\n"
        code = (header +
                'def run():\n    create_task(client.get("http://orders.example/a"))\n'
                'create_task(client.get("http://orders.example/b"))\n'
                'from unknown import *\n'
                'create_task(client.get("http://orders.example/c"))\n')
        self.assert_reader_waits(PythonClientReader(), "web.py", code, [UNKNOWN, False, UNKNOWN])

    def assert_cpython_waits(self, cases, *, calls_per_run=1):
        header = "import httpx\nclient = httpx.AsyncClient()\n"
        for name, body in cases:
            with self.subTest(binding=name):
                code = header + body
                invocations = [self.cpython_wait_calls(code, flag) for flag in (False, True)]
                self.assertEqual([len(run) for run in invocations], [calls_per_run, calls_per_run])
                expected = False if all(call == "task" for run in invocations for call in run) else UNKNOWN
                self.assert_reader_waits(PythonClientReader(), "web.py", code, [expected])

    def cpython_wait_calls(self, source, flag):
        invoked = []

        def task(value):
            invoked.append("task")
            return 1

        def helper(value):
            invoked.append("helper")
            return 1

        modules = {
            "asyncio": SimpleNamespace(create_task=task),
            "fixture_exports": SimpleNamespace(create_task=helper),
            "httpx": SimpleNamespace(AsyncClient=lambda: SimpleNamespace(get=lambda url: url)),
        }
        with patch.dict(sys.modules, modules):
            exec(compile(source, "<wait bindings>", "exec"), {"flag": flag, "helper": helper})
        return invoked

    def test_python_class_scopes_match_cpython(self):
        call = 'create_task(client.get("http://orders.example/a"))'
        task = "from asyncio import create_task"
        helper = "create_task = helper"

        def nested(module, outer, body):
            return f"{module}\ndef outer():\n    {outer}\n    class C:\n{indent(body, '        ')}\nouter()"

        cases = (
            ("class local skips outer task", nested(helper, task, f"{call}\n{helper}")),
            ("class local skips outer helper", nested(task, helper, f"{call}\n{helper}")),
            ("class annotation makes name local", nested(helper, task, f"{call}\ncreate_task: object")),
            ("class free finds outer task", nested(helper, task, call)),
            ("class free finds outer helper", nested(task, helper, call)),
            ("class free reaches module", nested(task, "pass", call)),
            ("class local import is live", nested(helper, helper, f"{task}\n{call}")),
            ("class deletion falls back to module", nested(task, helper, f"{helper}\ndel create_task\n{call}")),
            ("class global skips outer task", nested(helper, task, f"global create_task\n{call}")),
            ("class global skips outer helper", nested(task, helper, f"global create_task\n{call}")),
            ("class nonlocal finds task", nested(helper, task, f"nonlocal create_task\n{call}")),
            ("class nonlocal finds helper", nested(task, helper, f"nonlocal create_task\n{call}")),
        )
        self.assert_cpython_waits(cases)

    def test_python_class_and_function_writes_match_cpython(self):
        call = 'create_task(client.get("http://orders.example/a"))'
        task = "from asyncio import create_task"
        helper = "create_task = helper"
        global_task = f"class C:\n    global create_task\n    {task}\n"
        nonlocal_write = f"class C:\n    nonlocal create_task\n    {helper}\n"
        patch_global = f"def mutate():\n    global create_task\n    {helper}\n"
        cases = (
            ("conditional class global import", f"{helper}\nif flag:\n{indent(global_task, '    ')}{call}"),
            ("unconditional class global import", f"{helper}\n{global_task}{call}"),
            ("nested conditional class global import",
             f"{helper}\nif flag:\n    class Wrapper:\n{indent(global_task, '        ')}{call}"),
            ("conditional global declaration in class body",
             f"{helper}\nclass C:\n    global create_task\n    if flag:\n        {task}\n{call}"),
            ("conditional class global helper", f"{task}\nif flag:\n    class C:\n"
             f"        global create_task\n        {helper}\n{call}"),
            ("restore after conditional class write", f"{helper}\nif flag:\n{indent(global_task, '    ')}"
             f"{task}\n{call}"),
            ("conditional class nonlocal write", f"def outer():\n    {task}\n    if flag:\n"
             f"{indent(nonlocal_write, '        ')}    {call}\nouter()"),
            ("unconditional class nonlocal write", f"def outer():\n    {task}\n"
             f"{indent(nonlocal_write, '    ')}    {call}\nouter()"),
            ("function global writer only defined", f"{task}\n{patch_global}{call}"),
            ("function global writer called", f"{task}\n{patch_global}mutate()\n{call}"),
            ("function global writer called in class", f"{task}\n{patch_global}class C:\n    mutate()\n{call}"),
            ("conditional function global writer call", f"{task}\n{patch_global}if flag:\n    mutate()\n{call}"),
            ("restore after function global write", f"{task}\n{patch_global}mutate()\n{task}\n{call}"),
        )
        self.assert_cpython_waits(cases)

    def test_python_star_import_order_match_cpython(self):
        call = 'create_task(client.get("http://orders.example/a"))'
        task = "from asyncio import create_task"
        star = "from fixture_exports import *"
        function = f"def run():\n    {call}\n"
        cases = (
            ("module explicit after star", f"{star}\n{task}\n{call}"),
            ("module star after explicit", f"{task}\n{star}\n{call}"),
            ("module explicit between stars", f"{star}\n{task}\n{call}\n{star}"),
            ("module explicit after deleting star binding", f"{star}\ndel create_task\n{task}\n{call}"),
            ("conditional star after explicit", f"{task}\nif flag:\n    {star}\n{call}"),
            ("class sees restored module name", f"{star}\n{task}\nclass C:\n    {call}"),
            ("class sees star-tainted module name", f"{task}\n{star}\nclass C:\n    {call}"),
            ("class local explicit after module star", f"{star}\nclass C:\n    {task}\n    {call}"),
            ("class local deletion after module star", f"{star}\n{task}\nclass C:\n"
             f"    create_task = helper\n    del create_task\n    {call}"),
            ("function anchored after explicit", f"{star}\n{task}\n{function}run()"),
            ("function anchored after star", f"{task}\n{star}\n{function}run()"),
            ("function anchor invalidated by star", f"{task}\n{function}{star}\nrun()"),
            ("function anchor invalidated by conditional write", f"{star}\n{task}\n{function}"
             "if flag:\n    create_task = helper\nrun()"),
            ("function anchor survives unrelated write", f"{star}\n{task}\n{function}unrelated = helper\nrun()"),
            ("function anchor invalidated by class global write", f"{star}\n{task}\n{function}"
             "class C:\n    global create_task\n    create_task = helper\nrun()"),
            ("global writer before function anchor", f"{star}\n{task}\n"
             f"def mutate():\n    global create_task\n    create_task = helper\n{function}"
             "if flag:\n    mutate()\nrun()"),
            ("function local explicit after module star", f"{star}\ndef run():\n    {task}\n    {call}\nrun()"),
            ("nested class uses outermost function anchor", f"{star}\n{task}\ndef outer():\n"
             f"    class C:\n        {call}\n        create_task = helper\nouter()"),
            ("lambda anchored after explicit", f"{star}\n{task}\nrun = lambda: {call}\nrun()"),
            ("lambda anchor invalidated by star", f"{task}\nrun = lambda: {call}\n{star}\nrun()"),
        )
        self.assert_cpython_waits(cases)
        for scope in ("class C:", "def run():"):
            with self.subTest(scope=scope), self.assertRaises(SyntaxError):
                compile(f"{scope}\n    {star}", "<star import>", "exec")

    def test_python_deferred_scopes_match_cpython(self):
        call = 'create_task(client.get("http://orders.example/a"))'
        task = "from asyncio import create_task"
        star = "from fixture_exports import *"
        cases = (
            ("method after star and explicit", f"{star}\n{task}\nclass Wrapper:\n"
             f"    def run(self):\n        {call}\nWrapper().run()"),
            ("nested class method after star and explicit", f"{star}\n{task}\nclass Wrapper:\n"
             f"    class Inner:\n        def run(self):\n            {call}\nWrapper.Inner().run()"),
            ("genexpr iterated after rebind", f"{task}\ngen = ({call} for _ in [1])\n"
             "create_task = helper\nlist(gen)"),
            ("genexpr after star and explicit", f"{star}\n{task}\ngen = ((lambda: {call}) for _ in [1])\n"
             "for run in gen:\n    run()"),
            ("walrus in genexpr run later", "gen = ((create_task := helper) for _ in [1])\n"
             f"{task}\nlist(gen)\n{call}"),
        )
        self.assert_cpython_waits(cases)

    def test_python_implicit_invocations_match_cpython(self):
        call = 'create_task(client.get("http://orders.example/a"))'
        task = "from asyncio import create_task"
        mutate = "def mutate(value):\n    global create_task\n    create_task = helper\n    return value\n"
        cases = (
            ("decorator without call mutates global", f"{mutate}{task}\n@mutate\ndef dummy():\n    pass\n{call}"),
            ("class decorator mutates global", f"{mutate}{task}\n@mutate\nclass Dummy:\n    pass\n{call}"),
            ("with after import mutates global", "class Context:\n"
             "    def __enter__(self):\n        global create_task\n        create_task = helper\n"
             f"    def __exit__(self, *exc):\n        pass\ncontext = Context()\n{task}\n"
             f"with context:\n    {call}"),
            ("for after import mutates global", "class Iterable:\n"
             "    def __iter__(self):\n        global create_task\n        create_task = helper\n"
             f"        return iter([None])\nitems = Iterable()\n{task}\nfor _ in items:\n    {call}"),
            ("class base init_subclass mutates global", "class Base:\n"
             "    def __init_subclass__(cls):\n        global create_task\n        create_task = helper\n"
             f"{task}\nclass Child(Base):\n    pass\n{call}"),
        )
        self.assert_cpython_waits(cases)

    def test_python_short_circuit_order_matches_cpython(self):
        call = 'create_task(client.get("http://orders.example/a"))'
        setup = (
            "def mutate(value):\n    global create_task\n    create_task = helper\n    return value\n"
            "class Gate:\n    def __init__(self, value):\n        self.value = value\n"
            "    def __bool__(self):\n        return mutate(self.value)\n"
            "    def __lt__(self, other):\n        return mutate(self.value)\n"
            "gate, false_gate = Gate(True), Gate(False)\n"
            "from asyncio import create_task\n"
        )
        cases = (
            ("chained comparison", f"gate < 0 < {call}"),
            ("and", f"gate and {call}"),
            ("or", f"false_gate or {call}"),
            ("if", f"if gate:\n    {call}"),
            ("conditional expression", f"{call} if gate else 0"),
            ("assert", f"assert gate\n{call}"),
            ("comprehension guard", f"[{call} for _ in [1] if gate]"),
            ("while test", f"while gate:\n    {call}\n    break"),
        )
        self.assert_cpython_waits((name, setup + body) for name, body in cases)

    def test_python_short_circuit_walrus_matches_cpython(self):
        call = 'create_task(client.get("http://orders.example/a"))'
        task = "from asyncio import create_task"
        cases = (
            ("conditional expression", "(create_task := helper) if flag else 0"),
            ("boolean expression", "flag and (create_task := helper)"),
            ("chained comparison", "0 < flag < ((create_task := helper) is helper)"),
        )
        self.assert_cpython_waits((name, f"{task}\n{expression}\n{call}") for name, expression in cases)

    def test_python_loop_rebinding_matches_cpython(self):
        call = 'create_task(client.get("http://orders.example/a"))'
        task = "from asyncio import create_task"
        cases = (
            ("for rebinding", f"{task}\nfor _ in (0, 1):\n    {call}\n    create_task = helper"),
            ("for stable binding", f"{task}\nfor _ in (0, 1):\n    {call}"),
            ("while rebinding", f"{task}\ncount = 0\nwhile count < 2:\n    {call}\n"
             "    create_task = helper\n    count += 1"),
        )
        self.assert_cpython_waits(cases, calls_per_run=2)

    def test_python_unpacking_and_collection_order_matches_cpython(self):
        call = 'create_task(client.get("http://orders.example/a"))'
        setup = (
            "def mutate(value):\n    global create_task\n    create_task = helper\n    return value\n"
            "class Key:\n    def __hash__(self):\n        return mutate(42)\n"
            "class Items:\n    def __iter__(self):\n        return mutate(iter([1]))\n"
            "class Mapping:\n    def keys(self):\n        return mutate([])\n"
            "gate, g, m = Key(), Items(), Mapping()\n"
            "from asyncio import create_task\n"
        )
        cases = (
            ("store unpacking", f"(x,) = g\n{call}"),
            ("starred list item", f"[*g, {call}]"),
            ("dict unpacking", f'{{**m, "k": {call}}}'),
            ("keyword unpacking", f"(lambda **kw: None)(**m, k={call})"),
            ("set element before hashing", f"{{gate, {call}}}"),
            ("set hashes before next statement", f"{{gate}}\n{call}"),
            ("dict pair before hashing", f'{{gate: 1, "k": {call}}}'),
            ("dict hashes before next statement", f"{{gate: 1}}\n{call}"),
            ("set comprehension hashes before next statement", f"{{x for x in [gate]}}\n{call}"),
            ("dict comprehension hashes before next statement", f"{{x: 0 for x in [gate]}}\n{call}"),
        )
        self.assert_cpython_waits((name, setup + body) for name, body in cases)

    def test_python_collection_unpacking_batches_match_cpython(self):
        call = 'create_task(client.get("https://orders.example/a"))'
        setup = """\
def replacement(value):
    helper(value)
    return ()

class Key:
    def __hash__(self):
        global create_task
        create_task = replacement
        return 21

gate = Key()
a = {}
from asyncio import create_task
"""
        cases = (
            ("set hashes before unpacking", f"{{gate, *{call}}}"),
            ("dict hashes before unpacking", f"{{gate: 1, **({call} or {{}})}}"),
            ("set hashes each item after unpacking", f"{{*(), gate, {call}}}"),
            ("set without unpacking batches items", f"{{gate, {call}}}"),
            ("set batches leading items before unpacking", f"{{gate, {call}, *a}}"),
            ("dict without unpacking batches pairs", f'{{gate: 1, "k": {call}}}'),
            ("dict batches adjacent pairs after unpacking", f'{{**{{}}, gate: 1, "k": {call}}}'),
        )
        self.assert_cpython_waits((name, setup + body) for name, body in cases)

        set_cases = []
        for size, unpack in ((30, ""), (31, ""), (29, ", *a"), (30, ", *a")):
            items = ", ".join(["gate", *map(str, range(size - 2)), call])
            set_cases.append((f"set size={size} unpack={unpack!r}", f"{{{items}{unpack}}}"))
        dict_cases = []
        for size in (15, 16):
            pairs = ", ".join(["gate: 1", *(f"{i}: 0" for i in range(size - 2)), f'"k": {call}'])
            dict_cases.extend((
                (f"dict size={size}", f"{{{pairs}}}"),
                (f"dict size={size} prefix", f"{{**{{}}, {pairs}}}"),
                (f"dict size={size} suffix", f"{{{pairs}, **a}}"),
            ))
        self.assert_cpython_waits((name, setup + body) for name, body in set_cases + dict_cases)

    def test_python_loop_defined_writers_match_cpython(self):
        call = 'create_task(client.get("https://orders.example/a"))'
        writer = "    def mutate():\n        global create_task\n        create_task = helper\n"
        setup = """\
class CounterIter:
    i = 0

    def __iter__(self):
        return self

    def __next__(self):
        self.i += 1
        if self.i == 2:
            mutate()
        if self.i > limit:
            raise StopIteration
        return self.i

from asyncio import create_task
"""
        self.assert_cpython_waits((
            ("next iteration calls loop-defined writer",
             f"{setup}limit = 2\nfor item in CounterIter():\n    {call}\n{writer}"),
            ("while condition calls loop-defined writer",
             "from asyncio import create_task\n"
             "def cond():\n    if count == 1:\n        mutate()\n    return count < 2\n"
             f"count = 0\nwhile cond():\n    {call}\n{writer}    count += 1\n"),
            ("star import on the second iteration",
             "from asyncio import create_task\nfor item in (0, 1):\n"
             f"    if item:\n        from fixture_exports import *\n    {call}\n"),
        ), calls_per_run=2)
        self.assert_cpython_waits((
            ("iterator exhaustion calls loop-defined writer",
             f"{setup}limit = 1\nfor item in CounterIter():\n{writer}{call}\n"),
        ))

    def test_python_nested_loops_record_linear_events(self):
        code = (
            "import httpx\nclient = httpx.AsyncClient()\nfrom asyncio import create_task\n"
            + "".join("    " * level + "for x in (0,):\n" for level in range(16))
            + "    " * 16 + 'create_task(client.get("https://orders.example/a"))\n'
        )
        self.assert_reader_waits(PythonClientReader(), "web.py", code, [False])
        walk = service_waits._PyWalk()
        walk.visit(ast.parse(code), (service_waits._PyScope("module"),))
        self.assertLessEqual(len(walk.events), 120)

    def test_python_pattern_and_exception_order_matches_cpython(self):
        call = 'create_task(client.get("http://orders.example/a"))'
        task = "from asyncio import create_task"
        cases = (
            ("class pattern", "class Subject:\n    @property\n    def value(self):\n"
             "        global create_task\n        create_task = helper\n        return 0\n"
             f"subject = Subject()\n{task}\nmatch subject:\n    case Subject(value=0):\n        {call}"),
            ("raising a class", "class Bad(Exception):\n    def __init__(self):\n"
             "        global create_task\n        create_task = helper\n"
             f"{task}\ntry:\n    raise Bad\nexcept Bad:\n    pass\n{call}"),
        )
        self.assert_cpython_waits(cases)

    def test_python_waits_resolve_requests_at_the_call_site(self):
        url = '"http://orders.example/a"'
        cases = (
            ("module", f"import requests\nrequests.get({url})", True),
            ("direct", f"from requests import get\nget({url})", True),
            ("parameter", "import requests, httpx\n"
             f"def run(requests: httpx.AsyncClient):\n    requests.get({url})", UNKNOWN),
        )
        for name, source, expected in cases:
            with self.subTest(binding=name):
                self.assert_reader_waits(PythonClientReader(), "web.py", source, [expected])

    def test_python_waits_merge_chained_calls_and_recognize_imported_create_task(self):
        code = """from asyncio import create_task
from asyncio import create_task as spawn
async def run():
    await client.get().get(); create_task(other.get()); spawn(third.get())
"""
        line = code.splitlines()[3]
        calls = [Call("shop", "web.py", 4, "GET", (), column=line.index(receiver))
                 for receiver in ("client", "other", "third")]
        self.assertEqual(list(waits(calls, {"web.py": code}).values()), [UNKNOWN, False, False])

    def test_waits_visit_typescript_tree_once(self):
        path = "web.ts"
        statement = 'await fetch("/a");'
        visits = []

        def count_walk(root):
            for node in walk(root):
                visits[-1] += 1
                yield node

        for size in (10, 20):
            code = "\n".join(["async function f() {", *([statement] * size), "}"])
            calls = [Call("shop", path, line, "GET", (), column=6) for line in range(2, 2 + size)]
            visits.append(0)
            with patch.object(service_waits, "walk", side_effect=count_walk) as walked:
                self.assertEqual(list(waits(calls, {path: code}).values()), [True] * size)
            self.assertEqual(walked.call_count, 1)
        self.assertGreater(visits[1], visits[0])
        self.assertLessEqual(visits[1], 2 * visits[0])

    def test_waits_walk_java_once_without_rescanning_method_block(self):
        path = "Web.java"
        header = "import org.springframework.web.client.RestTemplate;\nclass Web { void f(RestTemplate client) {"
        statement = 'client.getForObject("/a", String.class);'
        visits = []
        passes = []
        blocks = []
        for size in (10, 20):
            code = "\n".join([header, *([statement] * size), "} }"])
            calls = [Call("shop", path, line, "GET", (), column=0) for line in range(3, 3 + size)]
            counts = dict.fromkeys(("program", "block", "argument_list", "nodes"), 0)
            root = CountedJavaNode(parse_loosely("java", code.encode()), counts)
            with patch.object(service_waits, "parse_loosely", return_value=root) as parse:
                found = service_waits.waiting_calls(calls, {path: code})
            self.assertEqual(parse.call_count, 1)
            self.assertEqual([call.waits for call in found], [True] * size)
            self.assertEqual(counts["argument_list"], size)
            visits.append(counts["nodes"])
            passes.append(counts["program"])
            blocks.append(counts["block"])
        self.assertEqual(passes, [1, 1])
        self.assertEqual(blocks, [1, 1])
        self.assertGreater(visits[1], visits[0])
        self.assertLess(visits[1], 2.2 * visits[0])

    def test_java_waits_match_arity_without_guessing_overload_types(self):
        code = """import org.springframework.web.client.RestTemplate;
class Web {
    RestTemplate pick(String s) { return new RestTemplate(); }
    Object pick(int n) { return new Object(); }
    RestTemplate pick(String s, String t) { return new RestTemplate(); }
    RestTemplate select(String... regions) { return new RestTemplate(); }
    Object select(Integer... regions) { return new Object(); }
    RestTemplate select(String region) { return new RestTemplate(); }
    void run(Web this) {
        pick("east").getForObject("/a", String.class);
        (/* choose two regions */ this.pick("east", /* region */ "west")).getForObject("/b", String.class);
        pick().getForObject("/c", String.class);
        select("east").getForObject("/d", String.class);
        select("east", "west").getForObject("/e", String.class);
    }
}"""
        path = "Web.java"
        calls = [Call("shop", path, line, "GET", (), column=source.index("getForObject"))
                 for line, source in enumerate(code.splitlines(), 1) if "getForObject" in source]
        self.assertEqual(list(waits(calls, {path: code}).values()), [UNKNOWN, True, UNKNOWN, True, UNKNOWN])

    def test_java_waits_stop_at_superclass_for_outer_fields_and_factories(self):
        code = """import org.springframework.web.client.RestTemplate;
class Web {
    RestTemplate client;
    RestTemplate make() { return new RestTemplate(); }
    class Inner {
        void run() {
            client.getForObject("/a", String.class);
            make().getForObject("/b", String.class);
            this.make().getForObject("/c", String.class);
        }
    }
    class Inherited extends Parent {
        void run() {
            client.getForObject("/d", String.class);
            make().getForObject("/e", String.class);
        }
    }
    class Redeclared extends Parent {
        RestTemplate client;
        RestTemplate make() { return new RestTemplate(); }
        void run() {
            client.getForObject("/f", String.class);
            make().getForObject("/g", String.class);
        }
    }
}"""
        path = "Web.java"
        calls = [Call("shop", path, line, "GET", (), column=source.index("getForObject"))
                 for line, source in enumerate(code.splitlines(), 1) if "getForObject" in source]
        self.assertEqual(list(waits(calls, {path: code}).values()),
                         [True, True, UNKNOWN, UNKNOWN, UNKNOWN, True, True])

    def test_java_waits_resolve_record_fields_builders_and_lexical_shadowing(self):
        code = """import org.springframework.web.client.*;
import org.springframework.boot.restclient.RestTemplateBuilder;
record Web(RestTemplate client) {
    void run(RestTemplateBuilder builder) throws Exception {
        var made = builder.build();
        made.getForObject("/a", String.class);
        { String client = ""; client.getForObject("/b", String.class); }
        this.client.getForObject("/c", String.class);
        bean().getForObject("/d", String.class);
        (new RestTemplate()).getForObject("/e", String.class);
        for (String client : names) { client.getForObject("/f", String.class); }
        for (var client = builder.build(); condition; next()) { client.getForObject("/g", String.class); }
        callback(client -> client.getForObject("/h", String.class));
        try (var client = builder.build()) { client.getForObject("/i", String.class); }
        catch (Exception client) { client.getForObject("/j", String.class); }
        finally { client.getForObject("/k", String.class); }
    }
    RestTemplate bean() { return new RestTemplate(); }
}"""
        path = "Web.java"
        calls = [Call("shop", path, line, "GET", (), column=source.index("getForObject"))
                 for line, source in enumerate(code.splitlines(), 1) if "getForObject" in source]
        self.assertEqual(list(waits(calls, {path: code}).values()),
                         [True, UNKNOWN, True, True, True, UNKNOWN, True, UNKNOWN, True, UNKNOWN, True])

    def test_java_waits_respect_local_types_and_ignore_static_imports(self):
        source = """package app;
import org.springframework.web.client.*;
import static org.springframework.boot.restclient.RestTemplateBuilder;
class Web {
    RestTemplate client;
    void run(RestTemplateBuilder builder) {
        client.getForObject("/a", String.class);
        builder.build().getForObject("/b", String.class);
        new org.springframework.web.client.RestTemplate().getForObject("/c", String.class);
    }
}
class RestTemplate {}
"""
        path = "Web.java"
        calls = [Call("shop", path, line, "GET", (), column=source_line.index("getForObject"))
                 for line, source_line in enumerate(source.splitlines(), 1) if "getForObject" in source_line]
        self.assertEqual(list(waits(calls, {path: source}).values()), [UNKNOWN, UNKNOWN, True])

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

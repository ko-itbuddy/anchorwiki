import json
import unittest

from kagkit.adapters.call_graph.overrides import concrete
from kagkit.adapters.call_graph.sites import python_code
from kagkit.adapters.route_map.broker_configs import configured_messages, rabbit_bindings
from kagkit.adapters.route_map.copied_values import compare
from kagkit.adapters.route_map.middleware_chain import UNKNOWN, middleware
from kagkit.adapters.route_map.service_waits import waits
from kagkit.domain.doc_fences import inspect
from kagkit.domain.renamed_drift import classify
from kagkit.domain.route_map import Call, Route


class ExtraCodeRelationsTest(unittest.TestCase):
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

"""TypeScript readers recover intact statements and report damaged spans."""

import importlib.util
import unittest

import tests  # noqa: F401

from gungye_wiki.adapters.call_graph.reader import TsFunctionCallReader
from gungye_wiki.adapters.route_map.express_routes import ExpressRouteReader
from gungye_wiki.adapters.route_map.ts_calls import TsCallReader
from gungye_wiki.domain.route_map import MapConfig


@unittest.skipUnless(importlib.util.find_spec("tree_sitter_typescript"), "parsers missing")
class PartialSyntaxRecovery(unittest.TestCase):
    def test_broken_statement_and_intact_http_request(self) -> None:
        source = (
            "import axios from 'axios';\n"
            "const = 3;\n"
            "const broken: = axios.get('/bad');\n"
            "axios.get('/api/v1/orders/1');\n"
        )
        for file in ("app.ts", "app.tsx"):
            with self.subTest(file=file):
                found = TsCallReader().read("app", {file: source}, MapConfig())
                self.assertEqual([(u.file, u.span) for u in found.unread], [(file, (2, 2)), (file, (3, 3))])
                self.assertEqual([(c.line, c.verb, c.path) for c in found.calls],
                                 [(4, "GET", ("api", "v1", "orders", "1"))])

    def test_calls_inside_a_function_survive_a_broken_sibling(self) -> None:
        source = (
            "function go() {}\n"
            "function run() {\n"
            "  const broken: = go();\n"
            "  go();\n"
            "}\n"
        )
        facts, = TsFunctionCallReader().read("app", {"app.ts": source})
        self.assertEqual(facts.broken, ((3, 3),))
        self.assertEqual([(r.line, r.from_qualname, r.target) for r in facts.refs if r.target],
                         [(4, "run", ("app.ts", "go"))])

    def test_route_reader_recovers_registration(self) -> None:
        source = (
            "import express from 'express';\n"
            "const app = express();\n"
            "const bad: = app.get('/bad', show);\n"
            "app.get('/ok', show);\n"
            "function show(req, res) { res.send('ok'); }\n"
        )
        found = ExpressRouteReader().read("app", {"app.ts": source}, MapConfig())
        self.assertEqual([(u.file, u.span) for u in found.unread], [("app.ts", (3, 3))])
        self.assertEqual([(r.line, r.verb, r.path) for r in found.routes], [(4, "GET", ("ok",))])

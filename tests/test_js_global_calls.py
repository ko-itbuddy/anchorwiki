"""JavaScript global bundle copies resolve bare calls with heuristic evidence."""

import importlib.util
import json
import unittest
from unittest.mock import Mock

import tests  # noqa: F401

from gungye_wiki.adapters.call_graph.reader import TsFunctionCallReader
from gungye_wiki.application.map_kb_uc import MapPlan, translate
from gungye_wiki.application.map_uc import RouteMap
from gungye_wiki.application.map_write_uc import _Drawer
from gungye_wiki.domain.code_facts import RefFact
from gungye_wiki.domain.model import Anchor, Source
from gungye_wiki.domain.route_map import MapConfig

TOOLS = {"tools.js": "\nexport function run() {}\n"}
IMPORT = "import * as tools from './tools';\n"


def uses(copy: str, caller: str = "run();", **modules: str) -> tuple[RefFact, ...]:
    files = {**TOOLS, **modules, "start.js": copy, "use.js": caller}
    return next(f.refs for f in TsFunctionCallReader().read("app", files) if f.path == "use.js")


@unittest.skipUnless(importlib.util.find_spec("tree_sitter_typescript"), "parsers missing")
class JsGlobalCalls(unittest.TestCase):
    def test_three_copy_shapes(self) -> None:
        for statement in (
            "Object.entries(Object.getOwnPropertyDescriptors(tools)).forEach(([k, d]) => Object.defineProperty(global, k, d));",
            "Object.assign(window, tools);",
            "globalThis.run = tools.run;",
        ):
            with self.subTest(statement=statement):
                ref, = uses(IMPORT + statement)
                self.assertEqual((ref.line, ref.target, ref.exact, ref.copy),
                                 (1, ("tools.js", "run"), False, ("start.js", 2)))

    def test_local_declaration_and_import_win(self) -> None:
        for caller, target in (
            ("function run() {}\nrun();", ("use.js", "run")),
            ("import { run } from './local';\nrun();", ("local.js", "run")),
        ):
            with self.subTest(caller=caller):
                ref, = uses(IMPORT + "Object.assign(global, tools);", caller,
                            **{"local.js": "export const run = () => 1;"})
                self.assertEqual((ref.target, ref.exact, ref.copy), (target, True, None))

    def test_without_a_copy_there_is_no_target(self) -> None:
        ref, = uses(IMPORT + "Object.assign({}, tools);")
        self.assertIsNone(ref.target)
        self.assertIsNone(ref.copy)

    def test_shadowed_copy_or_call_does_not_link(self) -> None:
        ref, = uses(IMPORT + "function setup(global) { Object.assign(global, tools); }")
        self.assertIsNone(ref.target)
        ref, = uses(IMPORT + "Object.assign(global, tools);", "function use(run) { run(); }")
        self.assertIsNone(ref.target)

    def test_later_copy_wins_and_both_candidates_are_written(self) -> None:
        files = {
            **TOOLS, "more.js": "function run() {}\nmodule.exports = {run};",
            "start.js": IMPORT + "Object.assign(global, tools);\n"
                        "const more = require('./more');\nwindow.run = more.run;",
            "use.js": "function use() {\n  run();\n}",
        }
        source, commit = Source("app", "code", "app"), "a" * 40
        reader = TsFunctionCallReader()
        facts = reader.read(source.name, files)
        read = RouteMap(facts={source.name: {reader.name: facts}},
                        read_by={source.name: {reader.name: len(facts)}})
        plan = MapPlan({source.name: (source, commit)}, MapConfig(), frozenset(), {})
        translated = translate(read, plan, (), {source.name: "test"}, callers=(reader,))
        call, = translated.map.calls
        self.assertEqual((translated.inside[source.name].certain, call.exact, call.dst.path), (0, False, "more.js"))

        adapter = Mock()
        adapter.anchor.return_value = Anchor("code")
        drawer = _Drawer({source.name: source}, {source.name: commit}, adapter, Mock(), {})
        drawer.call(call)
        (edge, evidence), = [(row, proof) for table, row, proof in drawer.drawn.rows.values() if table == "edge"]
        self.assertEqual((edge["rel"], edge["confidence"]), ("calls", "heuristic"))
        locators = [json.loads(entry["locator_json"]) for entry in evidence]
        self.assertEqual([(loc["path"], loc["line"]) for loc in locators],
                         [("use.js", 2), ("start.js", 4), ("more.js", 1)])
        self.assertEqual(locators[0]["candidates"], ["fn.app/tools.js::run", "fn.app/more.js::run"])

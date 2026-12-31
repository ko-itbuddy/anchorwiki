"""`<CartList/>` is read as a use of a component: linked only where the code or the server says which one it is."""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for place in (ROOT, ROOT / "tests"):
    if str(place) not in sys.path:
        sys.path.insert(0, str(place))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.call_graph.reader import TsFunctionCallReader  # noqa: E402
from gungye_wiki.adapters.call_graph.sites import parse_code  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.lsp.pool import LocalServers  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.domain.pack_merge import merge_packs  # noqa: E402
from gungye_wiki.domain.table_paths import reach  # noqa: E402
from scripts import add_source, answer, build, check, ddl, init  # noqa: E402
from scripts import map as map_cli  # noqa: E402
from test_map_kb import PINNED, StandIn, run  # noqa: E402
from test_map_write import commit, git  # noqa: E402
from tests.test_lsp import HAS_PARSERS, NEEDS_TS  # noqa: E402
from tests.test_what_breaks import Near  # noqa: E402

USES = "uses_component"
NOT_HERE = "no such name in this source"  # counted as of a library, never open
OF_OBJECT = "component of an object"
ROW = "export function Row() { return <li/> }\n"

CASES: dict[str, dict[str, str]] = {
    "issue": {
        "CartPage.tsx": "import { CartList } from './CartList'\n"
                        "export function CartPage() { return <main><CartList/></main> }\n",
        "CartList.tsx": "import { loadCart } from './api'\n"
                        "export function CartList() { loadCart(); return <ul></ul> }\n",
        "api.ts": "export function loadCart() { return fetch('/api/cart') }\n",
    },
    "tags": {"Page.tsx": "export function Page() { return <><div/><my-element/><svg><svg:path/></svg></> }\n"},
    "objects": {
        "parts.tsx": "export function Button() { return <button/> }\n",
        "Page.tsx": "import * as UI from './parts'\n"
                    "import { motion } from 'framer-motion'\n"
                    "const Menu = { Item: () => <li/> }\n"
                    "export function Page() { return <><UI.Button/><Menu.Item/><motion.div/></> }\n"
                    "export class Own { render() { return <this.Tag/> } }\n",
    },
    "values": {
        "Page.tsx": "function H1() { return <h1/> }\nfunction H2() { return <h2/> }\n"
                    "export function Page({ Icon, big }) {\n"
                    "  const Tag = big ? H1 : H2\n"
                    "  return <><Tag/><Icon/></>\n"
                    "}\n"
                    "export function frame(As) { return <As/> }\n",
    },
    "names of values": {  # a function elsewhere has the name that the value has
        "other.tsx": "export function Tag() { return <i/> }\n",
        "Page.tsx": "export function Page({ big }) { const Tag = big ? 'h1' : 'h2'; return <Tag/> }\n",
    },
    "library": {"Page.tsx": "import { Suspense } from 'react'\nimport { Button } from '@mui/material'\n"
                            "export function Page() { return <Suspense><Button/></Suspense> }\n",
                "adapters/react/index.ts": "export function bind() {}\n"},  # a folder of ours named like React
    "library and a name of ours": {
        "Button.tsx": "export function Button() { return <button/> }\n",
        "Page.tsx": "import { Button } from '@mui/material'\nexport function Page() { return <Button/> }\n",
    },
    "not followed": {
        "components/Card.tsx": "export default function Card() { return <div/> }\n",
        "Page.tsx": "import Logo from './logo.svg'\nimport Away from '@/nowhere/Away'\n"
                    "import Kept from 'components/Card'\n"
                    "export function Page() { return <><Logo/><Away/><Kept/></> }\n",
    },
    "wrapped": {
        "parts.tsx": "import { memo, forwardRef } from 'react'\n"
                     "export const Kept = memo(function Kept() { return <p/> })\n"
                     "export const Box = forwardRef((props, ref) => <p/>)\n"
                     "export default function CartList() { return <ul/> }\n"
                     "export function List() { return <ul/> }\n"
                     "export class Old { render() { return <p/> } }\n",
        "Page.tsx": "import Cart, { Kept, Box, List as L, Old } from './parts'\n"
                    "export function Page() {\n"
                    "  return <><Kept/><Box/><Cart/><L<Row>\n"
                    "    items={[]}/><Old></Old></>\n"
                    "}\n",
    },
    "outside a function": {
        "App.tsx": "export function App() { return <div/> }\n",
        "main.tsx": "import { createRoot } from 'react-dom/client'\nimport { App } from './App'\n"
                    "createRoot(document.body).render(<App/>)\n",
    },
    "twice": {
        "Row.tsx": ROW,
        "Page.tsx": "import { Row } from './Row'\nexport function Page() {\n  return <ul><Row/>\n  <Row/></ul>\n}\n",
    },
    "context": {
        "theme.ts": "import { createContext } from 'react'\nexport const Theme = createContext('light')\n",
        "Page.tsx": "import React, { createContext as made } from 'react'\n"
                    "import { Theme } from './theme'\n"
                    "const Own = React.createContext(1)\nconst Named = made(2)\n"
                    "const Menu = { Provider: () => <li/> }\n"
                    "export function Page() {\n"
                    "  return <Theme.Provider><Own.Consumer><Named.Provider><Menu.Provider/></Named.Provider>"
                    "</Own.Consumer></Theme.Provider>\n"
                    "}\n",
    },
    "calls beside": {
        "Row.tsx": ROW,
        "Page.tsx": "import { createElement } from 'react'\nimport { Row } from './Row'\n"
                    "export function save() {}\n"
                    "export function Page() { save(); createElement(Row); return <button onClick={save}><Row/></button> }\n",
    },
    "itself": {"Tree.tsx": "export function Tree({ nodes }) { return <ul>{nodes.map(n => <Tree {...n}/>)}</ul> }\n"},
}


@unittest.skipUnless(HAS_PARSERS, "needs the tree-sitter parsers")
class Sites(unittest.TestCase):
    def test_the_lines_of_a_use_are_those_of_the_opening_tag(self) -> None:
        code = parse_code("a.tsx", "const a = <Outer x={1}\n  y={2}>\n  <Inner/>\n</Outer>\n", "tsx")
        self.assertEqual([(s.name, s.rel, s.line, s.line_end) for s in code.sites],
                         [("Outer", USES, 1, 2), ("Inner", USES, 3, 3)])


@unittest.skipUnless(HAS_PARSERS, "needs the tree-sitter parsers")
class WithoutAServer(unittest.TestCase):
    server = False

    @classmethod
    def setUpClass(cls) -> None:
        servers = LocalServers() if cls.server else None
        # Each case is a source of its own: what one of them defines is no name of another.
        cls.facts = {
            case: {f.path: f for f in TsFunctionCallReader(servers).read(f"web{at}", files)}
            for at, (case, files) in enumerate(CASES.items())}
        if servers is not None:
            servers.close()

    def uses(self, case: str, rel: str = USES) -> dict[tuple[str, str], object]:
        """(who, name) -> what is used, as (file, name), or why it is open or counted elsewhere."""
        return {(r.from_qualname, r.name): r.target if r.target else r.reason
                for f in self.facts[case].values() for r in f.refs if r.rel == rel}

    def outside(self, case: str) -> int:
        """Components that are of a library: said by the server or the receiver, or by the text."""
        files = self.facts[case].values()
        return sum(f.components_outside for f in files) + sum(
            r.rel == USES and r.reason == NOT_HERE for f in files for r in f.refs)

    def test_a_page_uses_the_list_and_the_list_calls(self) -> None:
        self.assertEqual(self.uses("issue"), {("CartPage", "CartList"): ("CartList.tsx", "CartList")})
        self.assertEqual(self.uses("issue", "calls")[("CartList", "loadCart")], ("api.ts", "loadCart"))
        self.assertNotIn(("CartPage", "CartList"), self.uses("issue", "calls"))

    def test_tags_of_html_and_svg_and_fragments_are_nothing(self) -> None:
        facts = self.facts["tags"]["Page.tsx"]
        self.assertEqual((facts.components_read, [r for r in facts.refs]), (0, []))

    def test_a_component_of_an_object_stays_open_and_one_of_a_library_is_counted(self) -> None:
        found = self.uses("objects")
        self.assertEqual(found.pop(("Page", "Button")), OF_OBJECT)
        self.assertEqual(found.pop(("Page", "Item")), OF_OBJECT)
        self.assertEqual(found.pop(("Own.render", "Tag")), OF_OBJECT)
        self.assertEqual(found, {})
        self.assertEqual(self.outside("objects"), 1)  # motion.div

    def test_a_variable_a_prop_or_a_parameter_is_open(self) -> None:
        for case, keys in (("values", [("Page", "Tag"), ("Page", "Icon"), ("frame", "As")]),
                           ("names of values", [("Page", "Tag")])):
            found = self.uses(case)
            for key in keys:
                with self.subTest(case=case, key=key):
                    self.assertIsInstance(found[key], str)
                    self.assertNotEqual(found[key], NOT_HERE)
            self.assertEqual(self.outside(case), 0)

    def test_a_component_of_a_library_is_counted(self) -> None:
        self.assertEqual(self.outside("library"), 2)
        self.assertEqual([v for v in self.uses("library").values() if v != NOT_HERE], [])

    def test_a_library_component_is_never_joined_to_ours_of_the_same_name(self) -> None:
        found = self.uses("library and a name of ours")
        self.assertEqual([v for v in found.values() if not isinstance(v, str)], [])

    def test_what_the_code_may_hold_but_is_not_followed_is_open(self) -> None:
        found = self.uses("not followed")
        for name in ("Logo", "Away", "Kept"):
            with self.subTest(name):
                value = found[("Page", name)]
                if name == "Kept" and self.server and not isinstance(value, str):
                    continue
                self.assertIsInstance(value, str)
                self.assertNotEqual(value, NOT_HERE)

    def test_wrapped_default_renamed_typed_and_class_components_are_found(self) -> None:
        self.assertEqual(self.uses("wrapped"), {
            ("Page", name): ("parts.tsx", target) for name, target in
            (("Kept", "Kept"), ("Box", "Box"), ("Cart", "CartList"), ("L", "List"), ("Old", "Old"))})

    def test_a_use_outside_every_function_is_of_the_file(self) -> None:
        self.assertEqual(self.uses("outside a function"), {("", "App"): ("App.tsx", "App")})

    def test_two_uses_in_one_function_are_two_places(self) -> None:
        refs = [r for r in self.facts["twice"]["Page.tsx"].refs if r.rel == USES]
        self.assertEqual([(r.line, r.target) for r in refs], [(3, ("Row.tsx", "Row")), (4, ("Row.tsx", "Row"))])

    def test_the_provider_of_a_context_is_of_react(self) -> None:
        found = self.uses("context")
        self.assertEqual(found, {("Page", "Provider"): OF_OBJECT})  # Menu is no context
        self.assertEqual(self.facts["context"]["Page.tsx"].components_outside, 3)

    def test_calls_are_counted_as_before_and_both_kinds_add_up_each_by_itself(self) -> None:
        facts = self.facts["calls beside"]["Page.tsx"]
        self.assertEqual((facts.calls_read, facts.components_read, facts.unaccounted), (3, 1, 0))
        self.assertEqual([(r.name, r.line) for r in facts.refs if r.rel == USES], [("Row", 4)])
        self.assertEqual(sorted(r.name for r in facts.refs if r.rel == "calls"), ["createElement", "save", "save"])

    def test_a_component_that_shows_itself_leads_to_itself(self) -> None:
        self.assertEqual(self.uses("itself"), {("Tree", "Tree"): ("Tree.tsx", "Tree")})


@NEEDS_TS
class WithTheServer(WithoutAServer):
    server = True


WEB = {
    "src/CartPage.tsx": "import { CartList } from './CartList'\n"
                        "export function CartPage() { return <main><CartList/></main> }\n",
    "src/CartList.tsx": "import { loadCart } from './api'\n"
                        "export function CartList() {\n  loadCart()\n  return <ul></ul>\n}\n",
    "src/api.ts": "export function loadCart() {\n  return fetch('/api/cart')\n}\n",
    "src/Tree.tsx": "export function Tree({ nodes }) { return <ul>{nodes.map(n => <Tree {...n}/>)}</ul> }\n",
    "src/Slot.tsx": "export function Slot({ As, Icon }) {\n  return <As>\n  <Icon/></As>\n}\n",
    "src/Lib.tsx": "import { Button } from '@mui/material'\nexport function Lib() { return <Button/> }\n",
}
LIST_ALONE = "import { loadCart } from './api'\nexport function CartList() {\n  loadCart()\n  return <ul></ul>\n}\n"
PAGE_WITHOUT = "export function CartPage() { return <main></main> }\n"
EDGE = ("fn.web/src/CartPage.tsx::CartPage", "fn.web/src/CartList.tsx::CartList")


@unittest.skipUnless(HAS_PARSERS, "needs the tree-sitter parsers")
class InAKnowledgeBase(unittest.TestCase):
    def pack(self) -> Path:
        return ROOT / "packs" / "code-repo"

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb, self.web = self.root / "kb", self.root / "web"
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(self.root / "cache")))
        self.enterContext(mock.patch.object(map_cli, "LocalServers", lambda **_: StandIn({}, {})))
        for module in (map_cli, check):
            self.enterContext(mock.patch.object(module, "pinned_versions", lambda: PINNED))
        self.cli(init.main, "--pack", str(self.pack()))
        self.web.mkdir()
        git(self.web, "init", "-b", "main")
        commit(self.web, WEB)
        self.cli(add_source.main, "web", "../web", "--kind", "code", "--branch", "main")

    def cli(self, main, *args: str, code: int = 0) -> str:
        done = run(main, *args, "--kb", str(self.kb))
        self.assertEqual(done[0], code, done)
        return done[1] + done[2]

    def rows(self):
        return WikiCodec().read(str(self.kb / "dumps"))

    def edges(self, rel: str) -> set[tuple[str, str]]:
        return {(e["src"], e["dst"]) for e in self.rows().table("edge") if e["rel"] == rel}

    def gap(self) -> list[dict]:
        rows = [json.loads(n["attrs_json"]) for n in self.rows().table("node") if n["type"] == "gap"]
        return [a for a in rows if a["rel"] == USES]

    def test_the_uses_are_drawn_counted_and_the_open_ones_are_one_gap(self) -> None:
        out = self.cli(map_cli.main)
        self.assertEqual(self.edges(USES), {EDGE})
        self.assertNotIn(EDGE, self.edges("calls"))
        self.assertIn("components inside web: 2 linked, 2 open, 1 of libraries", out)
        self.assertNotIn("NOTE map", out)
        gap, = self.gap()
        self.assertEqual((gap["reason"], gap["waits"], gap["state"]), ("component-unresolved", 2, "open"))
        status = self.cli(map_cli.main, "--status")
        self.assertIn("| calls 1 | components 1 |", status)
        self.assertIn("component-unresolved=2", status)

    def test_an_open_use_may_hide_a_way_to_a_table(self) -> None:
        self.cli(map_cli.main)
        out = self.cli(ddl.main, "--touched-by", "CartPage", "--json")
        self.assertIn("component-unresolved", [g["reason"] for g in json.loads(out)["gaps"]])

    def direct(self, question: str) -> str:
        """The part of the answer that lists the relations of what was asked by name."""
        return self.cli(answer.main, question).partition("## 1a.")[2].partition("\n## 2.")[0]

    def test_a_list_of_users_says_there_may_be_more_while_a_tag_is_open(self) -> None:
        self.cli(map_cli.main)
        self.cli(build.main)
        # `<As/>` and `<Icon/>` of Slot.tsx may show any component, so also one that nothing is seen to show.
        for question in ("CartList 어디서 써?", "누가 CartList를 불러?", "누가 CartPage를 불러?", "CartPage 어디서 써?"):
            with self.subTest(question):
                listed = self.direct(question)
                self.assertEqual(listed.count("정하지 못한 곳이 2곳 있습니다. 더 있을 수 있습니다: `web:src/Slot.tsx:"), 1, listed)
        self.assertNotIn("더 있을 수 있습니다", self.direct("누가 loadCart를 불러?"))  # a plain function: no tag calls it

    def test_a_class_that_no_tag_can_name_is_answered_as_before(self) -> None:
        commit(self.web, {"tools/store.py": "class CartStore:\n    pass\n\n\ndef use():\n    CartStore()\n"})
        self.cli(map_cli.main)
        self.cli(build.main)
        listed = self.direct("누가 CartStore를 불러?")
        self.assertIn("tools/store.py::use", listed)
        self.assertNotIn("더 있을 수 있습니다", listed)

    def test_without_an_open_tag_nothing_more_is_said(self) -> None:
        commit(self.web, {"src/Slot.tsx": "export function Slot() { return <p/> }\n"})
        self.cli(map_cli.main)
        self.cli(build.main)
        for question in ("CartList 어디서 써?", "누가 CartList를 불러?", "누가 CartPage를 불러?"):
            with self.subTest(question):
                listed = self.direct(question)
                self.assertTrue(listed)
                self.assertNotIn("더 있을 수 있습니다", listed)

    def test_a_tag_that_is_taken_out_takes_its_relation_with_it(self) -> None:
        self.cli(map_cli.main)
        commit(self.web, {"src/CartPage.tsx": PAGE_WITHOUT, "src/Slot.tsx": "export function Slot() { return <p/> }\n"})
        self.cli(map_cli.main)
        self.assertEqual(self.edges(USES), set())
        self.assertEqual(self.gap(), [])

    def test_the_questions_of_a_person(self) -> None:
        self.cli(map_cli.main)
        self.cli(build.main)
        used = self.cli(answer.main, "CartList 어디서 써?")
        self.assertIn("이 부품을 사용하는 곳 (`uses_component`): 1개", used)
        self.assertIn("fn.web/src/CartPage.tsx::CartPage", used)
        self.assertNotIn("(`writes`): 0개", used)
        calls = self.cli(answer.main, "누가 CartList를 불러?")
        self.assertIn("fn.web/src/CartPage.tsx::CartPage", calls)
        self.assertNotIn("(`calls`): 0개", calls)
        page = self.cli(answer.main, "CartPage는 어떤 API를 불러?")
        self.assertIn("fn.web/src/CartList.tsx::CartList", page)



class WithAPackOfOnesOwn(InAKnowledgeBase):
    """A pack copied before code had this relation."""

    def pack(self) -> Path:
        own = self.root / "own-code"
        shutil.copytree(ROOT / "packs" / "code-repo", own)
        types = own / "types.toml"
        head, _, tail = types.read_text(encoding="utf-8").partition("[rels.uses_component]")
        types.write_text(head + tail[tail.index("# A method"):], encoding="utf-8")
        return own

    def test_it_keeps_working_and_is_told_what_is_left_out(self) -> None:
        out = self.cli(map_cli.main)
        self.assertEqual(self.edges(USES), set())
        self.assertEqual(self.gap(), [])
        self.assertIn("NOTE map", out)
        self.assertIn("[rels.uses_component]", out)
        self.assertTrue(self.edges("calls"))

    test_the_uses_are_drawn_counted_and_the_open_ones_are_one_gap = None
    test_an_open_use_may_hide_a_way_to_a_table = None
    test_a_tag_that_is_taken_out_takes_its_relation_with_it = None
    test_the_questions_of_a_person = None
    test_a_list_of_users_says_there_may_be_more_while_a_tag_is_open = None
    test_without_an_open_tag_nothing_more_is_said = None
    test_a_class_that_no_tag_can_name_is_answered_as_before = None


@unittest.skipUnless(HAS_PARSERS, "needs the tree-sitter parsers")
class WithTheWaysAndTheDesigns(unittest.TestCase):
    def test_a_way_from_a_page_goes_through_its_components(self) -> None:
        edges = [("page", USES, "list"), ("list", "calls", "load"), ("load", "requests", "route"),
                 ("route", "routes", "handler"), ("handler", "reads", "table")]
        found, visited = reach(["page"], Near(edges))
        self.assertEqual([h.rel for h in found["reads", "table"]], [USES, "calls", "requests", "routes", "reads"])
        self.assertEqual(reach(["table"], Near(edges))[1], {"table"})  # one way: from the user to what is used

    def test_a_screen_takes_a_component_by_hand_and_code_takes_none(self) -> None:
        loader = TomlPackLoader()
        packs = [loader.load(str(ROOT / "packs" / name)) for name in ("code-repo", "ui-design")]
        rel = merge_packs(packs, loader.catalogue()).rels[USES]
        self.assertEqual((rel.pairs["screen", "component"], rel.pairs["function", "function"]), ("", "tool"))
        self.assertFalse(rel.allows("screen", "function") or rel.allows("function", "component"))


if __name__ == "__main__":
    unittest.main()

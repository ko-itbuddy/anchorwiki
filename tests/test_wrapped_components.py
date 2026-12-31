"""Components that React gets through `memo` and `forwardRef` are definitions, with and without a server."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.adapters.call_graph.reader import NOT_A_FUNCTION, TsFunctionCallReader  # noqa: E402
from gungye_wiki.adapters.call_graph.sites import parse_code  # noqa: E402
from gungye_wiki.adapters.lsp.pool import LocalServers  # noqa: E402
from gungye_wiki.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from gungye_wiki.domain.route_map import MapConfig  # noqa: E402
from tests.test_lsp import HAS_PARSERS, NEEDS_TS, _ready  # noqa: E402

CARD = "src/Card.tsx"
FORMS = {
    "memo of an arrow": ("import { memo } from 'react'\nexport const Card = memo((p) => { pay() })\n", "Card"),
    "memo of a function with the same name":
        ("import { memo } from 'react'\nexport const Card = memo(function Card(p) { pay() })\n", "Card"),
    "memo of a function with another name":
        ("import { memo } from 'react'\nexport const Card = memo(function Inner(p) { pay() })\n", "Card"),
    "forwardRef": ("import { forwardRef } from 'react'\n"
                   "export const Card = forwardRef<A, B>((p, ref) => { pay() })\n", "Card"),
    "one in the other, by the name of React":
        ("import React from 'react'\nexport const Card = React.memo(React.forwardRef(function In(p, r) { pay() }))\n",
         "Card"),
    "all of React under a name": ("import * as R from 'react'\nexport const Card = R.memo(() => { pay() })\n", "Card"),
    "memo under another name":
        ("import { memo as kept } from 'react'\nexport const Card = kept(() => { pay() })\n", "Card"),
    "said to be of a type":
        ("import { memo } from 'react'\nexport const Card = memo((p) => { pay() }) as typeof Other\n", "Card"),
    "memo of a component of this file":
        ("import { memo } from 'react'\nfunction Plain(p) { pay() }\nexport const Card = memo(Plain)\n", "Plain"),
    "memo of memo of a component":
        ("import { memo } from 'react'\nfunction Plain(p) { pay() }\nconst Once = memo(Plain)\n"
         "export const Card = memo(Once)\n", "Plain"),
}
USE = "import { Card } from './Card'\nexport function page() { Card({}) }\n"
PAY = "function pay() {}\n"
NO_WRAPPER = (
    "import { memo } from './cache'\nexport const Card = memo(() => { pay() })\n",
    "function memo(f) { return f }\nexport const Card = memo(() => { pay() })\n",
    "import { observer } from 'mobx-react'\nexport const Card = observer(() => { pay() })\n",
    "import { memo } from 'react'\nexport const Card = memo(observer(() => { pay() }))\n",
    "import { useCallback } from 'react'\nexport const Card = useCallback(() => { pay() }, [])\n",
    "import { memo } from 'react'\nexport const Card = tool.memo(() => { pay() })\n",
)
# Each case is a folder of its own in one project, so that a server starts once.
CASES = {
    **{form: {"Card.tsx": source + PAY, "page.tsx": USE} for form, (source, _) in FORMS.items()},
    **{f"no wrapper {n}": {"Card.tsx": source + PAY, "page.tsx": USE} for n, source in enumerate(NO_WRAPPER)},
    "from another file": {
        "Plain.tsx": "export function Plain() {}\n",
        "Card.tsx": "import { memo } from 'react'\nimport { Plain } from './Plain'\nexport default memo(Plain)\n",
        "Tile.tsx": "import { memo } from 'react'\nimport { Plain as Bare } from './Plain'\n"
                    "const Tile = memo(Bare)\nexport { Tile as Square }\n",
        "page.tsx": "import Any from './Card'\nimport { Square } from './Tile'\n"
                    "export function page() { Any({}); Square({}) }\n",
    },
    "named by the default export": {
        "Card.tsx": "import { memo } from 'react'\nexport default memo(function Whole() { pay() })\n" + PAY,
        "page.tsx": "import Any from './Card'\nexport function page() { Any({}) }\n",
    },
    "a function inside": {
        "Card.tsx": "import { memo } from 'react'\nexport const Card = memo(() => {\n"
                    "  const save = () => { pay() }\n  save()\n})\n" + PAY,
    },
    "its own name": {
        "Card.tsx": "import { memo } from 'react'\nexport function Branch() {}\n"
                    "export const Tree = memo(function Branch() { Branch() })\n"
                    "export const Leaf = memo(function Leaves() { Leaves() })\n"
                    "export const Root = memo(function Deep() { const Deep = () => {}; Deep() })\n",
    },
    "nowhere here": {
        "Card.tsx": "import { memo } from 'react'\nimport { Button } from 'elsewhere'\n"
                    "export const Card = memo(Button)\nexport const Round = memo(Round)\n",
        "page.tsx": "import { Card, Round } from './Card'\nexport function page() { Card({}); Round({}) }\n",
    },
    "a parameter": {
        "Card.tsx": "import { memo } from 'react'\nexport function make(Plain) {\n"
                    "  const Card = memo(Plain)\n  Card({})\n}\n",
    },
}
FOLDERS = {case: f"src/c{number}" for number, case in enumerate(CASES)}


@unittest.skipUnless(HAS_PARSERS, "needs the tree-sitter parsers")
class WithoutAServer(unittest.TestCase):
    @classmethod
    def servers(cls) -> LocalServers | None:
        return None

    @classmethod
    def setUpClass(cls) -> None:
        servers = cls.servers()
        files = {f"{FOLDERS[case]}/{name}": text for case, own in CASES.items() for name, text in own.items()}
        cls.refs = {file.path: file.refs for file in TsFunctionCallReader(servers).read("web", files)}
        if servers is not None:
            servers.close()

    def calls(self, case: str) -> dict[tuple[str, str], object]:
        """(caller, name) -> what is called, as (file, name), or the reason why it is open."""
        folder = FOLDERS[case] + "/"
        return {
            (x.from_qualname, x.name): (x.target[0].removeprefix(folder), x.target[1]) if x.target else x.reason
            for path, refs in self.refs.items() if path.startswith(folder) for x in refs}

    def test_each_form_is_a_definition_and_is_found_by_its_users(self) -> None:
        for form, (_, name) in FORMS.items():
            with self.subTest(form):
                self.assertEqual(self.calls(form)[("page", "Card")], ("Card.tsx", name))
                self.assertEqual(self.calls(form)[(name, "pay")], ("Card.tsx", "pay"))

    def test_the_wrapped_component_may_come_from_another_file_and_go_out_as_default(self) -> None:
        found = self.calls("from another file")
        self.assertEqual(found[("page", "Any")], ("Plain.tsx", "Plain"))
        self.assertEqual(found[("page", "Square")], ("Plain.tsx", "Plain"))

    def test_a_function_that_only_the_default_export_names_keeps_its_own_name(self) -> None:
        found = self.calls("named by the default export")
        self.assertEqual(found[("page", "Any")], ("Card.tsx", "Whole"))
        self.assertEqual(found[("Whole", "pay")], ("Card.tsx", "pay"))

    def test_a_function_inside_has_the_name_of_the_component_before_its_own(self) -> None:
        found = self.calls("a function inside")
        self.assertEqual(found[("Card", "save")], ("Card.tsx", "Card.save"))
        self.assertEqual(found[("Card.save", "pay")], ("Card.tsx", "pay"))

    def test_the_inner_name_means_the_component_unless_something_inside_has_it(self) -> None:
        found = self.calls("its own name")
        self.assertEqual(found[("Tree", "Branch")], ("Card.tsx", "Tree"))
        self.assertEqual(found[("Leaf", "Leaves")], ("Card.tsx", "Leaf"))
        self.assertEqual(found[("Root", "Deep")], ("Card.tsx", "Root.Deep"))

    def test_other_functions_of_that_name_are_left_alone(self) -> None:
        for number, source in enumerate(NO_WRAPPER):
            with self.subTest(source):
                self.assertNotIn("Card", {d.symbol.qualname for d in parse_code(CARD, source, "tsx").definitions})
                self.assertIsInstance(self.calls(f"no wrapper {number}").get(("page", "Card"), ""), str)

    def test_a_component_that_is_nowhere_here_ends_and_stays_open(self) -> None:
        found = self.calls("nowhere here")
        self.assertIsInstance(found.get(("page", "Card"), ""), str)
        self.assertIsInstance(found[("page", "Round")], str)

    def test_what_a_parameter_holds_is_no_component(self) -> None:
        self.assertIsInstance(self.calls("a parameter")[("make", "Card")], str)


@NEEDS_TS
class WithTheServer(WithoutAServer):
    @classmethod
    def servers(cls) -> LocalServers | None:
        return LocalServers()

    def test_a_parameter_is_said_to_be_no_function(self) -> None:
        self.assertEqual(self.calls("a parameter")[("make", "Card")], NOT_A_FUNCTION)


@unittest.skipUnless(HAS_PARSERS, "needs the tree-sitter parsers")
class RequestsInside(unittest.TestCase):
    def test_a_request_belongs_to_the_component_around_it(self) -> None:
        source = (
            "import React, { memo, forwardRef } from 'react'\n"
            "export const A = memo(() => { fetch('/api/a') })\n"
            "export const B = memo(function Inner() { fetch('/api/b') })\n"
            "export const C = React.memo(forwardRef((p, ref) => {\n  const save = () => { fetch('/api/c') }\n}))\n"
            "export default memo(function Whole() {\n  fetch('/api/d')\n})\n"
            "export const E = other(() => { fetch('/api/e') })\n")
        read = TsCallReader().read("web", {CARD: source}, MapConfig())
        self.assertEqual(
            {c.path[-1]: (c.function, c.function_lines) for c in read.calls},
            {"a": ("A", (2, 2)), "b": ("B", (3, 3)), "c": ("C.save", (5, 5)), "d": ("Whole", (7, 9)), "e": ("", (0, 0))})
        lines = {d.symbol.qualname: (d.symbol.line, d.symbol.line_end)
                 for d in parse_code(CARD, source, "tsx").definitions}
        self.assertEqual({n: lines[n] for n in ("A", "B", "C.save", "Whole")},
                         {"A": (2, 2), "B": (3, 3), "C.save": (5, 5), "Whole": (7, 9)})


if __name__ == "__main__":
    unittest.main()

"""Object type arguments on tagged templates in both TypeScript grammars."""

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401
from gungye_wiki.adapters.call_graph.reader import TsFunctionCallReader
from gungye_wiki.adapters.lsp.value_tree import _typescript
from gungye_wiki.adapters.route_map.syntax import ParseFailed, has_syntax_error, parse, parse_loosely
from gungye_wiki.adapters.route_map.ts_calls import TsCallReader
from gungye_wiki.adapters.table_access.mongoose_names import _is_damaged
from gungye_wiki.adapters.table_access.texts_in_code import _of_tree
from gungye_wiki.adapters.table_access.typescript import TypeScriptTableReader
from gungye_wiki.domain.route_map import MapConfig


@unittest.skipUnless(importlib.util.find_spec("tree_sitter_typescript"), "parsers missing")
class TestStyledTemplates(unittest.TestCase):
    def test_readers(self) -> None:
        for grammar, file in (("tsx", "a.tsx"), ("typescript", "a.ts")):
            for tag in (
                "styled.View<{ h: number }>", "styled(View)<{ h: number }>",
                "styled.View.attrs({})<{ h: number }>", "css<{ h: number }>",
                "styled.View<Props>", "styled(View)<Props>", "styled.View<Props & { h: number }>",
            ):
                with self.subTest(grammar=grammar, tag=tag):
                    source = f"const mongoose = {tag}`height: 1px;`; function go() {{ fetch('/ok'); }}"
                    files = {file: source}
                    parse(grammar, source)
                    self.assertFalse(TsCallReader().read("s", files, MapConfig()).unread)
                    facts, = TsFunctionCallReader().read("s", files)
                    self.assertFalse(facts.error)
                    self.assertTrue(facts.symbols)
                    self.assertEqual(TypeScriptTableReader().read(files).files, 1)
                    self.assertIsNotNone(_of_tree(grammar, source.encode(), True))
                    self.assertFalse(_is_damaged(file, source))
                    self.assertIsNotNone(_typescript(file, source))

    def test_real_errors_survive(self) -> None:
        styled = "const a = css<{ h: number }>`a`;"
        for grammar in ("tsx", "typescript"):
            for source in ("const = 3;", "css`x", "foo(1;", "{", styled + "const = 3;", styled + "css`${x + }`;"):
                with self.subTest(grammar=grammar, source=source), self.assertRaises(ParseFailed):
                    parse(grammar, source)
            root = parse_loosely(grammar, styled.encode())
            for other in ("java", "php"):
                self.assertTrue(has_syntax_error(other, root))


if __name__ == "__main__":
    unittest.main()

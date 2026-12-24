"""Outside values: entities of a page are read by Python's own library; `kag.yaml` refuses what our reader would read wrongly.

Also: the two route readers of `:name` addresses cut them by one function.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.reader.config import load_models_config  # noqa: E402
from kagkit.adapters.route_map import express_routes, nest_routes  # noqa: E402
from kagkit.application.config_uc import load_effective_kag_config  # noqa: E402
from kagkit.domain.confluence_md import confluence_storage_to_markdown  # noqa: E402
from kagkit.domain.route_map import PARAM  # noqa: E402
from kagkit.domain.yaml_config import dump_simple_yaml, parse_simple_yaml  # noqa: E402


def _text(xhtml: str) -> str:
    return confluence_storage_to_markdown(xhtml)[0].strip()


class TestEntitiesOfAPage(unittest.TestCase):
    def test_every_name_of_html_is_read(self) -> None:
        self.assertEqual(_text("<p>&Zcaron; &frac12; x&sup2; &alpha;</p>"), "\u017d \u00bd x\u00b2 \u03b1")

    def test_a_space_that_does_not_break_is_a_plain_space(self) -> None:
        self.assertEqual(_text("<p>a&nbsp;b&#160;c&#xA0;d&NonBreakingSpace;e\u00a0f</p>"), "a b c d e f")

    def test_only_a_whole_name_with_its_semicolon_is_read(self) -> None:
        for as_written in ("see ?a=1&copy=2", "a &copy b", "&notit; and &copyx;", "&nosuchname;"):
            self.assertEqual(_text(f"<p>{as_written}</p>"), as_written)

    def test_each_entity_is_read_once(self) -> None:
        self.assertEqual(_text("<p>&amp;lt; &amp;frac12; &amp;#65;</p>"), "&lt; &frac12; &#65;")

    def test_a_number_means_the_character_of_that_number(self) -> None:
        self.assertEqual(_text("<p>&#65;&#x41;&#8364;</p>"), "AA\u20ac")
        self.assertEqual(_text("<p>a&#128;b&#1;c</p>"), "a\x80b\x01c")
        self.assertEqual(_text("<p>&#0; &#xD800; &#1114112;</p>"), "&#0; &#xD800; &#1114112;")


class TestShapesOfKagYamlThatWouldBeReadWrongly(unittest.TestCase):
    def assert_refused(self, text: str, line: int, advice: str) -> None:
        with self.assertRaises(ValueError) as caught:
            parse_simple_yaml(text, "kb/kag.yaml")
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"kb/kag.yaml line {line}: "), message)
        self.assertIn(advice, message)
        self.assertNotIn("invented", message)

    def test_two_quotes_inside_single_quotes(self) -> None:
        for text, line in (("a:\n  b: 'invented''s'\n", 2), ("a:\n  - 'invented''s'\n", 2), ("a: [x, 'invented''s']\n", 1)):
            self.assert_refused(text, line, "double quotes")

    def test_a_mapping_in_braces(self) -> None:
        for text, line in (("# c\n\na: {invented: 1, c: 2}\n", 3), ("a: [{invented: 1}]\n", 1), ("a:\n  - {invented: 1}\n", 2), ("a: {}\n", 1)):
            self.assert_refused(text, line, "one 'name: value' per line")

    def test_a_quoted_name_with_a_colon(self) -> None:
        for text, line in (("a:\n  'invented:b': 1\n", 2), ('"invented: b": 1\n', 1), ("':invented': 1\n", 1)):
            self.assert_refused(text, line, "without quotes and without ':'")

    def test_an_alias(self) -> None:
        for text, line in (("a: *invented\n", 1), ("a:\n  - *invented\n", 2), ("a: [x, *invented]\n", 1)):
            self.assert_refused(text, line, "Write the value itself")

    def test_the_same_signs_as_text_are_read(self) -> None:
        text = "a: '{x}'\nb: \"*x\"\nc: \"it''s\"\nd: it''s\ne: ''\nf: x{2}\ng: 5 * 3\n'h': 1\n"
        self.assertEqual(
            parse_simple_yaml(text),
            {"a": "{x}", "b": "*x", "c": "it''s", "d": "it''s", "e": "", "f": "x{2}", "g": "5 * 3", "'h'": 1},
        )

    def test_what_is_written_is_read_back(self) -> None:
        data = {"a": "{x}", "b": "*x", "c": "it''s", "d": ["{y}", "*y"]}
        self.assertEqual(parse_simple_yaml(dump_simple_yaml(data)), data)

    def test_the_file_is_named_by_its_path_wherever_it_is_loaded(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "kag.yaml"
            path.write_text("models:\n  reader_backend: ollama\n  ollama_model: *invented\n", encoding="utf-8")
            expected = f"{path} line 3: "
            for load in (lambda: load_effective_kag_config(LocalFS(ROOT), str(path)),
                         lambda: load_effective_kag_config(LocalFS(ROOT), str(ROOT / "kag.yaml"), str(path)),
                         # no other reader takes its place without a word
                         lambda: load_models_config(Path(folder))):
                with self.assertRaises(ValueError) as caught:
                    load()
                self.assertIn(expected, str(caught.exception))


class TestAddressWithColonParameters(unittest.TestCase):
    def test_express_and_nest_cut_it_by_the_same_function(self) -> None:
        from kagkit.adapters.route_map.colon_address import colon_segments

        for reader in (express_routes, nest_routes):
            self.assertIs(reader.colon_segments, colon_segments)
        self.assertEqual(colon_segments("/items/:id(\\d+)/parts"), ("items", PARAM, "parts"))
        for part_of_a_piece_or_several in ("/a/*", "/a/:id?", "/file-:name", "/a/{b}", "/a/:path+"):
            self.assertIsNone(colon_segments(part_of_a_piece_or_several), part_of_a_piece_or_several)


if __name__ == "__main__":
    unittest.main()

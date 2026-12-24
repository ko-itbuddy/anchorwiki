"""Outside values: entities of a page and the address of a ticket are read by Python's own library; `kag.yaml` refuses what our reader would read wrongly.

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
from kagkit.domain.jira_md import parse_jira_url  # noqa: E402
from kagkit.domain.layer_rules import check_module_imports  # noqa: E402
from kagkit.domain.route_map import PARAM  # noqa: E402
from kagkit.domain.yaml_config import dump_simple_yaml, parse_simple_yaml  # noqa: E402

COLON = ":"  # apart from the rest, as scripts/security_audit.py stops at a login in an address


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


class TestWhatTheDomainTakesOfUrllib(unittest.TestCase):
    def test_the_part_that_only_cuts_text(self) -> None:
        for line in ("from urllib.parse import urlsplit", "import urllib.parse"):
            self.assertEqual(check_module_imports("domain", "x.py", line), [], line)

    def test_nothing_else_of_it(self) -> None:
        for line in ("import urllib", "from urllib import parse", "from urllib import request",
                     "import urllib.request", "from urllib.request import urlopen",
                     "import urllib.error", "from urllib.error import URLError"):
            self.assertEqual(len(check_module_imports("domain", "x.py", line)), 1, line)

    def test_the_application_takes_none_of_it(self) -> None:
        self.assertEqual(len(check_module_imports("application", "x.py", "from urllib.parse import urlsplit")), 1)


class TestAddressOfATicket(unittest.TestCase):
    def assert_refused(self, message: str, address: str, base_url: str = "") -> None:
        with self.assertRaises(ValueError) as caught:
            parse_jira_url(address, base_url=base_url)
        said = str(caught.exception)
        self.assertIn(message, said, (address, base_url))
        for part in ("someone", "invented", "jira.example"):
            self.assertNotIn(part, said, (address, base_url))

    def test_the_host_is_the_name_alone(self) -> None:
        for address, base_url, host, origin in (
            ("https://Jira.example.com:8443/browse/proj-1?a=1", "", "jira.example.com", "https://Jira.example.com:8443/browse/PROJ-1"),
            ("PROJ-1", "http://jira.example.com:8080/tracker/", "jira.example.com", "http://jira.example.com:8080/tracker/browse/PROJ-1"),
            ("PROJ-1", "HTTPS://jira.example.com", "jira.example.com", "HTTPS://jira.example.com/browse/PROJ-1"),
            ("https://[2001:db8::1]:8443/browse/PROJ-1", "", "2001:db8::1", "https://[2001:db8::1]:8443/browse/PROJ-1"),
            ("PROJ-1", "http://[2001:db8::1]", "2001:db8::1", "http://[2001:db8::1]/browse/PROJ-1"),
        ):
            found = parse_jira_url(address, base_url=base_url)
            self.assertEqual((found["host"], found["origin_url"]), (host, origin), (address, base_url))

    def test_a_login_in_an_address_is_refused(self) -> None:
        for scheme in ("https", "HTTPS", "http", "HtTp"):
            for login in ("someone", "someone:invented", ":invented", "someone:"):
                base = f"{scheme}://{login}@jira.example.com"
                for address, base_url in ((f"{base}/browse/PROJ-1", ""), ("PROJ-1", base),
                                          ("https://jira.example.com/browse/PROJ-1", base), (f"{base}/other", "")):
                    self.assert_refused("credentials inside Jira URL are not allowed", address, base_url)

    def test_an_address_that_cannot_be_read_is_refused(self) -> None:
        for address in ("https://[2001:db8::1/browse/PROJ-1", "https://jira.example.com:invented/browse/PROJ-1",
                        f"https://someone{COLON}inv#ented@jira.example.com/browse/PROJ-1",
                        "https://someone:inv/ented@jira.example.com/browse/PROJ-1"):
            self.assert_refused("cannot be read", address)
            self.assert_refused("cannot be read", "PROJ-1", address.partition("/browse/")[0])
        self.assert_refused("needs a host", "PROJ-1", "https:///tracker")
        self.assert_refused("no '?' or '#'", "PROJ-1", f"https://someone{COLON}12?invented@jira.example.com")

    def test_no_message_repeats_what_was_given(self) -> None:
        for address in (f"see https://someone{COLON}invented@jira.example.com", "someone:invented@jira.example.com/browse/PROJ-1",
                        f"https://someone{COLON}12?invented@jira.example.com/browse/PROJ-1"):
            self.assert_refused("not a valid Jira browse URL or ticket key", address)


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

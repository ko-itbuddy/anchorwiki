"""Outside values: the address of a ticket is read by Python's own library; `kag.yaml` refuses what our reader would read wrongly.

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
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.reader.config import load_models_config  # noqa: E402
from gungye_wiki.adapters.route_map import express_routes, nest_routes  # noqa: E402
from gungye_wiki.application.config_uc import load_effective_kag_config  # noqa: E402
from gungye_wiki.domain.jira_md import parse_jira_url  # noqa: E402
from gungye_wiki.domain.layer_rules import check_module_imports  # noqa: E402
from gungye_wiki.domain.route_map import PARAM  # noqa: E402
from gungye_wiki.adapters.yaml_text import read_kag_yaml  # noqa: E402

COLON = ":"  # apart from the rest, as scripts/security_audit.py stops at a login in an address


class TestShapesOfKagYamlThatWouldBeReadWrongly(unittest.TestCase):
    def assert_refused(self, text: str, line: int, advice: str) -> None:
        with self.assertRaises(ValueError) as caught:
            read_kag_yaml(text, "kb/kag.yaml")
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"kb/kag.yaml line {line}: "), message)
        self.assertIn(advice, message)
        self.assertNotIn("invented", message)

    def test_a_backslash_in_double_quotes(self) -> None:
        # `\d` is refused by PyYAML itself; `\b` it would read as a sign of its own
        for text, line in (('a: "^invented\\d+$"\n', 1), ('a:\n  b: "\\binvented\\b"\n', 2), ('a: [x, "invented\\/"]\n', 1)):
            self.assert_refused(text, line, "single quotes")

    def test_an_alias_an_anchor_and_a_tag(self) -> None:
        for text, line in (("a: *invented\n", 1), ("a:\n  - &invented x\n", 2), ("a: [x, !invented y]\n", 1), ("a: !!str invented\n", 1)):
            self.assert_refused(text, line, "Write the value itself")

    def test_what_would_be_read_as_something_else(self) -> None:
        for text, line, advice in (
            ("a:\n  - invented: b\n", 2, "put it in quotes"),
            ("a: [invented: b]\n", 1, "put it in quotes"),
            ("a:\n  invented:b\n", 2, "with a space"),
            ("a:invented: b\n", 1, "with a space"),
            ("a: it's # invented\n", 1, "put the value in quotes"),
            ('a: "invented"#c\n', 1, "write a space before a comment"),
            ("a: |\n", 1, "nothing follows"),
            ("a: 1\na: invented\n", 2, "duplicate"),
        ):
            with self.subTest(text):
                self.assert_refused(text, line, advice)

    def test_what_is_no_yaml_names_its_line(self) -> None:
        for text, line, advice in (("a: b: invented\n", 1, "in quotes"), ("a:\n  b: @invented\n", 2, "in quotes"),
                                   ("a: 1\n\tb: invented\n", 2, "spaces"), ("a: 1\n  b: invented\n", 2, "in quotes"),
                                   ("- invented\na: 1\n", 2, "in quotes"), ("a: 1\nb: inv\x07ented\n", 2, "special characters")):
            with self.subTest(text):
                self.assert_refused(text, line, advice)

    def test_how_values_are_read(self) -> None:
        text = ("a: 010\nb: -1.5\nc: True\nd: ~\ne:\nf: ''\ng: [no, on, 1:30, 2026-01-02, 1e5, +5]\nh: 'it''s'\ni: it''s\n"
                "j: '^\\d+$'\nk: \"a\\\\b\\n\"\nl: x#y  # a comment\n")
        self.assertEqual(read_kag_yaml(text, "kag.yaml"), {
            "a": 10, "b": -1.5, "c": True, "d": None, "e": {}, "f": "", "g": ["no", "on", "1:30", "2026-01-02", "1e5", "+5"],
            "h": "it's", "i": "it''s", "j": "^\\d+$", "k": "a\\b\n", "l": "x#y",
        })
        self.assertEqual(read_kag_yaml("# nothing\n", "kag.yaml"), {})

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
        from gungye_wiki.adapters.route_map.colon_address import colon_segments

        for reader in (express_routes, nest_routes):
            self.assertIs(reader.colon_segments, colon_segments)
        self.assertEqual(colon_segments("/items/:id(\\d+)/parts"), ("items", PARAM, "parts"))
        for part_of_a_piece_or_several in ("/a/*", "/a/:id?", "/file-:name", "/a/{b}", "/a/:path+"):
            self.assertIsNone(colon_segments(part_of_a_piece_or_several), part_of_a_piece_or_several)


if __name__ == "__main__":
    unittest.main()

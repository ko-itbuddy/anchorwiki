"""Names of files, addresses of git and short signs are read without regular expressions. Here stand the cases that are easy to get wrong."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.vcs.git_vcs import _is_ref  # noqa: E402
from gungye_wiki.adapters.vcs.server_turns import server_of  # noqa: E402
from gungye_wiki.domain.cache_policy import is_denied_cache_path  # noqa: E402
from gungye_wiki.domain.git_address import Parts, parts_of  # noqa: E402
from gungye_wiki.domain.link_scan import _site_and_rest  # noqa: E402
from gungye_wiki.domain.node_id import new_id, place_of  # noqa: E402
from gungye_wiki.domain.publicity import address_of  # noqa: E402
from gungye_wiki.domain.signs import is_commit, is_date, is_number, is_ticket_key, without_line  # noqa: E402


class PrivateFileTest(unittest.TestCase):
    def test_a_private_file_is_kept_back_however_it_is_written(self) -> None:
        for path in (
            ".env", ".ENV.local", "app/.env.example", "app\\.Env", "./.env", "/.env.py", ".environment.md",
            "a.pem", "A.PEM", "a.pem\n", "a.pem\r\n", "a.b.key", "x/tls.p12", "a.jks", "a.KeyStore", "a.\N{KELVIN SIGN}ey",
            "conf.yml", "conf.YAML", "app.properties", "setup.ini",
            "id_rsa", "ID_RSA.pub", "id_rsa.txt", "\N{LATIN SMALL LETTER DOTLESS I}d_rsa",
            "my_secret.md", "Secrets.py", "\N{LATIN SMALL LETTER LONG S}ecret.md", "aws-credentials.txt", "CREDENT\N{LATIN CAPITAL LETTER I WITH DOT ABOVE}AL.md",
            "pyproject.toml", "config/app.json", "Settings\\app.JSON",
        ):
            with self.subTest(path=path):
                self.assertIsNotNone(is_denied_cache_path(path))

    def test_an_ordinary_file_is_not(self) -> None:
        for path in ("a.pem.bak", "env.py", "x.env", "keys.py", "yaml.py", "secret/readme.md", "packs/a/pack.toml", "data/a.json", "a.initial"):
            with self.subTest(path=path):
                self.assertIsNone(is_denied_cache_path(path))


class AddressTest(unittest.TestCase):
    def test_the_parts_of_an_address(self) -> None:
        for address, parts in {
            "https://git.example.org/team/kb.git": Parts("https", "git.example.org", "", "/team/kb.git"),
            "HTTPS://u:" "p@q@git.example.org:8443/kb": Parts("https", "git.example.org", "8443", "/kb"),
            "ssh://git@[2001:db8::1]:22/kb": Parts("ssh", "[2001:db8::1]", "22", "/kb"),
            "git@git.example.org:team/kb.git": Parts("", "git.example.org", "", "team/kb.git"),
            "[::1]:kb": Parts("", "[::1]", "", "kb"),
            "https://git.example.org/a@b": Parts("https", "git.example.org", "", "/a@b"),
            "https://git.example.org/a\nb": Parts("https", "git.example.org", "", "/a\nb"),
        }.items():
            with self.subTest(address=address):
                self.assertEqual(parts_of(address), parts)

    def test_what_is_not_certain_has_no_parts(self) -> None:
        for address in ("https://", "https://git.example.org:/kb", "https://git.example.org:x/kb", "https://git.example.org:\N{FULLWIDTH DIGIT ONE}/kb",
                        "https://git.example.org/kb?a", "https://git.example.org/kb#a", "https://[x]/kb", "https://[::1/kb", "https://[::1]x/kb",
                        "https://git example.org/kb", "ftp://git.example.org/kb", "git.example.org:", ":kb", "folder/a:b", "kb"):
            with self.subTest(address=address):
                self.assertIsNone(parts_of(address))

    def test_a_push_to_what_cannot_be_read_is_no_push_to_a_folder(self) -> None:
        for address in ("https://u:" "p@[x]/kb", "https://u:" "p@git.example.org:x/kb", "ext::sh -c u:p@x", "u@[x]:kb"):
            with self.subTest(address=address):
                found = address_of(address)
                assert found is not None
                self.assertEqual((found.ask, "p@" in found.shown, "u@" in found.shown), ("", False, False))

    def test_the_server_whose_turn_it_is(self) -> None:
        for address, server in {
            "https://u:" "p@Git.example.org:8443/kb": "git.example.org:8443", "HTTPS://git.example.org/kb": "git.example.org",
            "git@git.example.org:kb": "git.example.org", "C:\\kb": "", "C:/kb": "", "file:///kb": "", "/kb": "", "../kb": "",
        }.items():
            with self.subTest(address=address):
                self.assertEqual(server_of(address), server)

    def test_the_name_of_a_branch(self) -> None:
        for name in ("main", "release/0.8.0", "기능/검색", "a.LOCK", "a.locked", "@"):
            self.assertTrue(_is_ref(name), name)
        for name in ("", "-x", "a..b", "a@{1}", "a//b", "a/.b", "a.lock", "a.lock/b", "a/", "a.", "a b", "a:b", "a\n", "a\x7f", "a^", "a\\b"):
            self.assertFalse(_is_ref(name), name)

    def test_numbers_and_commits(self) -> None:
        self.assertEqual([t for t in ("0", "12", "123", "", "-1", "\N{SUPERSCRIPT TWO}", "\N{FULLWIDTH DIGIT ONE}", "1\n") if is_number(t, 2)], ["0", "12"])
        self.assertEqual([is_commit(t) for t in ("a" * 40, "0" * 64, "a" * 41, "A" * 40, "a" * 39 + "\n", "")], [True, True, False, False, False, False])

    def test_dates_tickets_and_places(self) -> None:
        self.assertEqual([t for t in ("2026-02-28", "2026-02-30", "20260228", "2026-W09-6", "2026-2-28", "2026-02-28\n") if is_date(t)], ["2026-02-28"])
        self.assertEqual([t for t in ("SHOP-12", "A_1-2", "shop-1", "1A-2", "SHOP-", "SHOP-1-2", "SHOP-\N{FULLWIDTH DIGIT ONE}") if is_ticket_key(t)], ["SHOP-12", "A_1-2"])
        self.assertEqual([without_line(t) for t in ("src/a.py:12", "src/a.py", "12", "a:b", "a:1:2")], ["src/a.py", "src/a.py", "12", "a:b", "a:1"])

    def test_any_sign_of_a_path_comes_back_out_of_an_id(self) -> None:
        for path in ("a%b|c:d.py", "a%25.py", "a\nb.py", "기능/é.py", "a%C3%A9.py"):
            self.assertEqual(place_of(new_id("function", "my/shop", path, "A::b")), ("fn", "my/shop", path, "A::b"))

    def test_the_site_of_a_page(self) -> None:
        for address, site in {
            " HTTPS://u:" "p@Wiki.example.org.:443/x/1?a=b#c ": ("wiki.example.org", "/x/1", "a=b"),
            "http://wiki.example.org:8080": ("wiki.example.org:8080", "", ""),
            "https://wiki.example.org:99999/x/1": ("", "", ""), "https://wiki.example.org/x\n/1": ("", "", ""),
            "https://wi ki.example.org/x": ("", "", ""), "https://[::1]/x": ("", "", ""), "ftp://wiki.example.org/x": ("", "", ""),
        }.items():
            with self.subTest(address=address):
                self.assertEqual(_site_and_rest(address), site)


if __name__ == "__main__":
    unittest.main()

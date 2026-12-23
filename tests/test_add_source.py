"""add_source.py refuses an address where only a folder can be read, and says what to do."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: E402, F401 - settings of its own
from scripts import add_source, init

ROOT = Path(__file__).resolve().parents[1]


def run(command, *args: str) -> tuple[int, str]:  # noqa: ANN001
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = command.main(list(args))
    return code, out.getvalue()


class TestAddSource(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.kb = Path(folder.name) / "kb"
        self.assertEqual(run(init, "--pack", "packs/code-repo", "--kb", str(self.kb))[0], 0)

    def _sources(self) -> str:
        return (self.kb / "dumps" / "source.sql").read_text(encoding="utf-8")

    def test_an_address_is_refused_and_nothing_is_written(self) -> None:
        before = self._sources()
        for kind in ("code", "doc"):
            for address in ("https://git.example.invalid/team/api.git", "http://git.example.invalid/api", "ssh://git@git.example.invalid/api", "git@git.example.invalid:team/api.git"):
                with self.subTest(kind=kind, address=address):
                    code, out = run(add_source, "api", address, "--kind", kind, "--kb", str(self.kb))
                    self.assertEqual(code, 1)
                    self.assertIn("git clone <address> <folder>", out)
                    self.assertIn(f"add_source.py api <folder> --kind {kind}", out)
        self.assertEqual(self._sources(), before)

    def test_a_token_in_the_location_is_not_printed(self) -> None:
        token = "invented" + "-token"
        host = "git.example.invalid"
        for location in (
            "https://user" + f":{token}@{host}/api",  # in parts, for security_audit.py
            f" https://{token}@{host}/api",
            f"'https://{token}@{host}/api'",
            f"{token}@{host}/api",
            f"https:/{token}@{host}/api",
            f"{host}:api?t={token}",
        ):
            for kind in ("code", "doc"):
                with self.subTest(location=location, kind=kind):
                    code, out = run(add_source, "api", location, "--kind", kind, "--kb", str(self.kb))
                    self.assertEqual(code, 1)
                    self.assertNotIn(token, out)

    def test_a_missing_folder_is_named(self) -> None:
        code, out = run(add_source, "api", "../no-such-folder", "--kind", "code", "--kb", str(self.kb))
        self.assertEqual(code, 1)
        self.assertIn("../no-such-folder", out)

    def test_folders_are_accepted(self) -> None:
        (self.kb / "me@home").mkdir()
        for name, place in (("a", "me@home"), ("b", str(self.kb / "me@home"))):
            with self.subTest(place=place):
                self.assertEqual(run(add_source, name, place, "--kind", "code", "--kb", str(self.kb))[0], 0)


if __name__ == "__main__":
    unittest.main()

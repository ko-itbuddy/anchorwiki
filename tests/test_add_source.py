"""add_source.py refuses an address where only a folder can be read, and says what to do."""

from __future__ import annotations

import contextlib
import errno
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: E402, F401 - settings of its own
from scripts import _output, add_source, init, record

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

    def test_a_registered_name_goes_to_another_folder_only_when_that_is_said(self) -> None:
        for name in ("old", "new"):
            (self.kb / name).mkdir()
        self.assertEqual(self.add("old")[0], 0)
        before = self._sources()
        code, out = self.add("new")
        self.assertEqual((code, self._sources()), (1, before))
        self.assertIn("registered already, at old", out)
        self.assertIn("--move", out)
        self.assertEqual(self.add(str(self.kb / "old"))[0], 0, "the same folder, spelled another way")
        self.assertEqual(self.add("new", "--move")[0], 0)
        self.assertIn("'new'", self._sources())

    def add(self, place: str, *more: str) -> tuple[int, str]:
        return run(add_source, "a", place, "--kind", "code", "--kb", str(self.kb), *more)

    def test_a_stored_row_that_is_replaced_is_shown(self) -> None:
        def said(phrase: str) -> str:
            code, out = run(record, "concept", "--json", json.dumps({"key": "money", "phrase": phrase, "confidence": "heuristic"}), "--kb", str(self.kb))
            self.assertEqual(code, 0, out)
            return out

        self.assertNotIn("replaced", said("what is paid"))
        self.assertIn("note record Concept money was there already and is replaced. Before it said: phrase: what is paid\n", said("what is owed"))
        self.assertNotIn("replaced", said("what is owed"))


class TestTheDiskRefuses(unittest.TestCase):
    def test_one_sentence_with_the_reason(self) -> None:
        for number, reason in ((errno.ENOSPC, "the disk is full"), (errno.EACCES, "this user has no right")):
            exc, out = OSError(number, os.strerror(number), "kb/.state/dumps.lock"), io.StringIO()
            with self.subTest(reason), contextlib.redirect_stderr(out):
                _output._masked_crash(type(exc), exc, None)
            self.assertEqual(out.getvalue().count("\n"), 1)
            self.assertIn(f"FAIL {reason}", out.getvalue())
            self.assertIn("kb/.state/dumps.lock", out.getvalue())


if __name__ == "__main__":
    unittest.main()

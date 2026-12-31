"""What could not be read, and what to do about it, is said by each command in the same way."""

from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from scripts import add_source, extract, fetch, ingest, init, query, refresh, update
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]
LAW = "effective_from: 2024-01-01\n\n## 제1조 목적\n\nThe bridge opens at noon.\n"


class ToldTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(self.top / "c"), GUNGYE_WIKI_CACHE_DIR=str(self.top / "k")))
        self.kb = self.top / "my kb"
        self.assertEqual(self.run_it(init, "--pack", str(ROOT / "packs/policy-docs"))[0], 0)

    def add(self, name: str, text: str = "# Rules\n\nTen days a year are holidays.\n", kind: str = "doc") -> None:
        folder = self.top / name
        folder.mkdir()
        (folder / "rules.md").write_text(text, encoding="utf-8")
        self.assertEqual(self.run_it(add_source, name, str(folder), "--kind", kind)[0], 0)

    def run_it(self, command, *args: str) -> tuple[int, str]:
        done = run(command, *args, "--kb", str(self.kb))
        return done[0], "".join(map(str, done[1:]))

    def stored(self) -> dict[str, str]:
        return {file.stem: file.read_text(encoding="utf-8") for file in (self.kb / "dumps").glob("*.sql")}


class NeverReadTest(ToldTest):
    def test_all_sources_are_named_with_a_line_to_copy(self) -> None:
        for name in ("one", "two", "three"):
            self.add(name)
        for command, *args in ((query, "holidays"), (refresh,), (extract,)):
            with self.subTest(command.__name__):
                code, out = self.run_it(command, *args)
                self.assertEqual(code, 4, out)
                for name in ("'one'", "'two'", "'three'"):
                    self.assertIn(name, out)
                line = next(x for x in out.splitlines() if "run: " in x).split("run: ", 1)[1]
                self.assertEqual(shlex.split(line), ["uv", "run", "scripts/fetch.py", "--kb", str(self.kb)])
        self.assertEqual(self.run_it(update, "--no-map")[0], 0)
        self.assertEqual(self.run_it(query, "holidays")[0], 0)

    def test_only_the_new_one_is_named(self) -> None:
        self.add("one")
        self.add("two")
        self.assertEqual(self.run_it(fetch)[0], 0)
        self.add("three")
        code, out = self.run_it(query, "holidays")
        self.assertEqual(code, 4, out)
        self.assertIn("'three'", out)
        self.assertNotIn("'one'", out)

    def test_a_plugin_names_its_own_program(self) -> None:
        self.add("one")
        with mock.patch("scripts._wiring.kind_of", return_value="plugin"):
            out = self.run_it(query, "holidays")[1]
        self.assertRegex(out, r"run: .*scripts.gye(\.cmd)?\S* fetch --kb ")


class NothingToExtractTest(ToldTest):
    def test_documents_only_is_no_failure(self) -> None:
        self.add("one")
        self.assertEqual(self.run_it(fetch)[0], 0)
        code, out = self.run_it(extract)
        self.assertEqual(code, 0, out)
        self.assertIn("ok extract nothing to do", out)
        self.assertNotIn("FAIL", out)

    def test_a_law_without_articles_is_one(self) -> None:
        self.add("one", kind="law")
        self.assertEqual(self.run_it(fetch)[0], 0)
        code, out = self.run_it(extract)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL extract empty input", out)

    def test_a_law_that_cannot_be_read_is_named_and_the_others_are_stored(self) -> None:
        self.add("one", LAW, "law")
        (self.top / "one/odd.md").write_bytes("effective_from: 2024-01-01\n\n## 제2조 정의\n\n열흘입니다.\n".encode("cp949"))
        self.assertEqual(self.run_it(fetch)[0], 0)
        self.assertEqual(self.run_it(ingest)[0], 1)
        for command in (extract, update):
            with self.subTest(command.__name__):
                code, out = self.run_it(command)
                self.assertEqual(code, 1, out)
                self.assertIn("odd.md cannot be read: it is not saved as UTF-8", out)
                self.assertNotIn("Traceback", out)
                self.assertIn("reg.rules", self.stored()["node"])


class FolderAwayTest(ToldTest):
    def test_a_file_that_cannot_be_read_leaves_the_evidence_as_it_is(self) -> None:
        self.add("one", LAW, "law")
        self.assertEqual(self.run_it(update)[0], 0)
        before = self.stored()
        (self.top / "one/odd.md").write_bytes("열흘입니다.".encode("cp949"))
        code, out = self.run_it(refresh)
        self.assertEqual((code, self.stored()), (0, before), out)
        self.assertRegex(out, r"WARN source 'one': [1-9] piece\(s\) of evidence were not compared: it is not saved as UTF-8")
        self.assertNotIn("Traceback", out)

    def test_refresh_and_update_name_the_source_and_count_apart(self) -> None:
        self.add("one", LAW, "law")
        self.add("two")
        self.assertEqual(self.run_it(update)[0], 0)
        self.assertNotIn("WARN", self.run_it(refresh)[1])
        before = self.stored()
        self.assertIn("'one'", before["evidence"])
        (self.top / "one").rename(self.top / "gone")
        out = self.run_it(refresh)[1]
        self.assertIn("WARN source 'one' was not checked", out)
        self.assertNotIn("'two'", out)
        self.assertEqual(self.stored(), before)
        out = self.run_it(update)[1]
        self.assertRegex(out, r"stale evidence 0, evidence that could not be checked [1-9]")


class TwoCausesOfExitFourTest(ToldTest):
    def said(self, command) -> list[str]:
        code, out = self.run_it(command)
        self.assertEqual(code, 4, out)
        return [line for line in out.splitlines() if line.startswith("exit 4: ")]

    def test_a_folder_away_and_a_folder_not_trusted_are_told_apart(self) -> None:
        self.add("one")
        for step in (("init", "-q"), ("add", "-A"), ("-c", "user.name=n", "-c", "user.email=n@example.com", "-c", "commit.gpgsign=false", "commit", "-qm", "x")):
            subprocess.run(["git", "-C", str(self.top / "one"), *step], check=True, capture_output=True)
        self.assertEqual(self.run_it(update)[0], 0)
        (self.top / "one").rename(self.top / "gone")
        for command in (ingest, update):
            with self.subTest(command.__name__):
                self.assertEqual(self.said(command), ["exit 4: source_not_read"])
        (self.top / "gone").rename(self.top / "one")
        subprocess.run(["git", "-C", str(self.top / "one"), "config", "core.fsmonitor", "some-program"], check=True, capture_output=True)
        for command in (ingest, update):
            with self.subTest(command.__name__, trusted=False):
                self.assertEqual(self.said(command), ["exit 4: not_trusted"])


if __name__ == "__main__":
    unittest.main()

"""The files that two SELECTs name are cut to their code for one reader each, and the marks of the reader name the answer."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from kagkit.domain.code_to_read import candidates, shorter
from scripts import add_source, build, extract, fetch, ingest, init, pick
from tests.test_peers import run

LAMP = '''import os
from pathlib import Path


def lamp(day):
    """Is the lamp on."""
    first = day + 1
    second = first + 2

    third = second + 3
    fourth = third + 4
    return fourth > 3


def shade(day):
    return day < 3
'''
SHED = "def shed():\n    return 'blue'\n"


class TestShorter(unittest.TestCase):
    def test_imports_and_blank_lines_go_and_the_indent_is_one(self) -> None:
        self.assertEqual(shorter("import os\n\n\ndef a():\n    return os.sep\n", keep={"a"}), "def a():\n return os.sep")

    def test_a_long_function_that_no_row_names_loses_its_middle(self) -> None:
        said = shorter(LAMP, keep=set())
        self.assertIn('"""Is the lamp on."""', said)
        self.assertIn("first = day + 1", said)
        self.assertIn("return fourth > 3", said)
        self.assertNotIn("third = second + 3", said)
        self.assertRegex(said, r"\.\.\. \d+ lines")

    def test_a_named_function_stays_whole(self) -> None:
        self.assertIn("third = second + 3", shorter(LAMP, keep={"lamp"}))

    def test_what_is_no_python_loses_only_blank_lines(self) -> None:
        self.assertEqual(shorter("fn a() {\n\n    1\n}\n", keep=set()), "fn a() {\n    1\n}")

    def test_files_of_both_lists_come_first_then_in_turns(self) -> None:
        self.assertEqual(candidates([["a", "b", "c"], ["d", "c", "e"]], most=4), ["c", "a", "d", "b"])


class TestPick(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp = Path(tmp.name).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, {"KAG_CACHE_DIR": str(cls.tmp / "cache")}))
        cls.kb, code = cls.tmp / "kb", cls.tmp / "code"
        code.mkdir()
        (code / "lamp.py").write_text(LAMP, encoding="utf-8")
        (code / "shed.py").write_text(SHED, encoding="utf-8")
        for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-q", "-m", "x")):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=code, check=True, capture_output=True)
        for script, *args in ((init, "--pack", "packs/code-repo", "--name", "try", "--visibility", "private"), (add_source, "code", "../code", "--kind", "code"), (fetch,), (ingest,), (extract,), (build,)):
            status, said = run(script, *args, "--kb", str(cls.kb))
            assert status == 0, said
        cls.one = cls.tmp / "one.sql"
        cls.one.write_text("SELECT id FROM node WHERE type = 'function' AND label LIKE '%lamp%'", encoding="utf-8")
        cls.two = cls.tmp / "two.sql"
        cls.two.write_text("SELECT id FROM node WHERE type = 'function' AND label LIKE '%sh%'", encoding="utf-8")

    def pick(self, *args: str, code: int = 0) -> str:
        got, said = run(pick, "--kb", str(self.kb), *args)
        self.assertEqual(got, code, said)
        return said

    def test_the_code_goes_to_files_and_the_marks_name_the_answer(self) -> None:
        said = self.pick("--sql", str(self.one), "--sql", str(self.two), "Where is the lamp switched?")
        then = next(line for line in said.splitlines() if line.startswith("Then: "))
        self.assertIn("--kb ", then)
        self.assertNotIn("<dir>", then)
        of = re.search(r"--of (\S+)", said)[1]  # type: ignore[index]
        paths = [line.strip() for line in said.splitlines() if line.strip().endswith(".txt")]
        text = "".join(Path(path).read_text(encoding="utf-8") for path in paths)
        self.assertIn("Where is the lamp switched?", text)
        self.assertIn("| def shade(day):", text)
        self.assertNotIn("import os", text)
        self.assertIn("end of part 1", text)
        number = {path: n for n, path in re.findall(r"^=== (\d+) code:(\S+)$", text, re.MULTILINE)}
        said = self.pick("--of", of, "--marks", f"{number['lamp.py']}:3 {number['shed.py']}:1")
        self.assertIn("code:lamp.py", said)
        self.assertNotIn("code:shed.py", said)
        self.assertFalse(any(Path(path).exists() for path in paths), "the files with the code are gone after the marks")

    def test_a_select_that_does_not_run_is_said(self) -> None:
        bad = self.tmp / "bad.sql"
        bad.write_text("DELETE FROM node", encoding="utf-8")
        self.assertIn("FAIL", self.pick("--sql", str(bad), "lamp?", code=2))


if __name__ == "__main__":
    unittest.main()

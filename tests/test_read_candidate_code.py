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
from gungye_wiki.domain.code_to_read import candidates, cap_utf8, shorter
from gungye_wiki.domain.redaction import MASK
from scripts import add_source, build, extract, fetch, ingest, init, pick, record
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
        self.assertEqual(candidates([["a", "b", "c", "d"], ["e"], ["f", "g"]], most=5), ["a", "e", "f", "b", "g"])

    def test_inline_statement_beside_import_stays(self) -> None:
        self.assertEqual(shorter("import sys; switched = True\n", keep=set()), "switched = True")
        self.assertEqual(shorter("def f(): import os; return 1\n", keep={"f"}), "def f(): return 1")

    def test_cap_utf8_respects_byte_limit(self) -> None:
        out = cap_utf8("x = '" + "가" * 100 + "'\n", 80)
        self.assertLessEqual(len(out.encode("utf-8")), 80)
        for limit in (31, 35):
            trimmed = cap_utf8("가" * 100, limit)
            self.assertLessEqual(len(trimmed.encode("utf-8")), limit)


class TestPick(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp = Path(tmp.name).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(cls.tmp / "cache")}))
        cls.kb, code = cls.tmp / "kb", cls.tmp / "code"
        code.mkdir()
        (code / "lamp.py").write_text(LAMP, encoding="utf-8")
        (code / "shed.py").write_text(SHED, encoding="utf-8")
        (code / "huge.py").write_text("def huge_line():\n    return '" + "a" * 120_000 + "'\n", encoding="utf-8")
        (code / "oversize.py").write_text("def too_big():\n    return '" + "b" * 1_050_000 + "'\n", encoding="utf-8")
        for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-q", "-m", "x")):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=code, check=True, capture_output=True)
        for script, *args in ((init, "--pack", "packs/code-repo", "--name", "try", "--visibility", "private"), (add_source, "code", "../code", "--kind", "code"), (fetch,), (ingest,), (extract,), (build,)):
            status, said = run(script, *args, "--kb", str(cls.kb))
            assert status == 0, said
        row = {"id": "fn.code/both.py::pair", "type": "function", "label": "pair_rule", "summary": "both", "attrs_json": '{"path": "lamp.py", "symbol": "pair_rule"}', "origin": "owner", "confidence": "heuristic"}
        status, said = run(record, "node", "--json", __import__("json").dumps(row), "--evidence", "code:lamp.py:1", "--evidence", "code:shed.py:1", "--evidence", "code:lamp.py:2", "--kb", str(cls.kb))
        assert status == 0, said
        status, said = run(build, "--kb", str(cls.kb))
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

    def test_question_is_masked_and_part_size_is_capped(self) -> None:
        secret = "gh" + "p_" + "a1B2" * 9  # invented
        huge_sql = self.tmp / "huge.sql"
        huge_sql.write_text("SELECT id FROM node WHERE id = 'fn.code/huge.py::huge_line'", encoding="utf-8")
        said = self.pick("--sql", str(huge_sql), f"Check {secret}?")
        of = re.search(r"--of (\S+)", said)[1]  # type: ignore[index]
        paths = [line.strip() for line in said.splitlines() if line.strip().endswith(".txt")]
        raw = Path(paths[0]).read_bytes()
        self.assertLessEqual(len(raw), 100_000)
        text = raw.decode("utf-8")
        self.assertNotIn(secret, text)
        self.assertIn(MASK, text)
        self.pick("--of", of, "--marks", "1:0")

    def test_multiline_boundary_secret_and_personal_data_in_question_are_masked(self) -> None:
        token = "gh" + "p_" + "c3D4" * 9  # invented, 40 chars
        unquoted = "S3cr3t" + "Val99xZ12"  # invented
        pem = "-----BEGIN " + "PRIVATE KEY-----\n" + "MIIB" * 8 + "\n-----END " + "PRIVATE KEY-----"
        # After masking, the header collapses to ~57 chars; 962 * "q " = 1924 chars so token straddles char 2000.
        question = f"{pem}\napi_secret = {unquoted}\nperson.one@company-internal.co.kr\n010-1234-5678\n" + "q " * 962 + token
        said = self.pick("--sql", str(self.one), question)
        of = re.search(r"--of (\S+)", said)[1]  # type: ignore[index]
        paths = [line.strip() for line in said.splitlines() if line.strip().endswith(".txt")]
        text = "".join(Path(p).read_text(encoding="utf-8") for p in paths)
        for hidden in (token, token[:10], unquoted, "MIIB" * 8, "person.one@company-internal.co.kr", "010-1234-5678"):
            self.assertNotIn(hidden, text)
        q_line = next(line for line in text.splitlines() if line.startswith("Question: "))
        self.assertTrue(q_line.endswith(f"q {MASK}"), q_line[-40:])
        self.pick("--of", of, "--marks", "1:0")

    def test_oversize_file_is_dropped_while_normal_file_succeeds(self) -> None:
        mixed_sql = self.tmp / "mixed.sql"
        mixed_sql.write_text("SELECT id FROM node WHERE id IN ('fn.code/oversize.py::too_big', 'fn.code/lamp.py::lamp')", encoding="utf-8")
        said = self.pick("--sql", str(mixed_sql), "Check size limit?")
        self.assertIn("left out: code:oversize.py: file is larger than 1000000 bytes", said)
        of = re.search(r"--of (\S+)", said)[1]  # type: ignore[index]
        paths = [line.strip() for line in said.splitlines() if line.strip().endswith(".txt")]
        text = "".join(Path(p).read_text(encoding="utf-8") for p in paths)
        self.assertIn("code:lamp.py", text)
        self.assertNotIn("code:oversize.py", text)
        self.pick("--of", of, "--marks", "1:0")

    def test_invalid_marks_keep_files_and_runs_get_distinct_ids(self) -> None:
        first = self.pick("--sql", str(self.one), "Where is the lamp?")
        second = self.pick("--sql", str(self.one), "Where is the lamp?")
        of1 = re.search(r"--of (\S+)", first)[1]  # type: ignore[index]
        of2 = re.search(r"--of (\S+)", second)[1]  # type: ignore[index]
        self.assertNotEqual(of1, of2)
        paths1 = [line.strip() for line in first.splitlines() if line.strip().endswith(".txt")]
        bad_secret = "gh" + "p_" + "z9Y8" * 35  # invented
        bad_err = self.pick("--of", of1, "--marks", bad_secret, code=2)
        self.assertIn("position 1", bad_err)
        self.assertNotIn("z9Y8", bad_err)
        self.assertIn("FAIL", self.pick("--of", of1, "--marks", "99:3", code=2))
        self.assertIn("FAIL", self.pick("--of", of1, "--marks", "9" * 5000 + ":2", code=2))
        self.assertTrue(all(Path(p).exists() for p in paths1))
        with mock.patch.object(pick, "load_kb_context", wraps=pick.load_kb_context) as spy:
            self.pick("--of", of1, "--marks", "1:2")
            self.assertEqual(spy.call_args.kwargs.get("sources"), "skip")
        self.assertFalse(any(Path(p).exists() for p in paths1))
        self.pick("--of", of2, "--marks", "1:0")

    def test_two_code_files_on_one_node_are_both_candidates(self) -> None:
        pair_sql = self.tmp / "pair.sql"
        pair_sql.write_text("SELECT id FROM node WHERE id = 'fn.code/both.py::pair'", encoding="utf-8")
        said = self.pick("--sql", str(pair_sql), "Where is pair_rule?")
        of = re.search(r"--of (\S+)", said)[1]  # type: ignore[index]
        paths = [line.strip() for line in said.splitlines() if line.strip().endswith(".txt")]
        text = "".join(Path(p).read_text(encoding="utf-8") for p in paths)
        headers = re.findall(r"^=== \d+ (code:\S+)$", text, re.MULTILINE)
        self.assertEqual(headers, ["code:lamp.py", "code:shed.py"])
        self.pick("--of", of, "--marks", "1:0 2:0")


if __name__ == "__main__":
    unittest.main()

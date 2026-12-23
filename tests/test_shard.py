"""The CI test parts cover every test file exactly once."""
from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
sys.path.insert(0, str(TESTS))

import tests  # noqa: E402, F401 - settings of its own
import shard  # noqa: E402


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


class ShardCase(unittest.TestCase):
    def test_parts_are_all_test_files_once(self):
        every = sorted(p.stem for p in TESTS.glob("test_*.py"))
        for total in range(1, 9):
            parts = shard.split(total)
            self.assertEqual(len(parts), total)
            self.assertEqual(sorted(n for part in parts for n in part), every, total)
            self.assertEqual(parts, shard.split(total))

    def test_files_are_dealt_by_the_seconds_they_took(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, size in (("slow", 1), ("b", 9000), ("c", 9000), ("new", 30 * shard.BYTES_PER_SECOND)):
                (Path(tmp) / f"test_{name}.py").write_text("#" * size, encoding="utf-8")
            (Path(tmp) / shard.SECONDS).write_text('{"test_slow": 60, "test_b": 20, "test_c": 5, "test_gone": 900}', encoding="utf-8")
            self.assertEqual(shard.split(2, Path(tmp)), [["test_slow"], ["test_b", "test_c", "test_new"]])

    def test_no_part_has_much_more_to_do_than_another(self):
        measured = json.loads((TESTS / shard.SECONDS).read_text(encoding="utf-8"))
        loads = [sum(shard.weight(TESTS / f"{n}.py", measured) for n in part) for part in shard.split(4)]
        self.assertLess(max(loads) / min(loads), 1.2, loads)

    def test_no_test_file_below_the_top_folder(self):
        deeper = [p for p in TESTS.glob("*/**/test_*.py") if (p.parent / "__init__.py").exists()]
        self.assertEqual(deeper, [], "unittest discover would run these, tests/shard.py would not")

    def run_parts(self, body: str, argument: str):
        with tempfile.TemporaryDirectory() as tmp:
            name = f"test_shard_sample_{Path(tmp).name}".replace("-", "_")
            (Path(tmp) / f"{name}.py").write_text(
                f"import unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        {body}\n",
                encoding="utf-8")
            path, err = list(sys.path), io.StringIO()
            try:
                with contextlib.redirect_stderr(err):
                    code = shard.main([argument], Path(tmp))
            finally:
                sys.path[:] = path
                sys.modules.pop(name, None)
        return code, err.getvalue()

    def test_a_part_says_how_many_tests_ran(self):
        code, out = self.run_parts("pass", "1/1")
        self.assertEqual(code, 0, out)
        self.assertIn("shard 1/1: 1 files, 1 tests ran", out)

    def test_a_failure_an_empty_part_and_a_bad_argument_are_not_success(self):
        self.assertEqual(self.run_parts("self.fail()", "1/1")[0], 1)
        self.assertEqual(self.run_parts("pass", "2/2")[0], 1)
        self.assertEqual(self.run_parts("pass", "3/2")[0], 2)

    def test_the_workflows_run_every_part(self):
        ci, mac = text(".github/workflows/ci.yml"), text(".github/workflows/macos.yml")
        listed = re.findall(r"shard: \[([\d, ]+)\]", ci)
        self.assertEqual(len(listed), 1)
        numbers = [int(n) for n in listed[0].split(",")]
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
        # The total is the number of jobs in the matrix, so it cannot disagree with the list.
        self.assertIn("shard: ${{ matrix.shard }}/${{ strategy.job-total }}", ci)
        self.assertIn('python tests/shard.py "$SHARD"', text(".github/actions/verify/action.yml"))
        for workflow in (ci, mac):
            self.assertIn("uses: ./.github/actions/verify", workflow)
            self.assertNotIn("continue-on-error", workflow)
        self.assertNotIn("macos-latest", ci)
        self.assertIn("runs-on: macos-latest", mac)


if __name__ == "__main__":
    unittest.main()

"""Regression test: git is asked once per file in a command, not once per evidence row."""

from __future__ import annotations

import contextlib
import io
import subprocess
import unittest
from unittest import mock

from test_fresh_read import GitKBCase, commit_push

from scripts import answer, ingest


class GitCallCountTest(GitKBCase):
    def _count(self, command, *args: str) -> int:
        calls = []
        real_run = subprocess.run

        def counting_run(argv, *rest, **kwargs):
            if argv[0] == "git":
                calls.append(argv)
            return real_run(argv, *rest, **kwargs)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch("subprocess.run", counting_run), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = command([*args, "--kb", str(self.kb)])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        return len(calls)

    def _measure(self, files: int, functions: int) -> tuple[int, int]:
        """(answer, ingest) git calls for a fresh KB of `files` x `functions`."""
        self.setUp()
        commit_push(
            self.author,
            {
                f"code/module_{f}.py": "".join(f"def rule_{f}_{n}():\n    return {n}\n\n\n" for n in range(functions))
                for f in range(files)
            },
            "modules",
        )
        self.register()
        return self._count(answer.main, "rule_0_1"), self._count(ingest.main)

    def test_calls_grow_with_files_not_with_evidence_rows(self) -> None:
        few_rows = self._measure(files=2, functions=2)
        many_rows = self._measure(files=2, functions=20)
        many_files = self._measure(files=6, functions=2)

        self.assertEqual(few_rows, many_rows)
        for small, large in zip(few_rows, many_files):
            self.assertGreater(large, small)


if __name__ == "__main__":
    unittest.main()

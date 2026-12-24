"""The push check says what a knowledge base still holds of its originals, and lets the push go on. All values are invented."""

from __future__ import annotations

import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from kagkit.application.push_check_uc import copied_said, passages_in_files  # noqa: E402
from kagkit.domain.copied_text import Copy, Looked  # noqa: E402
from scripts import push_check  # noqa: E402
from tests.test_public_push import PushCase  # noqa: E402

CHUNKS = [{"source": "docs", "text": "a"}, {"source": "code", "text": "b"}, {"source": "docs", "text": "c"}, {"source": "docs", "text": None}]


class CountedTest(unittest.TestCase):
    def test_passages_with_text_are_counted_by_source(self) -> None:
        self.assertEqual(passages_in_files(CHUNKS, "sqldump-4"), {"code": 1, "docs": 2})

    def test_files_of_the_new_format_hold_none_whatever_this_computer_has(self) -> None:
        self.assertEqual(passages_in_files(CHUNKS, "sqldump-5"), {})

    def test_nothing_copied_is_nothing_said(self) -> None:
        self.assertEqual(copied_said("kb", {}, Looked(), "move", "check"), "")

    def test_each_finding_comes_with_its_command(self) -> None:
        looked = Looked([Copy("node:a", "summary", 300, "s:a"), Copy("node:a", "reason", 300, "s:a"), Copy("wiki:page.md", "", 300, "s:a")])
        said = copied_said("kb", {"code": 1, "docs": 2}, looked, "MOVE", "CHECK")
        for part in ("kb/", "3 passages", "'code' 1", "'docs' 2", "MOVE", "history", "1 row(s)", "1 wiki page(s)", "CHECK"):
            self.assertIn(part, said)

    def test_what_could_not_be_compared_is_said(self) -> None:
        said = copied_said("kb", {}, Looked(no_text={"c1", "c2"}), "MOVE", "CHECK")
        self.assertIn("2 passages have no text here", said)
        self.assertNotIn("MOVE", said)


class StatusTest(unittest.TestCase):
    def test_status_names_the_texts_of_a_wiki_and_the_command_that_takes_them_out(self) -> None:
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        shutil.copytree(ROOT / "examples" / "shop", home / "shop", ignore=shutil.ignore_patterns(".state", "kb.db*"))
        subprocess.run(["git", "init", "-q"], cwd=home, check=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = push_check.main(["--status", "--kb", str(home / "shop" / "kb")])
        self.assertEqual(code, 0, out.getvalue())
        for part in ("still hold the text of", "'shop-code' 10", "'shop-docs' 6", "migrate.py --format --kb"):
            self.assertIn(part, out.getvalue())


class HookTest(PushCase):
    def test_a_push_says_what_the_wiki_still_copies_and_goes_on(self) -> None:
        shutil.copytree(ROOT / "examples" / "shop", self.repo / "shop", ignore=shutil.ignore_patterns(".state", "kb.db*"))
        code, out = self.push(f"{self.url}/login", self.commit())
        self.assertEqual(code, 0, out)
        for part in ("shop/kb/", "'shop-code' 10", "migrate.py --format --kb"):
            self.assertIn(part, out)


if __name__ == "__main__":
    unittest.main()

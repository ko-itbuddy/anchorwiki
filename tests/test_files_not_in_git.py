"""`check.py` says which files of a source in the wiki's repository have passages that nobody else gets, where the SQL files hold no
text. All values are invented."""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from scripts import check  # noqa: E402


class NotInGitTest(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "wiki"
        for name in ("log/kept.md", "log/changed.md", "log/new.md", "beside.md"):
            (self.kb / name).parent.mkdir(parents=True, exist_ok=True)
            (self.kb / name).write_text("one\n", encoding="utf-8")
        for args in (["init", "-q"], ["add", "wiki/log/kept.md", "wiki/log/changed.md"],
                     ["-c", "user.name=a", "-c", "user.email=a@example.invalid", "commit", "-qm", "x"]):
            subprocess.run(["git", *args], cwd=self.kb.parent, check=True)
        (self.kb / "log" / "changed.md").write_text("two\n", encoding="utf-8")

    def said(self, dump_format: str, *files: str, location: str = "log") -> str:
        rows = Rows()
        rows.set_table("source", [{"name": "days", "kind": "doc", "location": location, "main_branch": None, "settings_json": "{}"}])
        rows.set_table("chunk", [{"chunk_id": name, "source": "days", "locator_json": f'{{"doc_id": "{name}"}}', "anchor_json": "{}",
                                  "parent_id": None, "text": "one"} for name in files])
        ctx: Any = SimpleNamespace(cfg=SimpleNamespace(codec=dump_format), kb_dir=self.kb, fs=LocalFS(ROOT))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            check._print_not_in_git(ctx, rows)
        return out.getvalue()

    def test_changed_and_new_files_are_counted(self) -> None:
        said = self.said("sqldump-5", "kept.md", "changed.md", "new.md")
        self.assertIn("source 'days' lies in this wiki's repository, and 2 of its files are not in git", said)

    def test_committed_files_say_nothing(self) -> None:
        self.assertEqual(self.said("sqldump-5", "kept.md"), "")

    def test_where_the_files_hold_the_text_nothing_is_missed(self) -> None:
        self.assertEqual(self.said("sqldump-4", "new.md"), "")

    def test_a_source_that_is_the_wiki_folder_names_its_files_from_there(self) -> None:
        self.assertIn("and 1 of its files", self.said("sqldump-5", "beside.md", location="."))


if __name__ == "__main__":
    unittest.main()

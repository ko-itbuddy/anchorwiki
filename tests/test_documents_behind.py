"""C15 and documents: committed documents that the wiki has not read stop a merge, and what cannot be compared does not."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from scripts import add_source, check, init
from tests.hosted import HOST, use_host
from tests.test_doc_formats import _sample_docx
from tests.test_documents import GUIDE, Wiki
from tests.test_map_kb import run as run_script

NEW = "# 교환\n\n교환은 14일 안에 받는다.\n"


class Behind(Wiki):
    def setUp(self) -> None:
        super().setUp()
        self.update()

    def c15(self, *gate: str) -> tuple[int, str]:
        """(how check ended, its line about C15)."""
        code, out, err = run_script(check.main, *gate, "--kb", self.kb)
        lines = [line for line in (out + err).splitlines() if "C15_sources_indexed" in line]
        self.assertEqual(len(lines), 1, out + err)
        return code, lines[0]

    def merge(self) -> tuple[int, str]:
        return self.c15("--gate", "merge")

    def assert_nothing_behind(self) -> None:
        code, line = self.merge()
        self.assertEqual((code, line.split()[0]), (0, "ok"), line)
        self.assertNotIn("not read yet", line)


class InGit(Behind):
    def test_a_new_and_a_changed_document_stop_a_merge_until_they_are_read(self) -> None:
        self.assert_nothing_behind()
        self.write("exchange.md", NEW)
        self.write("ship/fees.md", "# 배송비\n\n기본은 5,000원이다.\n")
        self.commit()
        code, line = self.merge()
        self.assertEqual((code, line.split()[0]), (1, "FAIL"), line)
        self.assertIn("docs: 1 new and 1 changed committed document(s) are not read yet", line)
        self.assertIn("update.py --kb ", line)
        self.assertIn(self.kb, line)
        self.assertNotIn("<dir>", line)
        self.assertNotIn("extract.py", line)  # no code is behind
        _, out, err = run_script(check.main, "--kb", self.kb)
        self.assertIn("WARN C15_sources_indexed", out + err)
        self.update()
        self.assert_nothing_behind()

    def test_what_is_not_committed_does_not_count(self) -> None:
        self.write("draft.md", NEW)
        self.write("guide.md", "# 반품 안내\n\n반품은 30일 안에 받는다.\n")
        (self.top / "texts" / ".gitignore").write_text("docs/own.md\n", encoding="utf-8")
        self.write("own.md", NEW)
        _, line = self.merge()
        self.assertNotIn("not read yet", line)

    def test_a_file_that_would_be_read_the_same_does_not_count(self) -> None:
        self.write("ship/fees.md", "# 배송비\n\n\n\n기본은 3,000원이다.\n")
        self.commit()
        self.assert_nothing_behind()

    def test_one_that_update_refuses_to_store_does_not_stop_a_merge_for_good(self) -> None:
        self.write("person.md", "# 담당\n\n연락처는 010-1234-5678이다.\n")
        self.commit()
        self.update(code=1)
        self.assert_nothing_behind()

    def test_with_a_remote_only_what_was_pushed_counts(self) -> None:
        use_host(self, self.top, Path(os.environ["GUNGYE_WIKI_CONFIG_DIR"]))  # what was accepted stays accepted
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.top / "remote.git")], check=True)
        self.git("remote", "add", "origin", f"{HOST}remote.git")
        self.git("push", "-q", "origin", "main")
        self.write("exchange.md", NEW)
        self.commit()
        self.assert_nothing_behind()
        self.git("push", "-q", "origin", "main")
        code, line = self.merge()
        self.assertEqual(code, 1, line)
        self.assertIn("docs: 1 new and 0 changed", line)

    def test_a_repository_that_is_not_here_does_not_stop_a_merge(self) -> None:
        shutil.move(str(self.top / "texts"), str(self.top / "moved"))
        _, line = self.merge()
        self.assertNotEqual(line.split()[0], "FAIL", line)
        self.assertIn("source 'docs' was not compared", line)


class NotOnlyPlainText(Behind):
    def setUp(self) -> None:  # a wiki of its own: the pack of the others reads no Word file
        self.top = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.top, True)
        self.docs, self.kb = self.top / "texts" / "docs", str(self.top / "wiki" / "kb")
        self.write("guide.md", GUIDE)
        (self.docs / "rules.docx").write_bytes(_sample_docx())
        self.git("init", "-q", "-b", "main")
        self.commit()
        self.assertEqual(run_script(init.main, "--pack", "packs/policy-docs", "--kb", self.kb)[0], 0)
        done = run_script(add_source.main, "docs", str(self.docs), "--kind", "doc", "--kb", self.kb)
        self.assertEqual(done[0], 0, done)
        self.update()

    def test_a_binary_document_does_not_switch_the_comparison_off(self) -> None:
        self.assert_nothing_behind()
        self.assertNotIn("was not compared", self.merge()[1])
        self.write("exchange.md", NEW)
        self.commit()
        code, line = self.merge()
        self.assertEqual(code, 1, line)
        self.assertIn("docs: 1 new and 0 changed", line)
        self.update()
        self.assert_nothing_behind()

    def test_a_file_that_cannot_be_read_is_named_and_the_others_are_counted(self) -> None:
        (self.docs / "old.md").write_bytes("# 옛 안내\n\n완성형 한글로 저장한 글이다.\n".encode("cp949"))
        self.write("exchange.md", NEW)
        self.commit()
        code, line = self.merge()
        self.assertEqual(code, 1, line)
        self.assertIn("docs: 1 new and 0 changed", line)
        self.assertIn("source 'docs': old.md was not compared", line)


class InTheRepositoryOfTheWiki(Behind):
    def setUp(self) -> None:
        super().setUp()
        self.kb = shutil.move(self.kb, str(self.top / "texts" / "kb"))
        self.commit()

    def test_a_committed_document_stops_a_merge(self) -> None:
        self.assert_nothing_behind()
        self.write("exchange.md", NEW)
        self.assert_nothing_behind()
        self.commit()
        code, line = self.merge()
        self.assertEqual(code, 1, line)
        self.assertIn("docs: 1 new and 0 changed", line)
        self.update()
        self.assert_nothing_behind()


class OutsideGit(Behind):
    in_git = False

    def test_a_folder_that_git_does_not_keep_does_not_stop_a_merge(self) -> None:
        self.write("exchange.md", NEW)
        code, line = self.merge()
        self.assertEqual((code, line.split()[0]), (0, "ok"), line)
        self.assertIn("docs: new documents are not looked for, git does not keep its folder", line)


if __name__ == "__main__":
    unittest.main()

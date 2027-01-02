"""C15 and documents: committed documents that the wiki has not read stop a merge, and what cannot be compared does not."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.application import cut_files, documents_behind_uc
from scripts import add_source, check, init, query
from tests.hosted import HOST, use_host
from tests.living_codec import WikiCodec, read_rows, write_rows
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
        self.assertNotIn("still in the wiki", line)

    def test_a_deleted_document_stops_a_merge_until_the_wiki_lets_it_go(self) -> None:
        (self.docs / "ship" / "fees.md").unlink()
        self.assert_nothing_behind()  # not committed yet
        self.commit()
        code, line = self.merge()
        self.assertEqual((code, line.split()[0]), (1, "FAIL"), line)
        self.assertIn("docs: 1 deleted committed document(s) are still in the wiki: ship/fees.md", line)
        self.assertIn("update.py --kb ", line)
        _, out, err = run_script(check.main, "--kb", self.kb)
        self.assertIn("WARN C15_sources_indexed", out + err)
        self.update()
        self.assert_nothing_behind()

    def test_all_documents_deleted_beside_another_file_are_named(self) -> None:
        self.write("note.txt.bak", "not a document\n")
        for file in sorted(self.docs.rglob("*.md")):
            file.unlink()
        self.commit()
        code, line = self.merge()
        self.assertEqual(code, 1, line)
        self.assertIn("docs: 6 deleted committed document(s)", line)

    def test_a_folder_that_is_gone_is_never_called_deleted(self) -> None:
        shutil.rmtree(self.docs)
        self.commit()
        _, line = self.merge()
        self.assertNotEqual(line.split()[0], "FAIL", line)
        self.assertNotIn("still in the wiki", line)
        self.assertIn("'docs'", line)

    def test_a_deleted_document_whose_passages_are_all_reviewed_does_not_stop_a_merge_for_good(self) -> None:
        rows = read_rows(WikiCodec(), f"{self.kb}/dumps")
        fees = [str(c["chunk_id"]) for c in rows.table("chunk") if "ship/fees.md" in str(c["locator_json"])]
        self.assertTrue(fees)
        node = next(str(n["id"]) for n in rows.table("node"))
        rows.set_table("chunk_node", [*rows.table("chunk_node"),
                                      *({"chunk_id": chunk, "node_id": node, "origin": "owner", "confidence": "confirmed"} for chunk in fees)])
        self.assertEqual(write_rows(WikiCodec(), f"{self.kb}/dumps", rows), ())
        (self.docs / "ship" / "fees.md").unlink()
        self.commit()
        _, line = self.merge()
        self.assertNotIn("still in the wiki", line)


class WordNamed(Behind):
    def test_one_that_comes_to_hold_a_value_stops_a_merge_and_leaves_the_answers(self) -> None:
        name = "se" + "crets-audit.md"
        clean = "# 점검\n\n설정 파일에 남은 값을 지웠다. 점검표 QZX 참고.\n"
        self.write(name, clean)
        self.commit()
        with Path(self.kb, "kb.toml").open("a", encoding="utf-8") as toml:
            toml.write('\n[[open_by_name]]\nsource = "docs"\nreason = "read by a person before"\n')
        self.update()
        self.assert_nothing_behind()
        self.write(name, clean + "\n" + "pass" + "word: sunflower\n")
        self.commit()
        code, line = self.merge()
        self.assertEqual((code, line.split()[0]), (1, "FAIL"), line)
        self.assertIn("docs: 0 new and 1 changed", line)
        self.update()
        self.assert_nothing_behind()
        _, out, err = run_script(query.main, "QZX", "--kb", self.kb)
        self.assertNotIn("audit", out, out + err)


class Bounded(Behind):
    def limit(self, documents: int = 200, size: int = 32 * 1024 * 1024) -> None:
        for name, value in (("MOST_DOCUMENTS", documents), ("MOST_BYTES", size)):
            patched = mock.patch.object(documents_behind_uc, name, value, create=True)
            patched.start()
            self.addCleanup(patched.stop)

    def test_more_documents_than_the_gate_reads_are_named_as_skipped(self) -> None:
        self.limit(documents=1)
        for name in ("a.md", "b.md", "c.md"):
            self.write(name, NEW)
        self.commit()
        code, line = self.merge()
        self.assertEqual(code, 1, line)  # what was read is behind
        self.assertIn("docs: 1 new and 0 changed", line)
        self.assertIn("source 'docs': 2 committed document(s) were not compared", line)
        self.assertIn("b.md", line)
        self.assertIn("c.md", line)

    def test_a_document_larger_than_the_gate_reads_is_named_as_skipped(self) -> None:
        self.limit(size=1000)
        self.write("big.md", "# 큰 안내\n\n" + "교환은 14일 안에 받는다.\n" * 100)
        self.write("small.md", NEW)
        self.commit()
        code, line = self.merge()
        self.assertEqual(code, 1, line)
        self.assertIn("docs: 1 new and 0 changed", line)
        self.assertIn("source 'docs': 1 committed document(s) were not compared", line)
        self.assertIn("big.md", line)

    def test_only_documents_that_are_not_as_read_are_read(self) -> None:
        self.write("exchange.md", NEW)
        self.commit()
        with mock.patch.object(cut_files, "_cut_document", wraps=cut_files._cut_document) as read:
            _, line = self.merge()
        self.assertEqual([call.args[3] for call in read.call_args_list], ["exchange.md"], line)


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

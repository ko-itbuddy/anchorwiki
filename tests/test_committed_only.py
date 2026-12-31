"""From a folder in a git repository only committed content is read, and what is left out is named."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.lsp import pool
from gungye_wiki.domain.left_out import CODE_ENDINGS, LeftOut, in_short
from scripts import add_source, answer, init, query, update
from tests.living_codec import passages_here  # noqa: E402
from tests.test_map_kb import run as run_script


class Folder(unittest.TestCase):
    in_git = True
    kb_inside = False  # the knowledge base stands in the repository of the texts

    def setUp(self) -> None:
        self.top = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.top, True)
        self.repo = self.top / "texts"
        self.docs = self.repo / "docs"
        self.kb = str((self.repo if self.kb_inside else self.top / "wiki") / "kb")
        self.write("a.md", "# 반품\n\n커밋된 문장이다.\n")
        if self.in_git:
            self.git("init", "-q", "-b", "main")
        self.assertEqual(run_script(init.main, "--pack", "packs/code-repo", "--kb", self.kb)[0], 0)

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *args], cwd=self.repo,
                       check=True, capture_output=True)

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", "x")

    def write(self, path: str, text: str) -> None:
        (self.docs / path).parent.mkdir(parents=True, exist_ok=True)
        (self.docs / path).write_text(text, encoding="utf-8")

    def edit_without_commit(self) -> None:
        self.write(".gitignore", "ignored.md\n")
        self.commit()
        self.write("a.md", "# 반품\n\n커밋된 문장이다.\n\n고친문장이다.\n")
        self.write("new.md", "# 새 글\n\n새문장이다.\n")
        self.write("ignored.md", "# 숨김\n\n숨긴문장이다.\n")

    def add(self, *args: str) -> str:
        code, out, err = run_script(add_source.main, "docs", str(self.docs), "--kind", "doc", "--kb", self.kb, *args)
        self.assertEqual(code, 0, out + err)
        return out + err

    def update(self, code: int = 0) -> str:
        ended, out, err = run_script(update.main, "--no-map", "--kb", self.kb)
        self.assertEqual(ended, code, out + err)
        return out + err

    def stored(self) -> str:
        return "".join(p.read_text(encoding="utf-8") for p in sorted((Path(self.kb) / "dumps").glob("*.sql"))) + passages_here(Path(self.kb))

    def only_committed_is_stored(self) -> None:
        stored = self.stored()
        self.assertIn("커밋된 문장", stored)
        for text in ("고친문장", "새문장", "숨긴문장"):
            self.assertNotIn(text, stored)


class NoRemote(Folder):
    def test_uncommitted_untracked_and_ignored_texts_are_not_stored_and_are_named(self) -> None:
        self.edit_without_commit()
        for out in (self.add(), self.update()):
            self.assertIn("고치고 커밋 안 한 내용은 빠졌습니다, 1개: a.md", out)
            self.assertIn("아직 커밋 안 한 파일은 빠졌습니다, 1개: new.md", out)
            self.assertIn(".gitignore 에 적힌 1개", out)
            self.assertNotIn("ignored.md", out)
        self.only_committed_is_stored()
        self.assertEqual((self.docs / "a.md").read_text(encoding="utf-8").count("고친문장"), 1)

    def test_an_answer_and_a_query_name_it_in_one_line(self) -> None:
        self.edit_without_commit()
        self.add()
        self.update()
        for main in (answer.main, query.main):
            _, out, err = run_script(main, "반품", "--kb", self.kb)
            said = [line for line in (out + err).splitlines() if "빠졌습니다" in line]
            self.assertEqual(said, ["WARN 커밋 안 된 파일 2개는 빠졌습니다: a.md, new.md"], out + err)
            self.assertNotIn("고친문장", out)

    def test_a_file_that_the_source_would_not_read_is_not_counted(self) -> None:
        self.edit_without_commit()
        self.write("photo.png", "x")
        self.write("run.log", "x")
        out = self.add()
        self.assertIn("아직 커밋 안 한 파일은 빠졌습니다, 1개: new.md", out)
        self.update()
        _, out, err = run_script(query.main, "반품", "--kb", self.kb)
        self.assertIn("커밋 안 된 파일 2개는 빠졌습니다: a.md, new.md", out + err)

    def test_what_is_to_commit_is_said_apart_from_what_is_to_push(self) -> None:
        left = {"docs": LeftOut(changed=("a.md",), new=("new.md",), unpushed=("a.md",))}
        self.assertEqual(in_short(left), ["커밋 안 된 파일 2개는 빠졌습니다: a.md, new.md",
                                          "커밋했지만 push 안 한 파일 1개는 빠졌습니다: a.md"])
        self.assertEqual(in_short({"docs": LeftOut(ignored=3)}), [])

    def test_code_is_read_in_every_language_that_the_map_reads(self) -> None:
        for suffixes in pool._SUFFIXES.values():
            self.assertEqual([end for end in suffixes if end not in CODE_ENDINGS], [])

    def test_after_the_commit_it_is_read_and_nothing_is_said(self) -> None:
        self.edit_without_commit()
        self.add()
        self.update()
        (self.docs / "ignored.md").unlink()
        self.commit()
        out = self.update()
        self.assertNotIn("빠졌습니다", out)
        self.assertIn("새문장", self.stored())

    def test_a_named_branch_is_read(self) -> None:
        self.commit()
        self.git("checkout", "-q", "-b", "other")
        self.write("a.md", "# 반품\n\n다른가지 문장이다.\n")
        self.commit()
        self.add("--branch", "main")
        self.update()
        self.assertIn("커밋된 문장", self.stored())
        self.assertNotIn("다른가지", self.stored())

    def test_a_new_repository_without_files_does_not_stop_the_wiki(self) -> None:
        self.commit()
        self.add()
        new = self.top / "diary"
        subprocess.run(["git", "init", "-q", str(new)], check=True, capture_output=True)
        self.assertEqual(run_script(add_source.main, "diary", str(new), "--kind", "doc", "--kb", self.kb)[0], 0)
        self.assertIn("chunks=0 from diary", self.update(code=1))  # said, and no reason to stop an answer
        code, out, err = run_script(answer.main, "반품", "--kb", self.kb)
        self.assertEqual(code, 0, out + err)
        self.assertIn("커밋된 문장", out)

    def test_without_a_commit_nothing_is_read_and_it_is_said(self) -> None:
        self.assertIn("no commit yet", self.add())
        self.assertIn("no commit yet", self.update(code=4))
        self.assertNotIn("커밋된 문장", self.stored())


class KbRepository(NoRemote):
    kb_inside = True


class NotInGit(Folder):
    in_git = False

    def test_it_is_read_and_marked_as_not_tracked(self) -> None:
        self.assertIn("추적 안 함", self.add())
        self.assertIn("추적 안 함", self.update())
        self.assertIn("커밋된 문장", self.stored())
        _, out, err = run_script(answer.main, "반품", "--kb", self.kb)
        self.assertRegex(out, r"`docs` \(추적 안 함\)", err)


if __name__ == "__main__":
    unittest.main()

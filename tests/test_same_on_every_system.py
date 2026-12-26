"""One wiki for people with Windows, macOS and Linux: line ends, names of files and folders, long paths and drives change no answer."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from kagkit.adapters.cache._paths import kept_name  # noqa: E402
from kagkit.adapters.vcs import worktree_snapshot  # noqa: E402
from kagkit.domain.not_seen import NAME_NOT_HELD  # noqa: E402
from scripts import add_source, answer, check, record, update  # noqa: E402
from tests.test_fresh_read import git  # noqa: E402
from tests.test_map_kb import run  # noqa: E402
from tests.two_computers import SHELF, WORD, TwoComputers  # noqa: E402

CRLF = ("-c", "core.autocrlf=true")  # how git is set up on most computers with Windows


def text(word: str) -> str:
    return f"# Shelf\n\n## Part\n\nThe {word} shelf is on the second floor of the house.\n"


class OneWikiForAllTest(TwoComputers):
    def commit_name(self, name: str, word: str, *settings: str) -> None:
        """Into git alone: the disk of this computer does not have to hold the name."""
        rules, place = self.home / "one" / "rules", self.home / "text"
        place.write_text(text(word), encoding="utf-8", newline="\n")
        blob = git(rules, "hash-object", "-w", str(place)).strip()
        git(rules, "-c", "core.ignorecase=false", *settings, "update-index", "--add", "--cacheinfo", f"100644,{blob},{name}")
        git(rules, "commit", "-qm", "name")

    def test_files_with_the_line_ends_of_windows_say_the_same(self) -> None:
        self.clone("two", "rules", "wiki", settings=CRLF)
        wiki = self.home / "two" / "wiki"
        self.assertTrue(all(b"\r\n" in path.read_bytes() for path in wiki.rglob("node.sql")))
        self.does("two", update)
        self.assertEqual(self.does("two", answer, WORD), self.does("one", answer, WORD))
        self.does("two", check)
        self.assertEqual(git(wiki, "status", "--porcelain"), "")

    def test_a_row_written_there_changes_its_own_lines_alone(self) -> None:
        self.clone("two", "rules", "wiki", settings=CRLF)
        self.does("two", update)
        self.does("two", record, "node", "--json", json.dumps({**SHELF, "id": "obligation.other"}), "--evidence", "rules:loans.md:Period")
        lines = git(self.home / "two" / "wiki", "diff", "--unified=0", "--", ":(glob)**/node.sql").splitlines()
        changed = [line for line in lines if line[:1] in ("+", "-") and line[:3] not in ("+++", "---")]
        self.assertTrue(changed)
        self.assertEqual([line for line in changed if "obligation.other" not in line], [])

    def test_a_file_whose_name_differs_in_large_letters_only_is_not_lost(self) -> None:
        self.commit_name("Loans.md", "brimtallow")
        beside = os.path.exists(self.home / "one" / "wiki" / ".GIT")
        with self.on("one") as kb:
            code, out, err = run(update.main, "--kb", str(kb))
        self.assertEqual((code, NAME_NOT_HELD in out + err), (1, True) if beside else (0, False), out + err)
        said = self.does("one", answer, "brimtallow") + self.does("one", answer, WORD)
        for word in (WORD, *(() if beside else ("brimtallow",))):
            self.assertIn(f"The {word} shelf", said)

    def test_a_name_that_windows_forbids_keeps_no_other_file_from_being_read(self) -> None:
        """What a colleague with macOS committed. Another system than Windows only plays that it cannot hold the name."""
        rules = self.home / "one" / "rules"
        entries = git(rules, "ls-tree", "HEAD") + git(rules, "ls-tree", "HEAD").replace("loans.md", "10:30.md")
        made = subprocess.run(["git", "mktree"], cwd=rules, input=entries.encode(), capture_output=True, check=True).stdout.decode().strip()
        git(rules, "update-ref", "HEAD", git(rules, "commit-tree", "-p", "HEAD", "-m", "a colleague", made).strip())
        with self.on("one") as kb, mock.patch.object(worktree_snapshot, "CANNOT_HOLD_ALL_NAMES", True):
            code, out, err = run(update.main, "--kb", str(kb))
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out + err, rf"10:30\.md.*{NAME_NOT_HELD[:40]}")
        self.assertNotIn("left this knowledge base", out + err)
        self.assertIn(f"The {WORD} shelf", self.does("one", answer, WORD))

    @unittest.skipIf(os.name == "nt", "Git for Windows takes no such name")
    def test_a_name_that_windows_forbids_stops_no_other_file(self) -> None:
        words = {"aux.md": "brimtallow", "a:b.md": "vexillume"}
        for name, word in words.items():
            self.commit_name(name, word, "-c", "core.protectNTFS=false")
        with self.on("one") as kb:
            code, out, err = run(update.main, "--kb", str(kb))
        self.assertEqual(code, 1, out + err)
        self.assertIn("a:b.md", out + err)  # Windows reads it as a place on the drive a:. It is named, and the others are stored
        self.assertIn("aux.md", self.does("one", answer, "brimtallow"))
        self.assertIn("loans.md", self.does("one", answer, WORD))

    def test_a_name_in_the_letters_of_macos_is_found_as_people_type_it(self) -> None:
        self.commit_name(unicodedata.normalize("NFD", "대출규정.md"), "quagmarine", "-c", "core.precomposeunicode=false")
        self.does("one", update)
        self.assertIn("대출규정.md", unicodedata.normalize("NFC", self.does("one", answer, "quagmarine")))
        self.does("one", record, "node", "--json", json.dumps({**SHELF, "id": "obligation.other"}), "--evidence", "rules:대출규정.md:Part")

    def test_two_ways_to_write_a_korean_folder_are_one_wiki(self) -> None:
        folder, other = (self.home / unicodedata.normalize(form, "위키 모음") for form in ("NFC", "NFD"))
        folder.mkdir()
        if not other.is_dir():
            self.skipTest("this disk tells the two apart")
        self.assertEqual(kept_name(other), kept_name(folder))

    @unittest.skipIf(os.name != "nt", "only Windows has drives")
    def test_an_original_on_another_drive(self) -> None:
        there = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT.parent))).resolve()
        if there.drive == self.home.drive:
            self.skipTest("this computer has one drive")
        git(there, "init", "-q", "-b", "main")
        (there / "far.md").write_text(text("quagmarine"), encoding="utf-8", newline="\n")
        git(there, "add", "-A")
        git(there, "commit", "-qm", "far")
        self.does("one", add_source, "far", str(there), "--kind", "doc")
        self.does("one", update)
        self.assertIn("far.md", self.does("one", answer, "quagmarine"))


class InAFolderWithSpacesAndKoreanTest(TwoComputers):
    FOLDER = "내 문서 (new) & 100%"

    def test_somebody_else_gets_the_same_answer(self) -> None:
        self.clone("two", "rules", "wiki")
        self.does("two", update)
        self.assertEqual(self.does("two", answer, WORD), self.does("one", answer, WORD))


class InADeepFolderTest(TwoComputers):
    """Windows starts no program in a folder of more than 247 letters. The files below such a folder pass its 260."""

    WIKI = 240  # letters of the folder of the wiki

    def setUp(self) -> None:
        left = self.WIKI - len(str(Path(tempfile.gettempdir()).resolve() / "tmp12345678" / "two" / "wiki")) - 1
        self.FOLDER = "/".join("a folder with a long name"[: left - at] for at in range(0, left, 26))
        super().setUp()

    def test_somebody_else_gets_the_same_answer(self) -> None:
        self.clone("two", "rules", "wiki", settings=("-c", "core.longpaths=true"))
        wiki = self.home / "two" / "wiki"
        self.assertLess(len(str(wiki)), 248)
        self.assertGreater(max(len(str(path)) for path in wiki.rglob("*.sql")), 260)
        self.does("two", update)
        self.assertEqual(self.does("two", answer, WORD), self.does("one", answer, WORD))


if __name__ == "__main__":
    unittest.main()

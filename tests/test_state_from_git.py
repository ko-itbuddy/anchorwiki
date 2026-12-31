"""`.state` from someone else: tracked by git, in an archive, or with a link out of the KB. Everything here is invented."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own
from test_fresh_read import GitKBCase, git  # noqa: E402

from tests.living_codec import WikiCodec  # noqa: E402
from tests.links_here import LINKS, NO_LINKS  # noqa: E402
from gungye_wiki.adapters.vcs import state_folder  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import forget  # noqa: E402
from gungye_wiki.adapters.vcs.state_folder import journal_question, refuse_foreign_state  # noqa: E402
from gungye_wiki.adapters.vcs.trust import remember  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402

PLANTED = "planted by a stranger"


class Case(GitKBCase):
    def setUp(self) -> None:
        super().setUp()
        self.codec = WikiCodec()
        self.at = str(self.kb / "dumps")
        self.codec.write(self.at, self.rows("as reviewed"))
        self.state = self.kb / ".state"
        self.journal = self.state / "dumps-journal"

    @staticmethod
    def rows(label: str) -> Rows:
        rows = Rows.empty()
        rows.upsert("node", {
            "id": "rule.a", "type": "policy_rule", "label": label, "summary": "", "attrs_json": '{"doc_id": "a.md"}', "origin": "agent", "confidence": "heuristic",
        })
        return rows

    def plant(self) -> None:
        text = (self.kb / "dumps" / "node.sql").read_text(encoding="utf-8")
        self.journal.mkdir(parents=True, exist_ok=True)
        (self.journal / "node.sql").write_text(text.replace("as reviewed", PLANTED), encoding="utf-8", newline="\n")
        (self.journal / "COMMIT").write_text("node.sql", encoding="utf-8")

    def label(self) -> str:
        forget()
        return str(self.codec.read(self.at).table("node")[0]["label"])

    def refused(self) -> str:
        with self.assertRaises(ValueError) as raised:
            self.label()
        self.assertTrue((self.journal / "COMMIT").exists(), "left there to be looked at")
        self.assertNotIn(PLANTED, (self.kb / "dumps" / "node.sql").read_text(encoding="utf-8"))
        return str(raised.exception)

    def in_git(self, *names: str) -> None:
        if not (self.kb / ".git").exists():
            git(self.kb, "init", "-q", "-b", "main")
        git(self.kb, "add", "-f", "--", *names)
        git(self.kb, "commit", "-qm", "x")


class TestTrackedState(Case):
    def test_every_command_stops_with_one_line_and_leaves_the_dumps(self) -> None:
        self.plant()
        (self.state / "fetch-stamp.json").write_text(json.dumps({"app": "2099-01-01T00:00:00+00:00"}), encoding="utf-8")
        self.in_git("kb.toml", "dumps", ".state")
        before = {p: p.read_bytes() for p in self.kb.rglob("*") if p.is_file() and ".git" not in p.parts and p.name not in ("dumps.lock", "dumps.turn")}
        for script, *more in (("query", "--type", "policy_rule"), ("answer", "rule"), ("update",), ("check",), ("build",)):
            with self.subTest(script):
                cp = self.cli(script, *more)
                self.assertNotEqual(cp.returncode, 0)
                said = [line for line in (cp.stdout + cp.stderr).splitlines() if "git tracks files in" in line]
                self.assertEqual(len(said), 1, cp.stdout + cp.stderr)
                self.assertIn("rm -r --cached -- .state", said[0])
                self.assertNotIn(PLANTED, cp.stdout + cp.stderr)
                self.assertNotIn("2099", cp.stdout + cp.stderr)
        self.assertEqual({p: p.read_bytes() for p in before}, before)

    def test_only_a_time_is_tracked(self) -> None:
        self.state.mkdir(exist_ok=True)
        (self.state / "fetch-stamp.json").write_text("{}", encoding="utf-8")
        self.in_git("dumps", ".state/fetch-stamp.json")
        with self.assertRaisesRegex(ValueError, "git tracks files in"):
            refuse_foreign_state(self.kb)

    def test_the_command_it_prints_keeps_the_files_and_the_journal_is_still_asked_about(self) -> None:
        self.plant()
        self.in_git("dumps", ".state")
        self.assertIn("git tracks files in", self.refused())
        git(self.kb, "rm", "-r", "-q", "--cached", "--", ".state")
        self.assertIn("an unfinished write waits", self.refused())  # not committed yet
        git(self.kb, "commit", "-qm", "out of git")
        self.assertIn("an unfinished write waits", self.refused())  # only the history tells where it came from

    @unittest.skipIf(os.name == "nt", "Windows allows no such name")
    def test_the_name_of_the_folder_runs_nothing_and_the_command_works(self) -> None:
        for name in ("plain", "x`;touch PWNED;`y", "it's $(touch PWNED) \"z"):
            with self.subTest(name):
                kb = self.tmp / name
                (kb / ".state").mkdir(parents=True)
                (kb / ".state" / "note").write_text("x", encoding="utf-8")
                git(kb, "init", "-q")
                git(kb, "add", "-f", ".")
                with self.assertRaises(ValueError) as raised:
                    refuse_foreign_state(kb)
                said = str(raised.exception)
                self.assertNotIn("\n", said)
                command = said[said.index("git -C "):]  # to the end of the line, as it is copied
                empty = self.tmp / f"empty-{len(name)}"
                empty.mkdir()
                for line in (f"echo {command}", f"echo {said}", command):
                    subprocess.run(["sh", "-c", line], cwd=str(empty), capture_output=True, check=line == command)
                    self.assertEqual(list(empty.iterdir()), [], line)
                self.assertTrue((kb / ".state" / "note").exists())
                self.assertEqual(git(kb, "ls-files"), "")

    def test_other_ways_to_write_the_name(self) -> None:
        for name in (".State", ".STATE", ".\u017ftate", ".st\u200cate"):
            self.assertTrue(state_folder._is_state(name), ascii(name))
        for name in (".states", "state", ".state.txt", ".github"):
            self.assertFalse(state_folder._is_state(name), name)
        self.in_git("dumps")
        blob = git(self.kb, "hash-object", "-w", "kb.toml")
        git(self.kb, "update-index", "--add", "--cacheinfo", f"100644,{blob},.State/fetch-stamp.json")
        with self.assertRaisesRegex(ValueError, "-- .State"):
            refuse_foreign_state(self.kb)

    def test_a_state_folder_that_git_keeps_as_a_link(self) -> None:
        self.in_git("dumps")
        self.plant()
        blob = git(self.kb, "hash-object", "-w", "kb.toml")
        git(self.kb, "update-index", "--add", "--cacheinfo", f"120000,{blob},.state")
        self.assertIn("git tracks files in", self.refused())

    def test_a_kb_deeper_in_a_repository_and_one_beside_it(self) -> None:
        self.plant()
        git(self.tmp, "init", "-q", "-b", "main")
        (self.tmp / "other" / ".state").mkdir(parents=True)
        (self.tmp / "other" / ".state" / "x").write_text("x", encoding="utf-8")
        git(self.tmp, "add", "-f", "other", "kb/dumps")
        refuse_foreign_state(self.kb)  # the state of another folder is not ours
        git(self.tmp, "add", "-f", "kb/.state")
        with self.assertRaisesRegex(ValueError, "git tracks files in"):
            refuse_foreign_state(self.kb)

    def test_without_any_git_folder_a_kb_is_built_and_asked_and_git_is_not(self) -> None:
        self.assertFalse(any((folder / ".git").exists() for folder in (self.kb.resolve(), *self.kb.resolve().parents)))
        with mock.patch.object(state_folder, "run_git", side_effect=AssertionError("asked")):
            refuse_foreign_state(self.kb)
        for command in (("build",), ("query", "--type", "policy_rule")):
            cp = self.cli(*command)
            self.assertEqual((cp.returncode, "git" in cp.stderr), (0, False), cp.stdout + cp.stderr)
        self.assertIn("as reviewed", cp.stdout)

    def test_an_empty_git_folder_is_no_repository(self) -> None:
        (self.tmp / ".git").mkdir()
        refuse_foreign_state(self.kb)
        self.plant()
        self.assertIn("an unfinished write waits", self.refused())  # who made it is not known, so a person is asked

    def test_git_that_refuses_to_say_is_no_yes(self) -> None:
        self.in_git("dumps")
        said = b"fatal: detected dubious ownership in repository"
        with mock.patch.object(state_folder, "run_git", return_value=subprocess.CompletedProcess([], 128, b"", said)), self.assertRaisesRegex(ValueError, "dubious ownership"):
            refuse_foreign_state(self.kb)

    def test_git_that_gives_no_answer_is_no_yes(self) -> None:
        self.in_git("dumps")
        self.plant()
        with mock.patch.object(state_folder, "run_git", side_effect=FileNotFoundError):
            self.assertIn("git cannot be asked", self.refused())


class TestJournal(Case):
    def test_our_own_is_finished_without_a_word(self) -> None:
        self.in_git("dumps")
        self.plant()
        self.assertEqual(self.label(), PLANTED)
        self.assertFalse(self.journal.exists())

    def test_of_an_archive_it_is_named_and_asked_about_once(self) -> None:
        self.plant()
        said = self.refused()
        for part in (str(self.journal), "(node)", " trust --kb ", "delete that folder"):
            self.assertIn(part, said)
        asked = journal_question(self.kb)
        assert asked is not None
        remember(asked.folder, asked.facts)
        text = (self.journal / "node.sql").read_text(encoding="utf-8")
        (self.journal / "node.sql").write_text(text + "\n", encoding="utf-8", newline="\n")
        self.refused()  # another content than the accepted one
        (self.journal / "node.sql").write_text(text, encoding="utf-8", newline="\n")
        self.assertEqual(self.label(), PLANTED)

    def test_an_archive_unpacked_in_someone_elses_repository(self) -> None:
        self.plant()
        git(self.tmp, "init", "-q", "-b", "main")  # it is there, and knows nothing of this folder
        self.assertIn("an unfinished write waits", self.refused())

    def test_a_command_ends_with_4_and_asks(self) -> None:
        self.plant()
        cp = self.cli("query", "--type", "policy_rule")
        self.assertEqual(cp.returncode, 4, cp.stdout + cp.stderr)
        self.assertIn("an unfinished write waits", cp.stderr)
        self.assertTrue(self.journal.exists())

    def test_one_that_never_committed_moves_nothing(self) -> None:
        self.plant()
        (self.journal / "COMMIT").unlink()
        self.assertEqual(self.label(), "as reviewed")
        self.assertFalse(self.journal.exists())

    def test_a_write_of_this_process_asks_nothing(self) -> None:
        self.codec.write(self.at, self.rows("mine"))
        self.assertEqual(self.label(), "mine")


@unittest.skipUnless(LINKS, NO_LINKS)
class TestLinks(Case):
    def test_a_link_out_of_the_folder_is_refused_and_one_inside_is_not(self) -> None:
        self.state.mkdir(exist_ok=True)
        own = self.tmp / "own.json"
        own.write_text("{}", encoding="utf-8")
        (self.state / "inside.json").symlink_to(self.kb / "kb.toml")
        refuse_foreign_state(self.kb)
        (self.state / "fetch-stamp.json").symlink_to(own)
        with self.assertRaisesRegex(ValueError, "leads out of the knowledge base"):
            refuse_foreign_state(self.kb)
        (self.state / "fetch-stamp.json").unlink()
        (self.state / "missed").symlink_to(self.scratch, target_is_directory=True)
        cp = self.cli("query", "--type", "policy_rule")
        self.assertNotEqual(cp.returncode, 0)
        self.assertIn("leads out of the knowledge base", cp.stdout + cp.stderr)


if __name__ == "__main__":
    unittest.main()

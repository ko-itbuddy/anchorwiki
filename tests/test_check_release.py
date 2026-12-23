"""No version tag while something is missing for exactly that commit. Neither git nor GitHub is asked here."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: E402, F401 - settings of its own

sys.path[:0] = [str(Path(__file__).resolve().parent)]

import check_release as script  # noqa: E402

COMMIT, OTHER = "a" * 40, "b" * 40
PARTS = [f"tests (windows-latest, {n}/4)" for n in range(1, 5)] + ["every test once (windows-latest)", "checks (windows-latest)"]


class TestCheckRelease(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.records, self.notes, self.words = self.top / "records", self.top / "notes.md", self.top / "words.txt"
        self.words.write_text("# a made-up name\nquillfeather\n", encoding="utf-8")
        self.notes.write_text(f"New.\n\nPictures are still shown.\n\n{COMMIT}\n", encoding="utf-8")
        for check in ("macos", "linux", "apple-git"):
            script.write_record(self.records, COMMIT, check, "ok")
        self.look("PASS a reviewer\nOPEN Pictures are still shown\n")
        self.runs = [{"databaseId": 7, "event": "workflow_dispatch", "headSha": COMMIT, "status": "completed", "conclusion": "success"}]
        self.jobs = [{"name": name, "conclusion": "success"} for name in PARTS]
        self.said: dict[str, tuple[int, str]] = {
            "git rev-parse": (0, COMMIT + "\n"), "git show": (0, '__version__ = "1.2.0"\n'), "git remote": (0, script.REPO_URL + ".git\n"), "git fetch": (0, ""),
            "git branch": (0, "  origin/next\n"), "git merge-base": (0, ""), "git ls-remote": (0, ""), "git show-ref": (1, ""), "git tag": (0, ""),
        }
        self.ran: list[list[str]] = []
        self.enterContext(mock.patch.object(script, "_run", self.answer))
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop(script.RUNS, None)

    def look(self, text: str) -> None:
        (self.records / COMMIT / "security-look.txt").write_text(text, encoding="utf-8")

    def answer(self, command: list[str], *_: object, **__: object) -> tuple[int, str]:
        self.ran.append(command)
        key = " ".join(command[:2])
        if key == "gh run":
            return self.said.get(key) or (0, json.dumps(self.runs if command[2] == "list" else {"jobs": self.jobs}))
        return self.said[key]

    def call(self, verb: str = "ready", version: str = "1.2.0") -> tuple[int, str]:
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            code = script.main([verb, version, "HEAD", "--notes", str(self.notes), "--records", str(self.records), "--private-words", str(self.words)])
        return code, out.getvalue()

    def refused(self, *words: str) -> None:
        self.ran.clear()
        code, out = self.call("tag")
        self.assertEqual(code, 1, out)
        for word in words:
            self.assertIn(word, out)
        self.assertEqual(out.count("MISSING "), len(words), out)
        self.assertFalse([one for one in self.ran if one[:2] in (["git", "tag"], ["git", "push"])])

    def test_the_tag_is_made_for_this_commit_and_nothing_is_pushed(self) -> None:
        self.assertEqual(self.call()[0], 0)
        self.assertFalse([one for one in self.ran if one[:2] == ["git", "tag"]])
        code, out = self.call("tag")
        self.assertEqual(code, 0, out)
        self.assertIn(["git", "tag", "-a", "v1.2.0", COMMIT, "-m", "AnchorWiki 1.2.0"], self.ran)
        self.assertFalse([one for one in self.ran if one[:2] == ["git", "push"]])

    def test_each_record_is_needed_and_counts_for_its_own_commit_and_system_only(self) -> None:
        for check, name in (("macos", "macOS"), ("linux", "Linux"), ("apple-git", "Apple's git")):
            file = script.record_file(self.records, COMMIT, check)
            good = file.read_text(encoding="utf-8")
            for wrong in (None, "", "[]", good.replace(COMMIT, OTHER), good.replace(f'"{check}"', '"windows"')):
                with self.subTest(check=check, wrong=wrong):
                    file.unlink(missing_ok=True) if wrong is None else file.write_text(wrong, encoding="utf-8")
                    self.refused(f"MISSING {name}")
            file.write_text(good, encoding="utf-8")
        self.assertEqual(self.call()[0], 0)

    def test_the_security_look_and_its_open_findings(self) -> None:
        for text, said in (
            ("", "an independent security look"), ("FAIL a reviewer\nOPEN none\n", "an independent security look"), ("PASS\nOPEN none\n", "an independent security look"),
            ("PASS a reviewer\n", "what the security look left open"), ("PASS a reviewer\nlinks are open\n", "what the security look left open"),
            ("PASS a reviewer\nOPEN none\nOPEN Pictures are still shown\n", "what the security look left open"),
            ("PASS a reviewer\nOPEN Pictures are still shown\nOPEN links lead away\n", "the open finding of the security look: links lead away"),
        ):
            with self.subTest(text=text):
                self.look(text)
                self.refused(said)
        self.look("PASS a reviewer\nOPEN none\n")
        self.assertEqual(self.call()[0], 0)
        (self.records / COMMIT / "security-look.txt").unlink()
        self.refused("an independent security look")

    def test_windows_needs_the_newest_run_with_every_part(self) -> None:
        good_runs, good_jobs = self.runs, self.jobs
        for runs in ([], [good_runs[0] | {"headSha": OTHER}], [good_runs[0] | {"event": "pull_request"}], [good_runs[0] | {"status": "in_progress", "conclusion": ""}],
                     [good_runs[0], good_runs[0] | {"databaseId": 8, "conclusion": "failure"}]):
            with self.subTest(runs=runs):
                self.runs = runs
                self.refused("MISSING Windows")
        self.runs = good_runs
        for left_out in range(len(PARTS)):
            for jobs in (good_jobs[:left_out] + good_jobs[left_out + 1 :], [job | {"conclusion": "skipped"} if n == left_out else job for n, job in enumerate(good_jobs)]):
                with self.subTest(jobs=jobs):
                    self.jobs = jobs
                    self.refused("MISSING Windows")
        self.jobs = good_jobs
        for answer in ((127, "no gh"), (0, "no json"), (0, "{}")):
            with self.subTest(answer=answer):
                self.said["gh run"] = answer
                self.refused("MISSING Windows")

    def test_before_1_0_0_the_run_on_macos_is_enough(self) -> None:
        script.record_file(self.records, COMMIT, "linux").unlink()
        self.runs = []
        self.refused("MISSING Linux", "MISSING Windows")
        self.said["git show"] = (0, '__version__ = "0.9.0"\n')
        self.assertEqual(self.call(version="0.9.0")[0], 0)
        script.record_file(self.records, COMMIT, "macos").unlink()
        code, out = self.call(version="0.9.0")
        self.assertEqual((code, out.count("MISSING ")), (1, 1), out)
        self.assertIn("MISSING macOS", out)

    def test_what_git_says_about_the_commit_and_the_number(self) -> None:
        for command, answer, said in (
            ("git show", (0, '__version__ = "1.2.0.dev0"\n'), "calls itself 1.2.0.dev0"), ("git show", (128, ""), "the version 1.2.0"),
            ("git remote", (0, "https://github.com/someone/else.git\n"), "origin has to be"), ("git fetch", (1, "no network"), "a look at origin"),
            ("git branch", (0, ""), "no branch there holds it"), ("git merge-base", (1, ""), "a commit that main can move to"),
            ("git ls-remote", (0, f"{OTHER}\trefs/tags/v1.2.0\n"), "a number that is still free"), ("git ls-remote", (128, ""), "a number that is still free"),
            ("git show-ref", (0, ""), "is on this computer"),
        ):
            with self.subTest(command=command, answer=answer), mock.patch.dict(self.said, {command: answer}):
                self.refused(said)

    def test_the_release_text_is_there_and_all_is_named_at_once(self) -> None:
        self.look("PASS a reviewer\nOPEN none\n")
        self.notes.write_text(" \n", encoding="utf-8")
        self.refused("the release text")
        self.notes.unlink()
        script.record_file(self.records, COMMIT, "linux").unlink()
        self.runs = []
        self.refused("the release text", "MISSING Linux", "MISSING Windows")

    def test_the_release_text_names_this_commit_in_full(self) -> None:
        for named in ("", COMMIT[:12], OTHER):
            with self.subTest(named=named):
                self.notes.write_text(f"Pictures are still shown.\n\n{named}\n", encoding="utf-8")
                self.refused(f"the full commit in the release text: {COMMIT}")

    def test_a_private_word_is_told_by_its_line_only(self) -> None:
        self.notes.write_text("New.\n\nThanks to Quillfeather. Pictures are still shown.\n\n" + COMMIT, encoding="utf-8")
        self.refused("look at line 3")
        self.assertNotIn("uillfeather", self.call()[1])
        for text in (None, "# nothing\n", "("):  # not there, empty, no expression
            with self.subTest(text=text):
                self.words.unlink(missing_ok=True) if text is None else self.words.write_text(text, encoding="utf-8")
                self.assertEqual(self.call()[0], 2)

    def test_what_cannot_start(self) -> None:
        self.assertEqual(self.call(version="1.2.0.dev0")[0], 2)
        self.records = script.ROOT / "records"
        self.assertEqual(self.call()[0], 2)
        self.records = self.top / "records"
        with mock.patch.dict(os.environ, {script.RUNS: "1"}):
            self.assertEqual(self.call()[0], 2)
        self.said["git rev-parse"] = (128, "")
        self.assertEqual(self.call()[0], 2)

    def apple(self) -> tuple[int, str]:
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out), mock.patch.object(script.platform, "system", return_value="Darwin"):
            return script.main(["apple-git", "HEAD", "--records", str(self.records)]), out.getvalue()

    def test_apples_git_is_recorded_only_when_every_step_passed_with_it(self) -> None:
        file = script.record_file(self.records, COMMIT, "apple-git")
        steps = ["git clone", "git fetch", "git checkout", "uv run"]
        self.said |= dict.fromkeys(steps, (0, "")) | {"git --version": (0, "git version 2.50.1 (Apple Git-155)\n")}
        for failed in steps:
            with self.subTest(failed=failed), mock.patch.dict(self.said, {failed: (1, "no")}):
                script.write_record(self.records, COMMIT, "apple-git", "from before")
                self.assertEqual(self.apple()[0], 1)
                self.assertFalse(file.exists())
        with mock.patch.dict(self.said, {"git --version": (0, "git version 2.51.0\n")}):
            self.assertEqual(self.apple()[0], 2)
            self.assertFalse(file.exists())
        self.assertEqual(self.apple()[0], 0)
        self.assertIn("Apple Git", json.loads(file.read_text(encoding="utf-8"))["said"])


if __name__ == "__main__":
    unittest.main()

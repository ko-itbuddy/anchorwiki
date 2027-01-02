"""No version tag while something is missing for exactly that commit. Neither git nor GitHub is asked here."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: E402, F401 - settings of its own

sys.path[:0] = [str(Path(__file__).resolve().parent)]

import check_release as script  # noqa: E402
import publish_examples  # noqa: E402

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
        self.branch = (0, f"{COMMIT}\trefs/heads/release/1.2.0\n")
        self.public = (0, self.seen(["v1.2.0"], ["What goes into 1.2.0"]))
        self.ran: list[list[str]] = []
        self.enterContext(mock.patch.object(script, "_run", self.answer))
        self.examples = script._examples
        self.of_examples: list[str] = []  # what `ready` hears of the public example repository
        self.enterContext(mock.patch.object(script, "_examples", lambda commit: iter(self.of_examples)))
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop(script.RUNS, None)

    def test_only_matching_release_labels_require_load_and_comparison(self) -> None:
        data = json.loads(self.public[1])
        repo = data["data"]["repository"]
        repo["pinnedIssues"]["nodes"][0]["issue"]["labels"] = {"nodes": [{"name": "perf:search"}]}
        repo["milestones"]["nodes"][0]["issues"] = {"nodes": [{"labels": {"nodes": [{"name": "perf:cli"}]}}]}
        repo["pinnedIssues"]["nodes"].append({"issue": {"title": "1.2.01", "labels": {"nodes": [{"name": "performance"}]}}})
        self.public = (0, json.dumps(data))

        def problems() -> list[str]:
            return list(script._in_public("1.2.0", COMMIT, self.records))

        self.assertEqual(len(problems()), 2)
        areas = ["perf:cli", "perf:search"]
        script.write_record(self.records, COMMIT, "macos", "ok", perf_areas=areas)
        self.assertIn("windows.json", problems()[0])  # a record of a Mac counts for no load run
        script.write_record(self.records, COMMIT, "linux", "ok", perf_areas=areas)
        self.assertIn("windows.json", problems()[0])  # nor does one of Linux
        windows = script.write_record(self.records, COMMIT, "windows", "ok", perf_areas=areas)
        good = windows.read_text(encoding="utf-8")
        for unreadable in ("{", "[]", good.replace(COMMIT, OTHER)):
            windows.write_text(unreadable, encoding="utf-8")
            self.assertIn("windows.json", problems()[0])
        windows.write_text(good, encoding="utf-8")
        path = self.records / COMMIT / "bench.json"
        rows: list[dict[str, object]] = [{"name": n, "new": {}, "old": {}} for n in ("ask", "look", "record")]
        for against, measured, expected in [(COMMIT, rows, 1), (OTHER, rows[:2], 1), (OTHER, rows, 0)]:
            path.write_text(json.dumps({"machine": "Windows 11", "against": against, "measured": measured}), encoding="utf-8")
            self.assertEqual(len(problems()), expected)
        path.write_text(path.read_text(encoding="utf-8").replace('"old": {}', '"old": {"wrong": "failed"}'), encoding="utf-8")
        self.assertEqual(len(problems()), 3)
        for machine in ("Darwin 27.2", "Linux 6.8"):
            path.write_text(json.dumps({"machine": machine, "against": OTHER, "measured": rows}), encoding="utf-8")
            self.assertIn("measure on Windows", problems()[0])
        path.write_text("{", encoding="utf-8")
        self.assertIn("bench.json", problems()[0])

    def look(self, text: str) -> None:
        (self.records / COMMIT / "security-look.txt").write_text(text, encoding="utf-8")

    def seen(self, milestones: list[str], pinned: list[str]) -> str:
        return json.dumps({"data": {"repository": {"milestones": {"nodes": [{"title": one} for one in milestones]},
                                                   "pinnedIssues": {"nodes": [{"issue": {"title": one}} for one in pinned]}}}})

    def answer(self, command: list[str], *_: object, **__: object) -> tuple[int, str]:
        self.ran.append(command)
        key = " ".join(command[:2])
        if key == "gh run":
            return self.said.get(key) or (0, json.dumps(self.runs if command[2] == "list" else {"jobs": self.jobs}))
        if key == "gh api":
            return self.public
        if key == "git ls-remote" and command[3].startswith("refs/heads/"):
            return self.branch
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

    def test_from_1_0_0_on_nothing_is_only_a_note(self) -> None:
        script.record_file(self.records, COMMIT, "linux").unlink()
        self.assertNotIn("NOTE", self.call()[1])

    def test_the_public_examples_have_to_be_those_of_this_commit(self) -> None:
        self.of_examples = ["the examples of this commit in the public repository"]
        self.refused("the examples of this commit")

    def test_an_example_repository_that_cannot_be_cloned_is_missing(self) -> None:
        with mock.patch.dict(self.said, {"git clone": (128, "fatal: unable to access")}):
            found = list(self.examples(COMMIT))
        self.assertEqual(len(found), 1)
        self.assertIn(publish_examples.URL, found[0])
        self.assertIn("unable to access", found[0])

    def test_a_clone_of_the_examples_is_compared_with_this_commit(self) -> None:
        for differs, expected in (([], 0), (["tea/docs/brew.md: another content"], 1)):
            with self.subTest(differs=differs), mock.patch.dict(self.said, {"git clone": (0, "")}), mock.patch.object(publish_examples, "differences", return_value=differs) as compared:
                found = list(self.examples(COMMIT))
                self.assertEqual(len(found), expected, found)
                self.assertEqual(compared.call_args.args[1], COMMIT)
                self.assertIn(["git", "clone", "--quiet", "--depth", "1"], [one[:5] for one in self.ran])

    def test_the_tag_is_made_for_this_commit_and_nothing_is_pushed(self) -> None:
        self.assertEqual(self.call()[0], 0)
        self.assertFalse([one for one in self.ran if one[:2] == ["git", "tag"]])
        code, out = self.call("tag")
        self.assertEqual(code, 0, out)
        self.assertIn(["git", "tag", "-a", "v1.2.0", COMMIT, "-m", "Gungye Wiki 1.2.0"], self.ran)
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

    def test_a_whole_run_on_a_windows_computer_of_ours_counts_too(self) -> None:
        self.runs = []
        self.refused("MISSING Windows")
        script.write_record(self.records, COMMIT, "windows", "ok")
        self.assertEqual(self.call()[0], 0)

    def test_0_8_0_needs_all_three_systems(self) -> None:
        script.record_file(self.records, COMMIT, "linux").unlink()
        self.runs = []
        self.said["git show"] = (0, '__version__ = "0.8.0"\n')
        self.branch = (0, f"{COMMIT}\trefs/heads/release/0.8.0\n")
        self.public = (0, self.seen(["v0.8.0"], ["What goes into 0.8.0"]))
        code, out = self.call(version="0.8.0")
        self.assertEqual((code, "MISSING Linux" in out, "MISSING Windows" in out, "NOTE" in out), (1, True, True, False), out)

    def test_before_1_0_0_the_run_on_macos_is_enough(self) -> None:
        script.record_file(self.records, COMMIT, "linux").unlink()
        self.runs = []
        self.refused("MISSING Linux", "MISSING Windows")
        self.said["git show"] = (0, '__version__ = "0.9.0"\n')
        self.branch = (0, f"{COMMIT}\trefs/heads/release/0.9.0\n")
        self.public = (0, self.seen(["v0.9.0"], ["What goes into 0.9.0"]))
        code, out = self.call(version="0.9.0")
        self.assertEqual((code, out.count("NOTE Linux: "), out.count("NOTE not run, and the release text has to say so: Windows: ")), (0, 1, 1), out)
        script.write_record(self.records, COMMIT, "linux", "ok")
        self.runs = [{"databaseId": 7, "event": "workflow_dispatch", "headSha": COMMIT, "status": "completed", "conclusion": "success"}]
        self.assertNotIn("NOTE", self.call(version="0.9.0")[1])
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

    def test_the_branch_on_github_is_at_this_commit(self) -> None:
        for answer, said in (((0, ""), "it is not there"), ((0, f"{OTHER}\trefs/heads/release/1.2.0\n"), f"it is at {OTHER}"),
                             ((0, f"{COMMIT}\trefs/heads/old/refs/heads/release/1.2.0\n"), "it is not there"), ((128, "no network"), "could not be asked: no network")):
            with self.subTest(said):
                self.branch = answer
                self.refused(said)

    def test_the_milestone_and_the_pinned_issue_are_there(self) -> None:
        for milestones, pinned, said in (
            ([], ["What goes into 1.2.0"], "the milestone v1.2.0"), (["v1.2.01", "v1.2"], ["1.2.0"], "the milestone v1.2.0"),
            (["v1.2.0"], [], "a pinned issue with 1.2.0"), (["v1.2.0"], ["11.2.0", "1.2.01", "1.2.0.1", "1.2"], "a pinned issue with 1.2.0"),
        ):
            with self.subTest(milestones=milestones, pinned=pinned):
                self.public = (0, self.seen(milestones, pinned))
                self.refused(said)
        for title in ("1.2.0", "v1.2.0", "In 1.2.0.", "1.2.0에서 만드는 것"):
            with self.subTest(title):
                self.public = (0, self.seen(["v1.2.0"], [title]))
                self.assertEqual(self.call()[0], 0)

    def test_github_that_cannot_be_asked_is_missing(self) -> None:
        for answer in ((1, "not logged in"), (0, ""), (0, "[]"), (0, '{"data": {"repository": null}}')):
            with self.subTest(answer=answer):
                self.public = answer
                self.refused("the milestone and the pinned issue: GitHub could not be asked")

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


class TestPush(unittest.TestCase):
    """With git itself, between two made-up folders. Only the address of origin and the security look are answered here."""

    def setUp(self) -> None:
        top = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.server, self.work, self.words = top / "server", top / "work", top / "words.txt"
        self.words.write_text("quillfeather\n", encoding="utf-8")
        self.audit = (0, "")
        self.address = script.REPO_URL + ".git\n"
        self.enterContext(mock.patch.object(script, "_run", self.answer))
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop(script.RUNS, None)
        self.server.mkdir()
        self.work.mkdir()
        self.git("init", "-q", "--bare", at=self.server)
        self.git("init", "-q", "-b", "release/1.2.0")
        self.git("remote", "add", "origin", self.server.as_uri())
        self.git("config", "user.name", "Example Person")
        self.git("config", "user.email", "1+person@users.noreply.github.com")
        self.first = self.commit("feat: the beginning")
        self.git("push", "-q", "origin", "release/1.2.0")

    def git(self, *args: str, at: Path | None = None) -> str:
        return subprocess.run(["git", *args], cwd=at or self.work, check=True, capture_output=True, encoding="utf-8").stdout.strip()

    def commit(self, message: str, text: str = "", *more: str) -> str:
        (self.work / "notes.txt").write_text(f"{message}\n{text}\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message, *more)
        return self.git("rev-parse", "HEAD")

    def answer(self, command: list[str], *_: object, **__: object) -> tuple[int, str]:
        if command[:3] == ["git", "remote", "get-url"]:
            return 0, self.address
        if "scripts/security_audit.py" in command:
            return self.audit
        done = subprocess.run(command, cwd=self.work, capture_output=True, encoding="utf-8")
        return done.returncode, done.stdout if done.returncode == 0 else done.stdout + done.stderr

    def push(self, code: int, *more: str) -> str:
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            got = script.main(["push", "1.2.0", "HEAD", "--private-words", str(self.words), *more])
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def there(self) -> str:
        return self.git("for-each-ref", "--format=%(objectname) %(refname)", at=self.server)

    def refused(self, *words: str) -> str:
        before = self.there()
        out = self.push(1)
        for word in words:
            self.assertIn(word, out)
        self.assertEqual(out.count("MISSING "), len(words), out)
        self.assertEqual(self.there(), before)
        return out

    def test_good_work_goes_to_the_branch_and_nothing_else_does(self) -> None:
        new = self.commit("feat: more")
        self.git("tag", "-a", "v1.2.0", "-m", "made too early")
        self.git("config", "push.followTags", "true")
        self.push(0)
        self.assertEqual(self.there(), f"{new} refs/heads/release/1.2.0")
        self.assertIn("already", self.push(0))

    def test_an_address_of_a_person_is_named_by_its_commit_only(self) -> None:
        new = self.commit("feat: more", "", "--author", "Example Guest <guest@example.org>")
        out = self.refused(f"author and committer of {new[:7]}")
        self.assertNotIn("guest@", out)
        self.push(0, "--author", "guest@example.org")

    def test_a_private_word_in_any_new_commit(self) -> None:
        self.commit("feat: more", "by Quillfeather")
        self.commit("feat: taken out again")
        self.commit("feat: thanks to Quillfeather")
        self.commit("feat: the last", "", "--author", "Quillfeather <2+other@users.noreply.github.com>")
        out = self.refused("notes.txt:2 in commit", "notes.txt:1 in commit", "message of", "message of")
        self.assertNotIn("uillfeather", out)

    def test_a_security_look_that_fails(self) -> None:
        self.commit("feat: more")
        for code in (1, 2, 4):
            with self.subTest(code):
                self.audit = (code, "")
                self.refused(f"a security look that passes (exit {code})")

    def test_the_branch_moves_only_forward_and_is_not_made_here(self) -> None:
        self.commit("feat: from another computer")
        self.git("push", "-q", "origin", "release/1.2.0")
        self.git("reset", "-q", "--hard", self.first)
        self.commit("feat: more")
        self.refused("a commit that release/1.2.0 can move to")
        self.git("update-ref", "-d", "refs/heads/release/1.2.0", at=self.server)
        self.refused("release/1.2.0 on GitHub: it is not there")

    def test_another_origin_cannot_start(self) -> None:
        self.commit("feat: more")
        self.address = "https://example.org/other.git\n"
        self.push(2)


if __name__ == "__main__":
    unittest.main()

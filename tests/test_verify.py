"""What tests/verify.py decides by itself; the whole run is tried by hand and in CI's own steps."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests")]

import verify  # noqa: E402


class TestVerify(unittest.TestCase):
    def test_every_command_of_the_ci_checks_is_taken(self) -> None:
        action = (ROOT / ".github/actions/verify/action.yml").read_text(encoding="utf-8")
        found = verify.ci_checks(action)
        self.assertEqual(len(found), len(re.findall(r"uv run scripts/", action)))
        self.assertIn("scripts/security_audit.py --include-git-history", found)
        self.assertIn("scripts/check.py --kb examples/shop/kb", found)

    def test_each_test_is_in_exactly_one_job(self) -> None:
        names = {"test_a.py": [f"test_a.T.test_{i}" for i in range(7)], "test_b.py": ["test_b.T.test_x"], "test_c.py": ["c", "c"]}
        jobs = verify.plan(names, {"test_a.py": 3 * verify.SPLIT_OVER, "test_b.py": 900.0, "test_c.py": 900.0})
        parts = [tests for file, tests in jobs if file == "test_a.py"]
        self.assertEqual(len(parts), 3)
        self.assertEqual(sorted(t for part in parts for t in part), names["test_a.py"])
        self.assertEqual([tests for file, tests in jobs if file != "test_a.py"], [[], []])

    def test_a_private_word_is_told_by_its_place_only(self) -> None:
        diff = ("diff --git a/x.md b/x.md\n--- a/x.md\n+++ b/x.md\n@@ -3,2 +3,3 @@\n same\n-old Quillfeather\n+new\n+by QUILLFEATHER\n"
                "diff --git a/y.md b/y.md\n--- a/y.md\n+++ b/y.md\n@@ -0,0 +1 @@\n+++ quillfeather\n")
        where, read = verify.places_with([re.compile("quillfeather", re.I)], diff, "", "\x1eabc123\nfix: thanks, Quillfeather\n")
        self.assertEqual((where, read), (["x.md:5", "y.md:1", "message of abc123"], 3))

    def test_a_private_word_that_a_later_commit_took_away_is_found(self) -> None:
        one = "diff --git a/x.md b/x.md\n--- a/x.md\n+++ b/x.md\n@@ -1 +1,2 @@\n same\n+{}\n"
        commits = "\x1ebbb\n\n" + one.format("clean") + "\n\x1eaaa\n\n" + one.format("Quillfeather")
        where, read = verify.places_with([re.compile("quillfeather", re.I)], one.format("clean"), commits, "")
        self.assertEqual((where, read), (["x.md:2 in commit aaa"], 1))

    def test_a_private_word_written_while_merging_is_found(self) -> None:
        """Real git: the word stands only in the resolution of a conflict, and the next commit takes it away."""
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args: str, ok: bool = True) -> str:
                done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false",
                                       "-c", "core.quotePath=false", *args], cwd=tmp, capture_output=True, encoding="utf-8")
                self.assertEqual(done.returncode == 0, ok, done.stderr)
                return done.stdout

            def write(text: str, name: str = "a.md") -> None:
                Path(tmp, name).write_text(text, encoding="utf-8", newline="\n")
                git("add", ".")

            git("init", "-q", "-b", "main")
            write("top\none\nend\n")
            git("commit", "-qm", "start")
            git("switch", "-qc", "side")
            write("top\nside\nend\n")
            git("commit", "-qm", "side")
            git("switch", "-q", "main")
            write("top\nmain\nend\n")
            write("x\n", "까마귀.md")
            git("commit", "-qm", "main")
            git("merge", "side", ok=False)
            write("top\nside\nmain\nby Quillfeather\nend\n")
            git("commit", "-qm", "merge")
            merge = git("rev-parse", "--short", "HEAD").strip()
            write("top\nside\nmain\nend\n")
            git("commit", "-qm", "clean")
            commits = git("log", "-p", "-c", "--format=%x1e%h", "main~2^..main")
            words = [re.compile("quillfeather", re.I)]
            self.assertEqual(verify.places_with(words, "", commits, "")[0], [f"a.md:4 in commit {merge}"])
            self.assertEqual(len(verify.places_with([re.compile("^(side|main)$")], "", commits, "")[0]), 2)  # each where it was written
            self.assertEqual(len(verify.places_with([re.compile("까마귀")], "", commits, "")[0]), 1)

    def test_the_list_of_private_words_stays_outside_and_is_not_empty(self) -> None:
        with self.assertRaisesRegex(verify.CannotRun, "outside"):
            verify.private_words(ROOT / "README.md", ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "words"
            for text, why in (("# none\n\n", "empty"), ("(quillfeather\n", "cannot be read")):
                file.write_text(text, encoding="utf-8")
                with self.subTest(text=text), self.assertRaisesRegex(verify.CannotRun, why) as told:
                    verify.private_words(file, ROOT)
                self.assertNotIn("quillfeather", str(told.exception))

    @unittest.skipIf(os.name == "nt", "verify.py refuses to run on Windows")
    def test_a_job_ends_at_its_limit_and_when_all_is_stopped(self) -> None:
        sleep = [sys.executable, "-c", "import time; time.sleep(60)"]
        with tempfile.TemporaryDirectory() as tmp:
            place, log = Path(tmp), Path(tmp) / "log"
            self.assertEqual(verify.Processes().run(sleep, place, dict(os.environ), log, limit=0.2), 124)
            self.assertIn(b"stopped after", log.read_bytes())
            processes = verify.Processes()
            other = subprocess.Popen(sleep)
            try:
                with ThreadPoolExecutor(1) as pool:
                    job = pool.submit(processes.run, sleep, place, dict(os.environ), log)
                    while not processes._running:
                        time.sleep(0.01)
                    processes.stop()
                    self.assertEqual(job.result(10), -9)
                self.assertEqual(processes.run(sleep, place, dict(os.environ), log), 130)
                self.assertIsNone(other.poll())
            finally:
                other.kill()
                other.wait()

    @unittest.skipIf(os.name == "nt", "verify.py refuses to run on Windows")
    def test_only_a_folder_that_names_itself_and_a_process_that_is_gone_is_cleared(self) -> None:
        gone = subprocess.Popen([sys.executable, "-c", ""])
        gone.wait()
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp).resolve()

            def folder(name: str, process: object, named: str = "") -> Path:
                made = place / f"anchorwiki-verify-{name}"
                (made / "tests" / "closed").mkdir(parents=True)
                (made / "tests" / "closed" / "file").write_text("x", encoding="utf-8")
                if process is not None:
                    said = {"folder": str(place / f"anchorwiki-verify-{named or name}"), "process": process}
                    (made / verify.MARKER).write_text(json.dumps(said), encoding="utf-8")
                return made

            left = folder("left", gone.pid)
            (left / "tests" / "closed").chmod(0)
            stay = [folder("runs", os.getpid()), folder("unmarked", None), folder("copied", gone.pid, "left"), folder("odd", "?")]
            (place / "link").symlink_to(stay[2])
            self.assertEqual(verify.clear_left_behind(place), [left])
            self.assertFalse(left.exists())
            for one in stay:
                self.assertTrue((one / "tests" / "closed" / "file").is_file(), one)

    @unittest.skipIf(os.name == "nt", "verify.py refuses to run on Windows")
    def test_two_failed_runs_leave_no_more_than_one(self) -> None:
        """Whole runs of a small repository: nothing but the logs of the last failure stays."""
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        repo, place, cache = root / "repo", root / "place", root / "cache"
        place.mkdir()

        def commit(result: str, more: str = "") -> None:
            for name, text in (
                ("tests/test_small.py", "import tempfile, unittest\n\nclass T(unittest.TestCase):\n    def test_it(self):\n"
                                        f"        tempfile.mkdtemp()\n        self.assertEqual({result!r}, 'good')\n{more}"),
                ("scripts/fine.py", ""), (".github/actions/verify/action.yml", "      run: |\n        uv run scripts/fine.py --all\n"),
            ):
                (repo / name).parent.mkdir(parents=True, exist_ok=True)
                (repo / name).write_text(text, encoding="utf-8")
            for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-qm", result)):
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=repo, check=True)

        real = verify._ask

        def ask(command: list[str], cwd: Path, env: dict[str, str]) -> str:
            if command[0] != "uv":
                return real(command, cwd, env)
            (cwd / ".venv" / "bin").mkdir(parents=True)
            (cwd / ".venv" / "bin" / "python").symlink_to(sys.executable)
            return ""

        def run(*args: str) -> tuple[int, str]:
            with contextlib.redirect_stdout(io.StringIO()) as said:
                code = verify.main(["--jobs", "1", *args])
            self.assertEqual(list(place.iterdir()), [])  # clones, environment and the folder that the test left
            return code, said.getvalue()

        for ending in (signal.SIGTERM, signal.SIGHUP):
            self.addCleanup(signal.signal, ending, signal.getsignal(ending))
        with mock.patch.object(verify, "ROOT", repo), mock.patch.object(verify, "_ask", ask), mock.patch.object(verify.os, "nice"), \
                mock.patch.object(tempfile, "tempdir", str(place)), mock.patch.dict(os.environ, KAG_CACHE_DIR=str(cache)):
            for result in ("first", "second"):
                commit(result)
                code, said = run()
                self.assertEqual(code, 1, said)
                [log] = cache.rglob("*.log")
                self.assertIn(str(log), said)
                self.assertIn(f"'{result}' != 'good'", log.read_text(encoding="utf-8"))
            code, said = run("--no-tests")
            self.assertEqual(code, 0, said)
            self.assertRegex(said, "ok commit=.* tests=not-run checks=1 failed=0")
            self.assertEqual(list(cache.rglob("*.log")), [])
            commit("good")
            code, said = run()
            self.assertEqual(code, 0, said)
            self.assertIn("tests=1/1", said)
            commit("good", "        import sys; print('Ran 1 test in 0.1s', file=sys.stderr)\n")
            code, said = run()
            self.assertEqual(code, 1, said)
            self.assertIn("1 tests are known and 2 ran", said)
            self.assertIn("test_small.py: 1 known, 2 ran", said)
            self.assertEqual(len(list(cache.rglob("*test_small.py.log"))), 1)

    @unittest.skipIf(os.name == "nt", "verify.py refuses to run on Windows")
    def test_an_unknown_commit_ends_with_2(self) -> None:
        done = subprocess.run([sys.executable, str(ROOT / "tests/verify.py"), "no-such-commit"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("could not run", done.stderr)


if __name__ == "__main__":
    unittest.main()

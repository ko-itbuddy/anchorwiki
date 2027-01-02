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
import venv
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests")]

import tests  # noqa: E402, F401 - settings of its own
import bench  # noqa: E402
import ready_for_pr  # noqa: E402
import verify  # noqa: E402


class TestVerify(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop(verify.RUNS, None)  # a whole run sets it, and these tests start small runs of their own

    def test_perf_extends_changed_scope_without_enabling_other_jobs(self) -> None:
        with mock.patch.object(verify, "_resolved_base", return_value="base"), mock.patch.object(
            verify, "files_since", return_value=["test_verify.py"]
        ):
            files, selected = verify._selection(ROOT, None, True, False, False, "base", "head", {}, ["perf:cli"])
        self.assertEqual(set(files), selected | {"test_verify.py"})
        self.assertIn("test_gye_speed.py", selected)
        self.assertEqual(verify.job_env({}, "test_verify.py", selected), {})
        self.assertEqual(verify.job_env({}, "test_gye_speed.py", selected), {"GUNGYE_WIKI_LOAD_TESTS": "1"})

    def test_every_command_of_the_ci_checks_is_taken(self) -> None:
        action = (ROOT / ".github/actions/verify/action.yml").read_text(encoding="utf-8")
        found = verify.ci_checks(action)
        self.assertEqual(len(found), len(re.findall(r"uv run scripts/", action)))
        self.assertIn("scripts/security_audit.py --include-git-history", found)
        self.assertIn("scripts/check.py --kb examples/shop/kb", found)

    def test_each_test_is_in_exactly_one_job(self) -> None:
        names = {"test_a.py": [f"test_a.T.test_{i}" for i in range(7)], "test_b.py": ["test_b.T.test_x"], "test_c.py": ["c", "c"]}
        jobs = verify.plan(names, {"test_a.py": 3 * verify.SPLIT_OVER, "test_b.py": 900.0, "test_c.py": 900.0})
        parts = [tests for _, file, tests in jobs if file == "test_a.py"]
        self.assertEqual(len(parts), 3)
        self.assertEqual(sorted(t for part in parts for t in part), names["test_a.py"])
        self.assertEqual([tests for _, file, tests in jobs if file != "test_a.py"], [[], []])
        for total in range(1, 9):
            dealt = verify.deal(jobs, total)
            self.assertEqual((len(dealt), sorted(job for part in dealt for job in part)), (total, sorted((file, tests) for _, file, tests in jobs)))

    def test_the_parts_are_even_and_no_file_is_out_of_sight(self) -> None:
        folder = ROOT / "tests"
        files = sorted(p.name for p in folder.glob("test_*.py"))
        names = {file: [f"{file}.{n}" for n in range(len(re.findall(r"(?m)^    def test_", (folder / file).read_text(encoding="utf-8"))) or 1)] for file in files}
        jobs = verify.plan(names, verify.weights(folder, files))
        took = {(file, tuple(tests)): seconds for seconds, file, tests in jobs}
        *parts, apart = verify.deal(jobs, 8)
        *loads, on_two_drives = [sum(took[file, tuple(tests)] for file, tests in part) for part in (*parts, apart)]
        self.assertLess(max(loads) / min(loads), 1.2, loads)
        self.assertLess(on_two_drives, min(loads))
        self.assertEqual({file for file, _ in apart}, verify.TWO_DRIVES)  # each of them is there, and no other file
        self.assertFalse(verify.TWO_DRIVES & {file for part in parts for file, _ in part})
        self.assertEqual(len(verify.deal(jobs, 1)[0]), len(jobs))
        self.assertEqual([p for p in folder.glob("*/**/test_*.py") if (p.parent / "__init__.py").exists()], [], "verify.py looks into the top folder only")

    def test_a_part_of_a_pull_request_holds_what_belongs_to_the_change_and_what_reads_everything(self) -> None:
        def since(changed: str) -> list[str]:
            with mock.patch.object(ready_for_pr, "git", return_value=changed), \
                    mock.patch.object(ready_for_pr, "tests_between", return_value=(["test_version"], ["test_trust"])):
                return verify.files_since("HEAD^1")

        every = {path.name for path in (ROOT / "tests").glob("test_*.py")}
        self.assertEqual(set(since("gungye_wiki/domain/tsid.py\n")), {"test_version.py", "test_trust.py", *(f"{name}.py" for name in ready_for_pr.WHOLE_SOURCE)})
        self.assertLessEqual({f"{name}.py" for name in ready_for_pr.WHOLE_SOURCE}, every)
        self.assertEqual(set(since("gungye_wiki/domain/tsid.py\nuv.lock\n")), every)  # another library can change anything
        with mock.patch.object(ready_for_pr, "git", side_effect=ready_for_pr.CannotLook("no such commit")), self.assertRaises(verify.CannotRun):
            verify.files_since("HEAD^1")

    def test_version_only_bump_does_not_force_every_test(self) -> None:
        old_toml = '[project]\nname = "gungye-wiki"\nversion = "0.9.3"\ndependencies = ["peewee>=3"]\n'
        new_toml = old_toml.replace("0.9.3", "0.9.4")
        dep_toml = old_toml.replace("peewee>=3", "peewee>=4")
        old_lock = 'version = 1\n\n[[package]]\nname = "gungye-wiki"\nversion = "0.9.3"\n\n[[package]]\nname = "peewee"\nversion = "3.0.0"\n'
        new_lock = old_lock.replace('name = "gungye-wiki"\nversion = "0.9.3"', 'name = "gungye-wiki"\nversion = "0.9.4"')
        dep_lock = old_lock.replace('name = "peewee"\nversion = "3.0.0"', 'name = "peewee"\nversion = "3.1.0"')

        def fake(mapping: dict[tuple[str, ...], str]):
            def call(*args: str, **_: object) -> str:
                return mapping[args]
            return call

        same_deps: dict[tuple[str, ...], str] = {
            ("show", "BASE:pyproject.toml"): old_toml,
            ("show", "HEAD:pyproject.toml"): new_toml,
            ("show", "BASE:uv.lock"): old_lock,
            ("show", "HEAD:uv.lock"): new_lock,
        }
        with mock.patch.object(ready_for_pr, "git", side_effect=fake(same_deps)):
            self.assertFalse(verify._dependencies_changed(["pyproject.toml", "uv.lock"], "BASE", "HEAD"))
        with mock.patch.object(ready_for_pr, "git", side_effect=fake({**same_deps, ("show", "HEAD:pyproject.toml"): dep_toml})):
            self.assertTrue(verify._dependencies_changed(["pyproject.toml", "uv.lock"], "BASE", "HEAD"))
        with mock.patch.object(ready_for_pr, "git", side_effect=fake({**same_deps, ("show", "HEAD:uv.lock"): dep_lock})):
            self.assertTrue(verify._dependencies_changed(["pyproject.toml", "uv.lock"], "BASE", "HEAD"))

    def test_plan_without_split_keeps_each_file_in_one_job(self) -> None:
        names = {"test_a.py": [f"test_a.T.test_{i}" for i in range(7)]}
        self.assertEqual(len(verify.plan(names, {"test_a.py": 3 * verify.SPLIT_OVER}, split=True)), 3)
        self.assertEqual(verify.plan(names, {"test_a.py": 3 * verify.SPLIT_OVER}, split=False), [(3 * verify.SPLIT_OVER, "test_a.py", [])])

    def test_a_green_part_repeats_what_a_test_wants_seen(self) -> None:
        top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (top / "tests").mkdir()
        (top / "logs").mkdir()
        (top / "tests" / "test_shown.py").write_text(
            "import unittest\n\nclass T(unittest.TestCase):\n    def test_it(self):\n"
            "        print('\\nSHOWN through here\\nand not this', flush=True)\n",
            encoding="utf-8",
        )
        with mock.patch.object(verify, "ROOT", top), mock.patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()) as said:
            os.environ.pop("GITHUB_OUTPUT", None)  # the plan of the run around this one
            self.assertEqual(verify.run_part("1/1", 1, top / "logs"), 0, said.getvalue())
        self.assertIn("\nSHOWN through here\n", said.getvalue())
        self.assertNotIn("and not this", said.getvalue())

    def test_load_runs_start_only_on_windows(self) -> None:
        started: list[dict[str, object]] = []

        def start(*_: object, **kwargs: object) -> int:
            started.append(kwargs)
            return 0

        def run(system: str, *args: str, env: dict[str, str] | None = None) -> tuple[int | str | None, str]:
            said = io.StringIO()
            with mock.patch.dict(os.environ, env or {}), mock.patch("platform.system", return_value=system), \
                    mock.patch.object(verify, "verify", start), mock.patch.object(verify, "run_checkout", start), \
                    mock.patch.object(verify, "clear_left_behind"), mock.patch.object(verify.signal, "signal"), \
                    mock.patch.object(verify.os, "nice", create=True), contextlib.redirect_stderr(said):
                os.environ.pop(verify.RUNS, None)
                if not env:
                    os.environ.pop("GUNGYE_WIKI_LOAD_TESTS", None)
                try:
                    return verify.main(["HEAD", "--record", str(ROOT.parent), *args]), said.getvalue()
                except SystemExit as stop:
                    return stop.code, said.getvalue()

        for system in ("Darwin", "Linux"):
            for args, env in ((["--load"], None), (["--perf", "search"], None), ([], {"GUNGYE_WIKI_LOAD_TESTS": "1"})):
                with self.subTest(system=system, args=args, env=env):
                    code, said = run(system, *args, env=env)
                    self.assertEqual(code, 2, said)
                    self.assertIn("run this on a Windows computer", said)
                    self.assertEqual(started, [])
        for system, args in (("Darwin", ["--all"]), ("Linux", ["--all"]), ("Windows", ["--load"]), ("Windows", ["--perf", "search"])):
            with self.subTest(system=system, args=args):
                code, said = run(system, *args)
                self.assertEqual(code, 0, said)
                self.assertEqual(len(started), 1)
                started.clear()

    def test_the_benchmark_measures_only_on_windows(self) -> None:
        for system, reached in (("Darwin", False), ("Linux", False), ("Windows", True)):
            with self.subTest(system=system), mock.patch("platform.system", return_value=system), \
                    mock.patch.object(bench, "measure", side_effect=bench.CannotMeasure("stand-in")) as measure, \
                    contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(bench.main(["--list"]), 0)  # naming is no measuring
                try:
                    bench.main([])
                except SystemExit as stop:
                    self.assertEqual(stop.code, 2)
                self.assertEqual(measure.called, reached)

    @unittest.skipIf(os.name == "nt", "a whole run on Windows is in the checkout itself")
    def test_base_runs_changed_scope_while_all_runs_every_file_and_load_sets_env(self) -> None:
        repo, _, commit, run = self.small_repository()
        commit("good")
        base_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
        (repo / "tests" / "test_extra.py").write_text(
            "import os, unittest\n\nclass E(unittest.TestCase):\n    def test_load_flag(self):\n"
            "        self.assertEqual(os.environ.get('GUNGYE_WIKI_LOAD_TESTS'), '1')\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "add", "tests/test_extra.py"], cwd=repo, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "add extra"], cwd=repo, check=True)
        with mock.patch.object(ready_for_pr, "ROOT", repo), mock.patch.object(verify, "load_refusal", return_value=""):
            code, said = run("HEAD", "--base", base_sha, "--load")
            self.assertEqual(code, 0, said)
            self.assertIn("files=2 tests=2/2", said)
            code, said = run("HEAD", "--base", base_sha, "--all")
            self.assertEqual(code, 1, said)
            self.assertIn("files=2 tests=2/2", said)
            with mock.patch.object(ready_for_pr, "WHOLE_SOURCE", ()), mock.patch.object(ready_for_pr, "ALWAYS", ()):
                (repo / "tests" / "test_small.py").write_text(
                    "import unittest\n\nclass T(unittest.TestCase):\n    def test_it(self): pass\n",
                    encoding="utf-8",
                )
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qam", "touch small"], cwd=repo, check=True)
                prev_sha = subprocess.run(["git", "rev-parse", "HEAD~1"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
                code, said = run("HEAD", "--base", prev_sha)
                self.assertEqual(code, 0, said)
                self.assertIn("files=1 tests=1/1", said)
        for bad in (["--all", "--files", "test_small"], ["--all", "--no-tests"]):
            with self.subTest(bad=bad), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                verify.main(bad)

    def part(self, bodies: dict[str, str], part: str) -> tuple[int, str, str]:
        """(exit code, what is printed, what the job hands on) of a part in a checkout with these tests."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "tests").mkdir()
            for name, body in bodies.items():
                (root / "tests" / f"test_{name}.py").write_text(f"import unittest\n\nclass T(unittest.TestCase):\n{body}", encoding="utf-8")
            (root / "tests" / verify.SECONDS).write_text(json.dumps({"test_slow": 3 * verify.SPLIT_OVER}), encoding="utf-8")
            with mock.patch.object(verify, "ROOT", root), mock.patch.dict(os.environ, GITHUB_OUTPUT=str(root / "out")), \
                    contextlib.redirect_stdout(io.StringIO()) as said, contextlib.redirect_stderr(said):
                code = verify.main(["--jobs", "2", "--part", part])
            return code, said.getvalue(), (root / "out").read_text(encoding="utf-8") if (root / "out").exists() else ""

    def test_the_parts_run_every_test_once_and_say_so(self) -> None:
        good = {"slow": "".join(f"    def test_{n}(self): pass\n" for n in range(7)), "small": "    def test_it(self): pass\n"}
        told, printed = [], ""
        for n in (1, 2):
            code, said, out = self.part(good, f"{n}/2")
            self.assertEqual(code, 0, said)
            told.append(out.removeprefix("part=").split())
            printed += said
        self.assertEqual([place for place, *_ in told], ["1/2", "2/2"])
        self.assertEqual((sum(int(ran) for _, ran, _, _ in told), {known for *_, known, _ in told}, len({plan for *_, plan in told})), (8, {"8"}, 1))
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            log, table = Path(tmp) / "log", Path(tmp) / "table.json"
            log.write_text(re.sub(r"(?m)^ok ", "tests (windows-latest, 1/2)\tstep\t2026-12-23T04:36:12.39Z ok ", printed) + "9.0s test_half 3/7\n", encoding="utf-8")
            self.assertEqual(verify.read_times([log], table), 0)
            self.assertEqual(sorted(json.loads(table.read_text(encoding="utf-8"))), ["test_slow", "test_small"])

    def test_a_part_that_failed_or_left_a_test_out_is_told_with_its_log(self) -> None:
        for body, why in (("    def test_it(self): self.fail('broken here')\n", "broken here"),
                          ("    def test_it(self): pass\n    @classmethod\n    def setUpClass(cls): raise unittest.SkipTest('left out')\n", "0 of 1 tests ran")):
            with self.subTest(why=why):
                code, said, _ = self.part({"small": body}, "1/1")
                self.assertEqual(code, 1, said)
                self.assertIn(why, said)
        for wrong in ("3/2", "0/2", "two"):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.part({"small": body}, wrong)[0], 2)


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

    def test_a_job_that_runs_long_is_named_and_runs_on(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as out:
            process = [sys.executable, "-c", "import time; time.sleep(1); print('the end')"]
            log = Path(tmp) / "012-test_x.log"
            self.assertEqual(verify.Processes().run(process, Path(tmp), dict(os.environ), log, tell_after=0.2), 0)
            self.assertIn(b"the end", log.read_bytes())
        self.assertRegex(out.getvalue(), r"\Astill running after \d+ s: 012-test_x, process \d+\n")

    def test_a_job_ends_when_all_is_stopped(self) -> None:
        sleep = [sys.executable, "-c", "import time; time.sleep(60)"]
        with tempfile.TemporaryDirectory() as tmp:
            place, log = Path(tmp), Path(tmp) / "log"
            processes = verify.Processes()
            other = subprocess.Popen(sleep)
            try:
                with ThreadPoolExecutor(1) as pool:
                    job = pool.submit(processes.run, sleep, place, dict(os.environ), log)
                    while not processes._running:
                        time.sleep(0.01)
                    processes.stop()
                    self.assertEqual(job.result(10), 1 if os.name == "nt" else -9)
                self.assertEqual(processes.run(sleep, place, dict(os.environ), log), 130)
                self.assertIsNone(other.poll())
            finally:
                other.kill()
                other.wait()

    def test_only_a_folder_that_names_itself_and_a_process_that_is_gone_is_cleared(self) -> None:
        gone = subprocess.Popen([sys.executable, "-c", ""])
        gone.wait()
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp).resolve()

            def folder(name: str, process: object, named: str = "") -> Path:
                made = place / f"gungye-wiki-verify-{name}"
                (made / "tests" / "closed").mkdir(parents=True)
                (made / "tests" / "closed" / "file").write_text("x", encoding="utf-8")
                if process is not None:
                    said = {"folder": str(place / f"gungye-wiki-verify-{named or name}"), "process": process}
                    (made / verify.MARKER).write_text(json.dumps(said), encoding="utf-8")
                return made

            left = folder("left", gone.pid)
            closed = left / "tests" / "closed"
            if os.name == "nt":  # what keeps rmtree from removing it
                (closed / "file").chmod(0)
            else:
                closed.chmod(0)
            stay = [folder("runs", os.getpid()), folder("unmarked", None), folder("copied", gone.pid, "left"), folder("odd", "?")]
            if os.name != "nt":  # there a link needs a right that few users have
                (place / "link").symlink_to(stay[2])
            self.assertEqual(verify.clear_left_behind(place), [left])
            self.assertFalse(left.exists())
            for one in stay:
                self.assertTrue((one / "tests" / "closed" / "file").is_file(), one)

    def small_repository(self):
        """(folder, cache, commit, run) of a repository with one test, whose whole runs take a moment."""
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
            if os.name == "nt":
                venv.create(cwd / ".venv")
                return ""
            (cwd / ".venv" / "bin").mkdir(parents=True)
            (cwd / ".venv" / "bin" / "python").symlink_to(sys.executable)
            return ""

        def run(*args: str) -> tuple[int, str]:
            with contextlib.redirect_stdout(io.StringIO()) as said:
                code = verify.main(["--jobs", "1", *args])
            self.assertEqual(list(place.iterdir()), [])  # clones, environment and the folder that the test left
            return code, said.getvalue()

        for ending in verify.ENDINGS:
            self.addCleanup(signal.signal, ending, signal.getsignal(ending))
        for change in (mock.patch.object(verify, "ROOT", repo), mock.patch.object(verify, "_ask", ask), mock.patch.object(verify.os, "nice", create=True),
                       mock.patch.object(tempfile, "tempdir", str(place)), mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(cache))):
            self.enterContext(change)
        return repo, cache, commit, run

    @unittest.skipIf(os.name == "nt", "a whole run on Windows is in the checkout itself")
    def test_a_record_says_that_the_last_whole_run_of_a_commit_passed(self) -> None:
        repo, cache, commit, run = self.small_repository()
        records = cache.parent / "records"
        commit("good")
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
        code, said = run("HEAD", "--record", str(records))
        self.assertEqual(code, 0, said)
        (file,) = (records / sha).iterdir()
        self.assertIn(file.stem, ("macos", "linux"))
        self.assertIn("tests=1/1", json.loads(file.read_text(encoding="utf-8"))["said"])
        self.assertTrue(said.splitlines()[-1].startswith("ok "), said)
        with mock.patch.object(verify, "ci_checks", return_value=["scripts/none.py"]):
            self.assertEqual(run("HEAD", "--record", str(records))[0], 1)
        self.assertFalse(file.exists())
        for wrong in (["--record", str(records)], ["HEAD", "--no-tests", "--record", str(records)], ["HEAD", "--files", "test_small", "--record", str(records)]):
            with self.subTest(wrong=wrong), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                verify.main(wrong)

    def test_the_run_in_the_checkout_itself_is_for_that_commit_alone_and_records_a_green_one(self) -> None:
        top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        root, records = top / "root", top / "records"
        for name, text in ((".github/actions/verify/action.yml", "      uv run scripts/look.py --all\n"), ("scripts/look.py", "import sys\n\nsys.exit(0)\n")):
            (root / name).parent.mkdir(parents=True)
            (root / name).write_text(text, encoding="utf-8")
        git = ["git", "-C", str(root), "-c", "user.name=n", "-c", "user.email=n@example.com", "-c", "commit.gpgsign=false"]
        for step in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "x")):
            subprocess.run([*git, *step], check=True)
        sha = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        record = records / sha / f"{verify.SYSTEMS[verify.platform.system()]}.json"

        def whole(tests: int = 0) -> int:
            with mock.patch.object(verify, "ROOT", root), mock.patch.object(verify, "run_part", return_value=tests), contextlib.redirect_stdout(io.StringIO()):
                return verify.run_checkout("HEAD", 1, top / "work", records)

        self.assertEqual((whole(), record.exists()), (0, True))
        self.assertEqual((whole(tests=1), record.exists()), (1, False))
        (root / "scripts/look.py").write_text("import sys\n\nsys.exit(3)\n", encoding="utf-8")
        with self.assertRaisesRegex(verify.CannotRun, "without a change"):
            whole()
        subprocess.run([*git, "commit", "-qam", "a check that fails"], check=True)
        self.assertEqual((whole(), list(records.rglob("*.json"))), (1, []))

    @unittest.skipIf(os.name == "nt", "a whole run on Windows is in the checkout itself")
    def test_two_failed_runs_leave_no_more_than_one(self) -> None:
        """Whole runs of a small repository: nothing but the logs of the last failure stays."""
        _, cache, commit, run = self.small_repository()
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

    def test_chosen_files_of_the_work_folder_or_of_a_commit(self) -> None:
        repo, cache, commit, run = self.small_repository()
        test = "import unittest\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        import helper\n"
        (repo / "tests").mkdir(parents=True)
        (repo / "tests" / "test_other.py").write_text(test.replace("import helper", "self.fail('not chosen')"), encoding="utf-8")
        (repo / "tests" / "old.py").write_text("", encoding="utf-8")
        commit("good")
        code, said = run("--files", "test_small")
        self.assertEqual((code, "+0-changed-files" in said, "only-chosen-files=1 tests=1/1" in said, "checks=not-run" in said), (0, True, True, True), said)

        (repo / "tests" / "test_new.py").write_text(test, encoding="utf-8")  # a new file, one that is changed and one that is gone
        (repo / "tests" / "helper.py").write_text("from pathlib import Path\nassert not Path('tests/old.py').exists()\n", encoding="utf-8")
        (repo / "tests" / "old.py").unlink()
        small = repo / "tests" / "test_small.py"
        small.write_text(small.read_text(encoding="utf-8").replace("'good', 'good'", "'edited', 'good'"), encoding="utf-8")
        code, said = run("--files", "test_new.py", "tests/test_new.py")
        self.assertEqual((code, "+4-changed-files" in said, "files=1 tests=1/1" in said), (0, True, True), said)
        code, said = run("--files", "test_new", "test_small")
        self.assertEqual((code, "FAIL test_small.py" in said, "FAIL test_new.py" in said), (1, True, False), said)
        [log] = cache.rglob("*.log")
        self.assertIn("'edited' != 'good'", log.read_text(encoding="utf-8"))
        self.assertEqual(run("HEAD", "--files", "test_small")[0], 0)  # the commit does not hold the edit
        with contextlib.redirect_stderr(io.StringIO()) as told:
            self.assertEqual(run("HEAD", "--files", "test_new")[0], 2)
        self.assertIn("no such test file: test_new.py", told.getvalue())

    @unittest.skipIf(os.name == "nt", "a whole run on Windows is in the checkout itself")
    def test_a_test_that_writes_into_the_users_settings_fails_the_run(self) -> None:
        """Tests once left 542 accepted folders in the list of the person who ran them."""
        _, _, commit, run = self.small_repository()
        for name in ("GUNGYE_WIKI_CONFIG_DIR", "GUNGYE_WIKI_CACHE_DIR"):
            commit("good", f"        import os, pathlib\n        place = pathlib.Path(os.environ[{name!r}])\n"
                           "        place.mkdir()\n        (place / 'list.txt').write_text('a line')\n")
            with self.subTest(name):
                code, said = run()
                self.assertEqual((code, "tests=1/1" in said, "list.txt: b'a line'" in said), (1, True, True), said)

    def test_it_does_not_start_inside_itself(self) -> None:
        """A script of ours once started itself until the computer had 5,000 processes."""
        repo, _, commit, run = self.small_repository()
        commit("good")
        (repo / "tests" / "test_small.py").write_text(
            f"import os, unittest\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertEqual(os.environ[{verify.RUNS!r}], '1')\n",
            encoding="utf-8")
        self.assertEqual(run("--files", "test_small")[0], 0)
        os.environ[verify.RUNS] = "1"
        for more in ((), ("--files", "test_small")):
            with contextlib.redirect_stderr(io.StringIO()) as told:
                self.assertEqual(run(*more), (2, ""))
            self.assertIn("running already", told.getvalue())

    @unittest.skipIf(os.name == "nt", "a whole run on Windows is in the checkout itself")
    def test_an_unknown_commit_ends_with_2(self) -> None:
        done = subprocess.run([sys.executable, str(ROOT / "tests/verify.py"), "no-such-commit"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("could not run", done.stderr)

    def test_git_is_started_without_the_wrapper_of_macos(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            real, work = Path(tmp, "real-git"), Path(tmp, "git-itself")
            real.write_text("")
            env = {"PATH": "/usr/bin:/bin"}

            def asked(answer: str, code: int = 0, system: str = "Darwin", git: str = "/usr/bin/git") -> dict[str, str]:
                done = subprocess.CompletedProcess([], code, answer, "")
                with mock.patch.object(verify.platform, "system", return_value=system), \
                        mock.patch.object(verify.shutil, "which", return_value=git), \
                        mock.patch.object(verify.subprocess, "run", return_value=done):
                    return verify.git_itself(work, env)

            for nothing in (asked(f"{real}\n", system="Linux"), asked(f"{real}\n", git="/opt/homebrew/bin/git"), asked("", 1),
                            asked("git\n"), asked(f"{tmp}/not-there\n")):
                self.assertEqual(nothing, {})
            self.assertFalse(work.exists())
            self.assertEqual(asked(f"{real}\n"), {"PATH": f"{work}{os.pathsep}/usr/bin:/bin"})
            self.assertEqual((work / "git").resolve(), real.resolve())


if __name__ == "__main__":
    unittest.main()

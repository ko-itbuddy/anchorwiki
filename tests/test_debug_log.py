"""The log for finding a fault: off as a rule, one line for each command, and nothing in it that tells what was asked or read."""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters import debug_log
from gungye_wiki.adapters.system import file_lock
from gungye_wiki.adapters.system.file_lock import take_lock, try_lock
from gungye_wiki.adapters.vcs import server_turns
from gungye_wiki.adapters.vcs.git_env import run_git, stream_git
from gungye_wiki.domain import steps
from scripts import add_source, answer, build, doctor, ingest, init, query, show_times
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]
PLANTED = "violet-canary-7731"  # stands in the question, the original and the path


class TestDebugLog(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp = Path(tmp.name).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(cls.tmp / "cache")}))
        cls.kb = cls.tmp / PLANTED / "kb"
        (cls.tmp / PLANTED / "rules").mkdir(parents=True)
        (cls.tmp / PLANTED / "rules" / "beds.md").write_text(f"# Beds\n\nThe greenhouse opens at nine. password = {PLANTED}\n", encoding="utf-8")
        for script, *args in (
            (init, "--pack", "packs/policy-docs", "--name", "try", "--visibility", "private"),
            (add_source, "rules", "../rules", "--kind", "doc"), (ingest,), (build,),
        ):
            code, said = run(script, *args, "--kb", str(cls.kb))
            assert code == 0, said

    def setUp(self) -> None:
        cache = tempfile.TemporaryDirectory(dir=self.tmp)
        self.addCleanup(cache.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": cache.name}))
        os.environ.pop(debug_log.VARIABLE, None)

    def ask(self, *args: str, script=answer) -> tuple[int, str]:
        return run(script, "--kb", str(self.kb), f"when does the greenhouse open {PLANTED}", *args)

    def test_off_nothing_is_written_and_on_the_answer_is_the_same(self) -> None:
        plain = self.ask()
        self.assertFalse(debug_log.folder().exists())
        for script in (answer, query):
            with self.subTest(script=script.__name__):
                self.assertEqual(self.ask("--debug", script=script), self.ask(script=script))
        self.assertEqual(plain[0], 0)
        self.assertEqual([one["command"] for one in debug_log.read_log()], ["answer", "query"])

    def test_the_variable_records_every_command_and_0_is_off(self) -> None:
        with mock.patch.dict(os.environ, {debug_log.VARIABLE: "0"}):
            self.ask()
        self.assertEqual(debug_log.read_log(), [])
        with mock.patch.dict(os.environ, {debug_log.VARIABLE: "1"}):
            self.ask()
            run(build, "--kb", str(self.kb))
        self.assertEqual([one["command"] for one in debug_log.read_log()], ["answer", "build"])

    def test_a_line_tells_the_steps_and_never_what_was_asked_or_read(self) -> None:
        self.ask("--debug")
        self.ask("--debug", "--type", PLANTED)
        good, bad = debug_log.read_log()
        self.assertLessEqual({"load", "check", "read", "search", "print"}, set(good["steps"]))
        self.assertLessEqual(sum(took for took, _ in good["steps"].values()), good["seconds"] + 0.01)
        self.assertEqual((good["exit"], bad["exit"], good["kb"], bad["kb"]), (0, 2, "kb1", "kb1"))
        self.assertEqual(good["counts"]["question"], len(f"when does the greenhouse open {PLANTED}"))
        self.assertGreater(good["counts"]["printed"], 100)
        for path in (f for f in debug_log.folder().rglob("*") if f.is_file()):
            text = path.read_text(encoding="utf-8")
            for secret in (PLANTED, "greenhouse", str(self.tmp), self.tmp.name):
                self.assertNotIn(secret, text, path)

    def test_an_error_is_told_by_its_place_and_not_by_its_words(self) -> None:
        with mock.patch("scripts._wiring.resolve_pack_path", side_effect=ValueError(PLANTED)):
            self.assertEqual(self.ask("--debug")[0], 1)
        broke = debug_log.read_log()[0]["broke"]
        self.assertEqual(broke["kind"], "ValueError")
        self.assertRegex(broke["at"], r"^scripts/_wiring\.py:\d+$")

    def test_waiting_and_working_look_different(self) -> None:
        now = {"wall": 0.0, "cpu": 0.0}

        def passes(wall: float, cpu: float = 0.0) -> None:
            now["wall"] += wall
            now["cpu"] += cpu

        def seen(work) -> dict:
            with debug_log.recording("try") as kept:
                with steps.step("outer"), steps.step("inner"):
                    work()
                kept.code = 0
            return debug_log.read_log()[-1]

        clock = mock.Mock(wraps=time, monotonic=lambda: now["wall"])
        with mock.patch.object(debug_log, "time", clock), mock.patch("os.times", lambda: os.times_result((now["cpu"], 0, 0, 0, 0))):
            waited, worked = seen(lambda: passes(0.3)), seen(lambda: passes(0.3, 0.3))
        self.assertEqual((waited["steps"]["inner"][0], waited["steps"]["outer"][0]), (0.3, 0.0))  # the inner step is not counted twice
        self.assertEqual((waited["cpu"], worked["cpu"]), (0.0, 0.3))

    def test_waiting_for_another_command_is_told_from_git(self) -> None:
        now, real = [0.0], file_lock._lock

        def held(file: Path, work) -> dict:
            """What is measured while somebody else has the lock of `file` for 0.3 seconds of a clock that the test turns."""
            with file.open("a+b") as other:
                self.assertTrue(try_lock(other))

                def passes(seconds: float = 0.3) -> None:
                    now[0] += seconds
                    other.close()

                def lock(handle, shared: bool, wait: bool) -> bool:
                    if wait and not other.closed:
                        passes()
                    return real(handle, shared, wait)

                clock = mock.Mock(wraps=time, monotonic=lambda: now[0], sleep=lambda _: passes())
                with mock.patch.object(debug_log, "time", clock), mock.patch.object(server_turns, "time", clock), \
                        mock.patch.object(file_lock, "_lock", lock), debug_log.recording("try") as kept:
                    work()
                    kept.code = 0
            return debug_log.read_log()[-1]["steps"]

        def lock() -> None:
            with (self.tmp / "a.lock").open("a+b") as mine:
                take_lock(mine)

        def turn() -> None:
            with server_turns._turn(self.tmp / "b.lock", now[0] + 20):
                pass

        for name, waited in (("lock", held(self.tmp / "a.lock", lock)), ("turn", held(self.tmp / "b.lock", turn))):
            self.assertEqual(waited[name][0], 0.3, name)
            self.assertEqual(set(waited), {name})

    def test_git_is_a_step_and_its_words_are_not_kept(self) -> None:
        folder = self.tmp / f"{PLANTED}-repo"
        subprocess.run(["git", "init", "-q", str(folder)], check=True)
        with debug_log.recording("try") as kept:
            run_git(folder, ["rev-parse", PLANTED])
            with stream_git(folder, ["cat-file", "--batch"]) as answer:
                answer.out.read()
            kept.code = 0
        line = debug_log.read_log()[-1]
        self.assertGreaterEqual(line["steps"]["git"][1], 2)
        self.assertNotIn(PLANTED, json.dumps(line))

    def test_two_programs_lose_and_mix_no_line(self) -> None:
        code = "from gungye_wiki.adapters.debug_log import recording\nfor _ in range(2):\n  with recording('try') as kept: kept.code = 0"

        def start(_: int) -> int:
            return subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=False).returncode

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(set(pool.map(start, range(2))), {0})
        lines = debug_log.files()[1].read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(line)["command"] for line in lines], ["try"] * 4)

    def test_an_old_file_goes_when_two_are_full(self) -> None:
        with mock.patch.object(debug_log, "LIMIT", 600):
            for _ in range(12):
                with debug_log.recording("try") as kept:
                    kept.code = 0
        older, now = debug_log.files()
        self.assertLess(older.stat().st_size + now.stat().st_size, 2400)
        self.assertLess(0, len(debug_log.read_log()))
        self.assertLess(len(debug_log.read_log()), 12)

    def test_a_folder_that_takes_no_file_changes_nothing(self) -> None:
        debug_log.folder().parent.mkdir(exist_ok=True)
        debug_log.folder().write_text("in the way", encoding="utf-8")
        self.ask()  # the first answer of all says that it looked at the sources
        self.assertEqual(self.ask("--debug"), self.ask())

    @unittest.skipIf(os.name == "nt", "Windows has no such modes")
    def test_only_this_user_can_read_it(self) -> None:
        self.ask("--debug")
        self.assertEqual(debug_log.folder().stat().st_mode & 0o777, 0o700)
        self.assertEqual({f.stat().st_mode & 0o777 for f in debug_log.folder().iterdir()}, {0o600})

    def test_the_slowest_comes_first(self) -> None:
        for name, seconds in (("quick", 0.0), ("slow", 0.05)):
            with debug_log.recording(name) as kept:
                with steps.step("lock"):
                    time.sleep(seconds)
                kept.code = 0
        with debug_log.files()[1].open("a", encoding="utf-8") as out:
            out.write('damaged\n{"command": "other"}\n')
        code, said = run(show_times)
        self.assertEqual(code, 0)
        self.assertLess(said.index(" slow "), said.index(" quick "))
        self.assertRegex(said, r"slow .*lock \d\.\d")
        self.assertNotIn(" quick ", run(show_times, "--command", "slow")[1])

    def test_nothing_recorded_says_how_to_begin(self) -> None:
        code, said = run(show_times)
        self.assertEqual(code, 0)
        self.assertIn("--debug", said)

    def test_doctor_tells_that_the_log_is_on(self) -> None:
        self.assertEqual(list(doctor._recording()), [])
        with mock.patch.dict(os.environ, {debug_log.VARIABLE: "1"}):
            (found,) = doctor._recording()
        self.assertEqual((found.about, found.state), ("log", "note"))

    def test_a_step_costs_nothing_to_speak_of_when_nobody_listens(self) -> None:
        self.assertIs(steps.step("git"), steps.step("lock"))  # one object that does nothing: nothing is made, no clock is read

    def test_steps_of_several_threads_are_added(self) -> None:
        taken = debug_log.Steps(time.monotonic)
        steps.listen(taken)
        self.addCleanup(steps.listen, None)

        def work() -> None:
            with contextlib.suppress(KeyError), steps.step("git"):
                raise KeyError("x")

        threads = [threading.Thread(target=work) for _ in range(8)]
        for one in threads:
            one.start()
        for one in threads:
            one.join()
        self.assertEqual(taken.times["git"], 8)
        self.assertIsInstance(taken.broke, KeyError)


if __name__ == "__main__":
    unittest.main()

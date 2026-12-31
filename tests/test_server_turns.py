"""All sessions of a computer ask git servers together: few at a time, one answer for those who wait, and a pause when refused."""

from __future__ import annotations

import contextlib
import errno
import http.server
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.system.file_lock import try_lock
from gungye_wiki.adapters.vcs import server_turns
from gungye_wiki.adapters.vcs.git_env import run_git
from tests.test_fresh_read import GitKBCase

ROOT = Path(__file__).resolve().parents[1]
ASK = """
import sys
sys.path.insert(0, sys.argv[1])
from gungye_wiki.adapters.vcs.git_env import run_git
cp = run_git(sys.argv[2], ["ls-remote", "origin", "refs/heads/main"], text=True, encoding="utf-8", errors="replace")
print(cp.returncode, cp.stdout.split("\\t")[0], cp.stderr.strip())
"""


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, folder: Path) -> None:
        self.folder, self.slow, self.refuse, self.headers = folder, 0.0, 0, {}
        self.asked, self.now, self.most, self.lock = 0, 0, 0, threading.Lock()
        self.came = threading.Event()
        super().__init__(("127.0.0.1", 0), _Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()
        self.address = f"http://127.0.0.1:{self.server_port}"


class _Handler(http.server.BaseHTTPRequestHandler):
    """The files of a repository as they lie on the disk: git calls that the dumb protocol."""

    server: _Server

    def do_GET(self) -> None:
        path, server = self.path.partition("?")[0], self.server
        if path.endswith("/info/refs"):
            body = (server.folder / path.lstrip("/")).read_bytes() if not server.refuse else b""
            with server.lock:
                server.asked, server.now = server.asked + 1, server.now + 1
                server.most = max(server.most, server.now)
            server.came.set()
            time.sleep(server.slow)
            with server.lock:
                server.now -= 1
            if server.refuse == 1:  # takes the question and hangs up
                return
            if server.refuse:
                return self.answer(server.refuse, b"")
            return self.answer(200, body)
        file = server.folder / path.lstrip("/")
        self.answer(200, file.read_bytes()) if file.is_file() else self.answer(404, b"")

    def answer(self, code: int, body: bytes) -> None:
        self.send_response(code)
        for key, value in {**self.server.headers, "Content-Length": str(len(body))}.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:
        pass


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def with_login(address: str, name: str, word: str) -> str:
    scheme, _, rest = address.partition("//")
    return f"{scheme}//{name}" + ":" + word + "@" + rest


class ServerTurnsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(self.top / "c"), GUNGYE_WIKI_CACHE_DIR=str(self.top / "k")))
        self.server = _Server(self.top / "served")
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.repo = self.repository("birds")

    def repository(self, name: str) -> Path:
        served, clone = self.top / "served" / name, self.top / f"clone-{name}"
        served.mkdir(parents=True)
        git(served, "init", "-q", "-b", "main")
        git(served, "commit", "-q", "--allow-empty", "-m", "one")
        git(served, "update-server-info")
        clone.mkdir()
        git(clone, "init", "-q", "-b", "main")
        git(clone, "remote", "add", "origin", f"{self.server.address}/{name}/.git")
        return clone

    def push(self) -> str:
        served = self.top / "served" / "birds"
        git(served, "commit", "-q", "--allow-empty", "-m", "two")
        git(served, "update-server-info")
        return git(served, "rev-parse", "HEAD")

    def session(self, repo: Path | None = None, program: Path = ROOT) -> subprocess.Popen[str]:
        child = subprocess.Popen(
            [sys.executable, "-B", "-c", ASK, str(program), str(repo or self.repo)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        return child

    def said(self, child: subprocess.Popen[str]) -> str:
        out, err = child.communicate()
        self.assertNotIn("Traceback", err)
        return out.strip()

    def ask(self) -> subprocess.CompletedProcess[str]:
        return run_git(self.repo, ["ls-remote", "origin", "refs/heads/main"], text=True, encoding="utf-8", errors="replace")

    def paused(self) -> list[dict[str, object]]:
        return [json.loads(f.read_text()) for f in (self.top / "k" / "git-servers").glob("pause-*.json")]

    def test_five_sessions_together_make_at_most_two_requests_and_a_later_one_asks_again(self) -> None:
        self.server.slow = 2
        answers = {self.said(child) for child in [self.session() for _ in range(5)]}
        self.assertEqual(len(answers), 1)
        self.assertTrue(answers.pop().startswith("0 "))
        self.assertIn(self.server.asked, (1, 2))
        before, self.server.slow = self.server.asked, 0
        self.assertEqual(self.ask().returncode, 0)
        self.assertEqual(self.server.asked, before + 1)

    def test_who_asks_after_a_push_sees_it_although_another_session_was_asking(self) -> None:
        self.server.slow = 2
        first = self.session()
        self.assertTrue(self.server.came.wait())
        new = self.push()
        second = self.session()
        self.assertNotIn(new, self.said(first))
        self.assertIn(new, self.said(second))

    def test_two_installations_keep_one_limit(self) -> None:
        other = self.top / "another-installation"
        shutil.copytree(ROOT / "gungye_wiki", other / "gungye_wiki", ignore=shutil.ignore_patterns("__pycache__"))
        repos = [self.repository(f"r{n}") for n in range(6)]
        self.server.slow = 0.7
        with mock.patch.dict(os.environ, {server_turns.LIMIT: "2"}):
            children = [self.session(repo, program) for repo, program in zip(repos, [ROOT, other] * 3, strict=True)]
        self.assertTrue(all(self.said(child).startswith("0 ") for child in children))
        self.assertEqual(self.server.most, 2)

    def test_a_refusal_is_kept_for_the_time_the_server_names(self) -> None:
        self.server.refuse, self.server.headers = 429, {"Retry-After": "3"}
        self.assertIn("429", self.ask().stderr)
        self.server.refuse = 0
        for answer in (self.ask().stderr, self.said(self.session())):
            self.assertRegex(answer, r"127\.0\.0\.1:\d+ answered HTTP 429 and is not asked again before \d{4}-\d\d-\d\d \d\d:\d\d:\d\d")
        self.assertEqual(self.server.asked, 1)
        time.sleep(3.1)
        self.assertEqual(self.ask().returncode, 0)
        self.assertEqual(self.paused(), [])

    def test_a_server_that_hangs_up_is_left_alone_and_one_that_is_not_there_is_not(self) -> None:
        self.server.refuse = 1
        self.ask()
        self.assertEqual([p["why"] for p in self.paused()], ["gave no answer"])
        git(self.repo, "remote", "set-url", "origin", "http://127.0.0.1:9/x")
        self.assertNotEqual(self.ask().returncode, 0)
        self.assertEqual(len(self.paused()), 1)

    def test_how_long_a_server_is_left_alone(self) -> None:
        folder, now = self.top, 1_000_000.0
        with mock.patch.object(server_turns.time, "time", lambda: now):
            waits = []
            for _ in range(7):
                server_turns._leave_alone(folder, "h", "answered HTTP 503", None, 30)
                server_turns._leave_alone(folder, "h", "answered HTTP 503", None, 30)  # was under way with the first
                until = server_turns._read(server_turns._pause_file(folder, "h"))["until"]
                waits.append(until - now)
                now = until + 1
            self.assertEqual(waits, [30, 60, 120, 240, 480, 600, 600])
            server_turns._answered(folder, "h")
            server_turns._leave_alone(folder, "h", "answered HTTP 429", None, 600)
            self.assertEqual(server_turns._read(server_turns._pause_file(folder, "h"))["until"] - now, 600)
            self.assertEqual(server_turns._seconds("999999"), 86_400)
            self.assertEqual(server_turns._seconds("Mon, 12 Jan 1970 13:47:40 GMT"), max(0, 1_000_060 - now))
            self.assertIsNone(server_turns._seconds("soon"))

    def test_a_killed_session_holds_nothing(self) -> None:
        self.server.slow = 20
        child = self.session()
        self.assertTrue(self.server.came.wait())
        child.send_signal(getattr(signal, "SIGKILL", signal.SIGTERM))
        child.wait()
        self.server.slow = 0
        with mock.patch.object(server_turns, "time", mock.Mock(wraps=time)) as clock:
            self.assertEqual(self.ask().returncode, 0)
        clock.sleep.assert_not_called()  # nothing to wait for

    def test_a_login_in_an_address_is_neither_shown_nor_kept_also_when_git_fails(self) -> None:
        address = with_login(self.server.address, "heron-user", "heron-word") + "/birds/.git"
        git(self.repo, "remote", "set-url", "origin", address)
        shown = io.StringIO()
        with contextlib.redirect_stderr(shown), contextlib.redirect_stdout(shown):
            for remote in ("origin", address):
                for refuse in (0, 401, 404, 1, 503, 429, 429):
                    shutil.rmtree(self.top / "k", ignore_errors=refuse == 0)
                    self.server.refuse = refuse
                    answer = run_git(self.repo, ["ls-remote", remote, "refs/heads/main"], text=True, encoding="utf-8", errors="replace")
                    self.assertEqual(answer.returncode == 0, refuse == 0, refuse)
                    print(answer.stdout, answer.stderr)
                    self.assert_no_login(shown.getvalue())
                shutil.rmtree(self.top / "k")
                self.server.refuse, self.server.slow = 0, 5
                with self.assertRaises(subprocess.TimeoutExpired) as late:
                    run_git(self.repo, ["ls-remote", remote, "refs/heads/main"], text=True, encoding="utf-8", errors="replace", timeout=1)
                self.assertEqual([p["why"] for p in self.paused()], ["gave no answer"])
                print(late.exception, late.exception.stderr, late.exception.stdout)
                self.server.slow = 0
        self.assertIn("first contact", shown.getvalue())
        self.assert_no_login(shown.getvalue())

    def assert_no_login(self, shown: str) -> None:
        kept = b"".join(f.read_bytes() for name in ("k", "c") for f in (self.top / name).rglob("*") if f.is_file())
        for word in ("heron-user", "heron-word", "Send header"):
            self.assertNotIn(word, shown)
            self.assertNotIn(word.encode(), kept)

    def test_a_wait_has_an_end(self) -> None:
        folder = server_turns._folder()
        with (folder / "place-1.lock").open("a+b") as held, mock.patch.dict(os.environ, {server_turns.LIMIT: "1"}):
            self.assertTrue(try_lock(held))
            with mock.patch.object(server_turns, "WAIT", 0.3):
                self.assertRegex(self.ask().stderr, "was not asked: .* Try again")
        self.assertEqual(self.server.asked, 0)

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0, "the folder cannot be closed here")
    def test_without_a_cache_folder_it_asks_alone(self) -> None:
        (self.top / "k").mkdir()
        (self.top / "k").chmod(0o500)
        self.addCleanup((self.top / "k").chmod, 0o700)
        self.assertEqual(self.ask().returncode, 0)

    def answered_once(self) -> str:
        self.server.asked, shown = 0, io.StringIO()
        with contextlib.redirect_stderr(shown), mock.patch.object(server_turns, "_said", set()), \
                mock.patch.object(server_turns, "time", mock.Mock(wraps=time)) as clock:
            answer = self.ask()
        clock.sleep.assert_not_called()
        self.assertEqual((answer.returncode, self.server.asked), (0, 1), answer.stderr)
        self.assertIn("refs/heads/main", answer.stdout)
        return shown.getvalue()

    def test_a_disk_without_locks_or_room_does_not_stop_a_question(self) -> None:
        with mock.patch.object(server_turns, "try_lock", side_effect=OSError(errno.ENOLCK, "No locks available")):
            self.assertIn("NOTE the cache folder cannot be used (No locks available)", self.answered_once())
        write = server_turns._write
        for full in ("began", "ended"):
            def fails(file: Path, what: dict[str, object], full: str = full) -> None:
                if full in what:
                    raise OSError(errno.ENOSPC, "No space left on device")
                write(file, what)

            with self.subTest(full), mock.patch.object(server_turns, "_write", fails):
                self.assertIn("(No space left on device)", self.answered_once())

    def test_only_a_lock_of_somebody_else_counts_as_taken(self) -> None:
        with (self.top / "x").open("a+b") as one, (self.top / "x").open("a+b") as two:
            self.assertTrue(try_lock(one))
            self.assertFalse(try_lock(two))
        if os.name != "nt":
            with (self.top / "x").open("a+b") as one, mock.patch("fcntl.flock", side_effect=OSError(errno.ENOLCK, "No locks available")):
                self.assertRaises(OSError, try_lock, one)

    def test_which_addresses_name_a_server(self) -> None:
        for address, server in (
            (with_login("https://Git.example.com:8443/a/b", "u", "p"), "git.example.com:8443"), ("git@git.example.com:a/b.git", "git.example.com"),
            ("ssh://git@git.example.com/a", "git.example.com"), ("/srv/a", ""), ("../a", ""), ("file:///srv/a", ""), ("C:\\a", ""),
        ):
            self.assertEqual(server_turns.server_of(address), server, address)


class QuestionDuringAPauseTest(GitKBCase):
    own_process = True  # commands wait for each other

    def test_a_question_ends_with_4_and_names_the_server_and_the_time(self) -> None:
        self.register()
        with mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(self.tmp / "cache")):
            server = _Server(Path(self.enterContext(tempfile.TemporaryDirectory())))
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            server.refuse = 429
            git(self.user, "remote", "set-url", "origin", with_login(server.address, "heron-user", "heron-word") + "/x")
            for expected in ("429", "is not asked again before"):
                done = self.cli("query", "anything")
                self.assertEqual(done.returncode, 4, done.stderr)
                self.assertIn(expected, done.stderr)
                for word in ("Traceback", "heron-user", "heron-word"):
                    self.assertNotIn(word, done.stdout + done.stderr)
            self.assertEqual(server.asked, 1)


if __name__ == "__main__":
    unittest.main()

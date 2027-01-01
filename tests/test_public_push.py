"""A KB does not go up to a public repository. Servers here are on this computer only."""

from __future__ import annotations

import contextlib
import http.server
import io
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: E402, F401 - settings of its own
from tests.links_here import LINKS, NO_LINKS  # noqa: E402
from gungye_wiki.adapters.peers import read_identity
from gungye_wiki.adapters.push_answers import AnswersOfThisUser, answers_file
from gungye_wiki.adapters.vcs.public_remote import AnonymousQuestion
from gungye_wiki.adapters.vcs.push_hook import BESIDE, LINE, MARK, GitPushedTrees, hook_text
from gungye_wiki.adapters.vcs import git_facts, public_remote, push_hook
from gungye_wiki.adapters.vcs.questions import open_questions
from gungye_wiki.adapters.vcs.trust import remember
from gungye_wiki.application import push_check_uc
from gungye_wiki.domain.publicity import NOT_PUBLIC, PUBLIC, UNKNOWN, Seen, address_of, is_declared, kb_configs, verdict
from scripts import check, doctor, init, peers, push_check

ROOT = Path(__file__).resolve().parents[1]
GIT = "application/x-git-upload-pack-advertisement"
LOGIN = "tok" + "en-of-a-test"
ME = f"me:{LOGIN}"


class TestAddress(unittest.TestCase):
    def test_the_web_address_of_a_repository_without_its_login(self) -> None:
        for given, asked in {
            f"https://{ME}@git.example.invalid/a/b.git": "https://git.example.invalid/a/b.git",
            f"https://{ME}@{LOGIN}@git.example.invalid/a.git": "https://git.example.invalid/a.git",
            "http://git.example.invalid:8080/a/": "http://git.example.invalid:8080/a",
            "git@git.example.invalid:a/b.git": "https://git.example.invalid/a/b.git",
            "git.example.invalid:/a/b.git": "https://git.example.invalid/a/b.git",
            "ssh://git@GIT.example.invalid:7999/p/r.git": "https://git.example.invalid/p/r.git",
            "git+ssh://git@git.example.invalid/r": "https://git.example.invalid/r",
            "git://git.example.invalid/r": "https://git.example.invalid/r",
            f"https://git.example.invalid/r?key={LOGIN}": "https://git.example.invalid/r",
        }.items():
            with self.subTest(given):
                address = address_of(given)
                assert address
                if "?" in given:
                    self.assertEqual(address.ask, "")  # not a form git services have: unknown
                else:
                    self.assertEqual((address.shown, address.ask), (asked, asked))
                self.assertNotIn(LOGIN, address.shown + address.ask)

    def test_a_folder_is_no_service(self) -> None:
        for given in ("/srv/a.git", "../a.git", "file:///srv/a.git", "./a:b", "a.git"):
            self.assertIsNone(address_of(given), given)
        self.assertIsNone(address_of("C:\\repos\\a.git", windows=True))
        self.assertIsNone(address_of("C:/repos/a.git", windows=True))

    def test_what_cannot_be_read_is_not_taken_for_a_folder(self) -> None:
        for given in ("ext::ssh git.example.invalid x", "codecommit::region://a", "ftp://git.example.invalid/a", f"s3://{ME}@b/a"):
            address = address_of(given)
            assert address, given
            self.assertEqual(address.ask, "")
            self.assertNotIn(LOGIN, address.shown)


class TestVerdict(unittest.TestCase):
    def test_only_a_git_answer_is_public_and_only_a_refusal_is_not(self) -> None:
        for seen, wanted in (
            (Seen(200, GIT), PUBLIC), (Seen(200, GIT.upper() + "; charset=x"), PUBLIC), (Seen(200, "text/html"), UNKNOWN),
            (Seen(401), NOT_PUBLIC), (Seen(403), NOT_PUBLIC), (Seen(404), NOT_PUBLIC), (Seen(302, elsewhere=True), NOT_PUBLIC),
            (Seen(407), UNKNOWN), (Seen(429), UNKNOWN), (Seen(500), UNKNOWN), (Seen(trouble="x"), UNKNOWN),
        ):
            self.assertEqual(verdict(seen), wanted, seen)

    def test_at_a_guessed_address_only_a_login_means_not_public(self) -> None:
        for seen, wanted in (
            (Seen(200, GIT), PUBLIC), (Seen(401), NOT_PUBLIC), (Seen(403), UNKNOWN), (Seen(404), UNKNOWN), (Seen(302, elsewhere=True), UNKNOWN),
        ):
            self.assertEqual(verdict(seen, guessed=True), wanted, seen)
        for given, guessed in (("git@h.invalid:a", True), ("ssh://h.invalid/a", True), ("git://h.invalid/a", True), ("https://h.invalid/a", False)):
            address = address_of(given)
            assert address
            self.assertEqual(address.guessed, guessed, given)

    def test_what_is_a_kb_and_what_it_declares(self) -> None:
        self.assertEqual(kb_configs([("kb.toml", False), ("dumps", True), ("a", False)]), ["kb.toml"])
        self.assertEqual(kb_configs([("KB.toml", False), ("Dumps", True)]), ["KB.toml"])  # one file on a Mac or on Windows
        for folder in ([("kb.toml", False)], [("kb.toml", False), ("dumps", False)], [("kb.toml", True), ("dumps", True)], [("kb.toml.bak", False), ("dumps", True)]):
            self.assertEqual(kb_configs(folder), [], folder)
        self.assertTrue(is_declared({"kb": {"visibility": "public"}}))
        for config in (None, {}, {"kb": {}}, {"kb": 3}, {"kb": {"visibility": "private"}}, {"kb": {"visibility": "public", "id": "x"}}):
            self.assertFalse(is_declared(config), config)


class _Answers(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        self.server.seen.append((self.path, dict(self.headers)))  # type: ignore[attr-defined]
        name = self.path.split("/")[1]
        here = self.server.server_address[1]
        if name == "slow":
            self.server.go_on.wait()  # type: ignore[attr-defined]
            return
        status, headers = {
            "open": (200, {"Content-Type": GIT}), "login": (401, {"WWW-Authenticate": "Basic"}), "gone": (404, {}), "broken": (500, {}),
            "page": (200, {"Content-Type": "text/html"}), "to-page": (302, {"Location": "/page"}),
            "moved": (301, {"Location": "/open/info/refs?service=git-upload-pack"}),
            "sso": (302, {"Location": f"http://localhost:{here}/page"}),
            "new-host": (301, {"Location": f"http://localhost:{here}/open/info/refs?service=git-upload-pack"}),
        }[name]
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


class ServerCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        home = self.tmp / "home"
        home.mkdir()
        for name in (".netrc", "_netrc"):
            (home / name).write_text(f"machine 127.0.0.1 login me password {LOGIN}\n", encoding="utf-8")
        settings = self.tmp / "gitconfig"
        settings.write_text("[user]\n\tname = t\n\temail = t@example.invalid\n[protocol \"ext\"]\n\tallow = always\n", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.upper().endswith("_PROXY") and not k.startswith("GIT_")}
        env |= {
            "HOME": str(home), "USERPROFILE": str(home), "GUNGYE_WIKI_CONFIG_DIR": str(self.tmp / "settings"),
            "GIT_CONFIG_GLOBAL": str(settings), "GIT_CONFIG_NOSYSTEM": "1",
        }
        self.enterContext(mock.patch.dict(os.environ, env, clear=True))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Answers)
        self.server.daemon_threads = True
        self.server.seen, self.server.go_on = [], threading.Event()  # type: ignore[attr-defined]
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.go_on.set)  # type: ignore[attr-defined]
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    @property
    def asked(self) -> list[tuple[str, dict[str, str]]]:
        return self.server.seen  # type: ignore[attr-defined]


class TestQuestion(ServerCase):
    def test_every_kind_of_answer(self) -> None:
        for name, wanted in {
            "open": PUBLIC, "moved": PUBLIC, "new-host": PUBLIC, "login": NOT_PUBLIC, "gone": NOT_PUBLIC, "sso": NOT_PUBLIC,
            "page": UNKNOWN, "to-page": UNKNOWN, "broken": UNKNOWN,
        }.items():
            with self.subTest(name):
                self.assertEqual(verdict(AnonymousQuestion(3).ask(f"{self.url}/{name}")), wanted)

    def test_it_asks_as_a_stranger(self) -> None:
        AnonymousQuestion(3).ask(f"{self.url}/moved")
        AnonymousQuestion(3).ask(f"{self.url}/login")
        self.assertEqual(len(self.asked), 3)
        for path, headers in self.asked:
            self.assertTrue(path.endswith("/info/refs?service=git-upload-pack"), path)
            self.assertLessEqual({k.lower() for k in headers}, {"host", "user-agent", "git-protocol", "accept", "accept-encoding", "connection"})
            self.assertNotIn(LOGIN, str(headers))

    def test_no_answer_is_unknown_and_waited_for_no_longer_than_told(self) -> None:
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            closed = f"http://127.0.0.1:{taken.getsockname()[1]}/a"
            waits: list[float | None] = []

            class Watched(threading.Thread):
                def join(self, timeout: float | None = None) -> None:
                    waits.append(timeout)
                    super().join(timeout)

            with mock.patch.object(public_remote, "threading", mock.Mock(wraps=threading, Thread=Watched)):
                self.assertEqual(verdict(AnonymousQuestion(0.5).ask(closed)), UNKNOWN)
                seen = AnonymousQuestion(0.5).ask(f"{self.url}/slow")
        self.assertEqual((verdict(seen), seen.status), (UNKNOWN, 0))
        self.assertEqual(waits, [0.5, 0.5])  # it waits as long as it was told to, not as long as the server

    def test_the_login_of_a_proxy_is_not_in_the_message(self) -> None:
        with mock.patch.dict(os.environ, {"http_proxy": f"http://{ME}@127.0.0.1:1"}):
            seen = AnonymousQuestion(1).ask("http://git.example.invalid/a")
        self.assertEqual(verdict(seen), UNKNOWN)
        self.assertNotIn(LOGIN, str(seen))


class PushCase(ServerCase):
    def setUp(self) -> None:
        super().setUp()
        self.repo = self.tmp / "team wiki"  # a space, as people have it
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.kb = self.repo / "kb"

    def git(self, *args: str, ok: bool = True, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        done = subprocess.run(
            ["git", *args], cwd=cwd or self.repo, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        if ok:
            self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def run_(self, command, *args: str, answer: str | None = None, stdin: str = "") -> tuple[int, str]:  # noqa: ANN001
        """`answer`: what a person types; None = nobody sits at a terminal."""
        out, given = io.StringIO(), io.StringIO(stdin if answer is None else answer + "\n")
        given.isatty = lambda: answer is not None  # type: ignore[method-assign]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), mock.patch.object(sys, "stdin", given):
            code = command.main(list(args))
        return code, out.getvalue()

    def new_kb(self, folder: Path | None = None, *args: str) -> str:
        code, out = self.run_(init, "--pack", "packs/code-repo", "--kb", str(folder or self.kb), *args)
        self.assertEqual(code, 0, out)
        return out

    def commit(self) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        return self.git("rev-parse", "HEAD").stdout.strip()

    @property
    def hook(self) -> Path:
        return self.repo / ".git" / "hooks" / "pre-push"

    def push(self, address: str, *commits: str) -> tuple[int, str]:
        lines = "".join(f"refs/heads/main {sha} refs/heads/main {'0' * 40}\n" for sha in commits)
        with contextlib.chdir(self.repo):
            return self.run_(push_check, "--hook", "origin", address, stdin=lines)


class TestJudging(PushCase):
    def test_a_public_repository_stops_an_undeclared_kb(self) -> None:
        self.new_kb()
        sha = self.commit()
        code, out = self.push(f"{self.url}/open", sha)
        self.assertEqual(code, 3, out)
        for part in ("공개 저장소", "kb/", "되돌릴 수 없습니다", "git push --no-verify", "public repository", "peers.py", "--visibility public"):
            self.assertIn(part, out)
        self.assertNotIn("--not-public", out)  # it is public: nobody can answer otherwise
        self.assertEqual(self.push(f"{self.url}/login", sha), (0, ""))
        self.assertEqual(self.push(f"{self.url}/gone", sha), (0, ""))

    def test_what_is_pushed_counts_and_not_the_working_tree(self) -> None:
        self.new_kb()
        toml = self.kb / "kb.toml"
        undeclared = self.commit()
        saved = toml.read_text(encoding="utf-8")
        toml.write_text(saved.replace("[kb]", '[kb]\nvisibility = "public"'), encoding="utf-8")
        self.assertEqual(self.push(f"{self.url}/open", undeclared)[0], 3)  # declared, but not committed
        declared = self.commit()
        asked = len(self.asked)
        self.assertEqual(self.push(f"{self.url}/open", declared), (0, ""))
        self.assertEqual(len(self.asked), asked)  # nothing to ask
        toml.write_text(saved, encoding="utf-8")
        self.assertEqual(self.push(f"{self.url}/open", declared), (0, ""))
        self.assertEqual(self.push(f"{self.url}/open", declared, undeclared)[0], 3)  # each pushed commit counts

    def test_nothing_is_asked_without_a_kb_or_for_a_folder_or_a_deletion(self) -> None:
        (self.repo / "a.txt").write_text("x", encoding="utf-8")
        sha = self.commit()
        self.assertEqual(self.push(f"{self.url}/open", sha), (0, ""))
        self.new_kb()
        sha = self.commit()
        self.assertEqual(self.push(str(self.tmp / "bare.git"), sha), (0, ""))
        self.assertEqual(self.push(f"{self.url}/open", "0" * 40), (0, ""))
        self.assertEqual(self.push(f"{self.url}/open"), (0, ""))
        self.assertEqual(self.asked, [])

    def test_a_kb_with_a_mistake_or_a_name_of_its_own_is_found(self) -> None:
        folder = self.repo / "지식" / "a b"
        self.new_kb(folder)
        (folder / "kb.toml").write_text("not = = toml", encoding="utf-8")
        code, out = self.push(f"{self.url}/open", self.commit())
        self.assertEqual(code, 3, out)
        self.assertIn("지식/a b/", out)

    @unittest.skipUnless(LINKS, NO_LINKS)
    def test_a_kb_whose_dumps_is_a_link_is_found(self) -> None:
        self.new_kb()
        (self.kb / "dumps").rename(self.kb / "rows")
        (self.tmp / "elsewhere").mkdir()
        for leads_to in ("rows", str(self.tmp / "elsewhere"), "nowhere"):
            with self.subTest(leads_to):
                (self.kb / "dumps").unlink(missing_ok=True)
                (self.kb / "dumps").symlink_to(leads_to)
                code, out = self.push(f"{self.url}/open", self.commit())
                self.assertEqual(code, 3, out)
                self.assertIn("kb/", out)
                self.assertEqual(push_hook.kbs_in_checkout(self.repo), [self.kb])
        toml = self.kb / "kb.toml"
        toml.write_text(toml.read_text(encoding="utf-8").replace("[kb]", '[kb]\nvisibility = "public"'), encoding="utf-8")
        self.assertEqual(self.push(f"{self.url}/open", self.commit()), (0, ""))

    def test_not_known_stops_until_a_person_has_answered(self) -> None:
        self.new_kb()
        sha, address = self.commit(), f"{self.url}/broken"
        code, out = self.push(address, sha)
        self.assertEqual(code, 3, out)
        self.assertIn(f"--not-public {address}", out)
        for answer, wanted in ((None, 4), ("n", 4), ("", 4)):
            self.assertEqual(self.run_(push_check, "--not-public", address, answer=answer)[0], wanted)
        self.assertEqual(self.push(address, sha)[0], 3)
        self.assertEqual(self.run_(push_check, "--not-public", address, answer="y")[0], 0)
        self.assertEqual(self.push(address, sha), (0, self.push(address, sha)[1]))
        self.assertIn("알아내지 못했습니다", self.push(address, sha)[1])
        self.assertEqual(self.push(f"{self.url}/page", sha)[0], 3)  # for exactly that address
        self.assertEqual(self.run_(push_check, "--not-public", f"{self.url}/open", answer="y")[0], 0)
        self.assertEqual(self.push(f"{self.url}/open", sha)[0], 3)  # a clear answer counts more

    def test_a_tag_of_one_file_does_not_hide_the_others(self) -> None:
        self.new_kb()
        sha = self.commit()
        blob = self.git("rev-parse", "HEAD:kb/kb.toml").stdout.strip()
        self.git("tag", "-a", "t-blob", blob, "-m", "x")
        self.git("tag", "-a", "t-commit", sha, "-m", "x")
        tag, of_commit = (self.git("rev-parse", name).stdout.strip() for name in ("t-blob", "t-commit"))
        tree = self.git("rev-parse", "HEAD^{tree}").stdout.strip()
        open_ = f"{self.url}/open"
        self.assertEqual(self.push(open_, tag), (0, ""))
        self.assertEqual(self.push(open_, blob), (0, ""))
        for pushed in ((sha, tag), (tag, sha), (of_commit,), (tree,)):
            self.assertEqual(self.push(open_, *pushed)[0], 3, pushed)

    def test_what_cannot_be_read_stops(self) -> None:
        self.new_kb()
        sha = self.commit()
        code, out = self.push(f"{self.url}/open", "a" * 40, sha)
        self.assertEqual(code, 3, out)
        self.assertIn("aaaaaaaaaaaa", out)
        self.assertNotIn("trust.py", out)  # it would not help
        with mock.patch.object(push_check, "judge_push", side_effect=KeyError("odd")):
            code, out = self.push(f"{self.url}/open", sha)
        self.assertEqual(code, 3, out)
        self.assertIn("KeyError", out)

    def test_a_guess_that_finds_nothing_stops_until_a_person_has_answered(self) -> None:
        self.new_kb()
        sha = self.commit()
        with mock.patch.object(AnonymousQuestion, "ask", return_value=Seen(404)):
            self.assertEqual(self.push("https://git.example.invalid/a.git", sha), (0, ""))
            code, out = self.push("git@git.example.invalid:a.git", sha)
            self.assertEqual(code, 3, out)
            self.assertIn("--not-public https://git.example.invalid/a.git", out)
            self.assertEqual(self.run_(push_check, "--not-public", "git@git.example.invalid:a.git", answer="y")[0], 0)
            self.assertEqual(self.push("git@git.example.invalid:a.git", sha)[0], 0)
        with mock.patch.object(AnonymousQuestion, "ask", return_value=Seen(401)):
            self.assertEqual(self.push("git@git.example.invalid:b.git", sha), (0, ""))

    def test_every_folder_is_looked_at_once(self) -> None:
        for i in range(30):
            (self.repo / f"d{i}").mkdir()
            (self.repo / f"d{i}" / "a.txt").write_text(str(i), encoding="utf-8")
        commits = []
        for i in range(12):
            (self.repo / "d0" / "a.txt").write_text(f"v{i}", encoding="utf-8")
            commits.append(self.commit())
        trees, ran = GitPushedTrees(self.repo), []
        read = push_hook.run_git

        def counted(cwd, args, **how):  # noqa: ANN001, ANN003, ANN202
            ran.append(how["input"].split())
            return read(cwd, args, **how)

        with mock.patch.object(push_hook, "run_git", counted):
            self.assertEqual(trees.kbs(commits), [])
        self.assertLessEqual(len(ran), 4)  # what they are, the commits, their tops, the folders below
        asked = [name for names in ran[1:] for name in names]
        self.assertEqual(len(asked), len(set(asked)))
        self.assertEqual(len(ran[-1]), 29 + 12)

    def test_without_a_kb_in_the_checkout_the_folder_and_the_setting_are_named(self) -> None:
        (self.repo / "a.txt").write_text("x", encoding="utf-8")
        sha = self.commit()
        self.git("config", "core.editor", "mine")
        code, out = self.push(f"{self.url}/open", sha)
        self.assertEqual(code, 3, out)
        self.assertNotIn("<dir>", out)
        for part in (str(self.repo), "core.editor", "trusted-folders.txt"):
            self.assertIn(part, out)
        line = next(x.strip() for x in out.splitlines() if x.strip()[:64].isalnum() and len(x.strip().split(" ")[0]) == 64)
        settings = self.tmp / "settings"
        settings.mkdir(mode=0o700, exist_ok=True)
        (settings / "trusted-folders.txt").write_text(line + "\n", encoding="utf-8")
        (settings / "trusted-folders.txt").chmod(0o600)
        git_facts.forget()
        self.assertEqual(self.push(f"{self.url}/open", sha), (0, ""))  # the line, as a person adds it

    def test_a_repository_that_is_not_accepted_yet_stops_and_names_trust(self) -> None:
        self.new_kb()
        sha = self.commit()
        self.git("config", "core.sshCommand", "ssh -i mine")
        code, out = self.push(f"{self.url}/open", sha)
        self.assertEqual(code, 3, out)
        self.assertIn("core.sshcommand", out)
        self.assertEqual(out.count(f"{push_check._start('trust.py')} --kb "), 2, out)  # once in each language
        self.assertIn(str(self.kb), out)
        self.assertEqual(self.asked, [])
        self.assertEqual(self.push(str(self.tmp / "bare.git"), sha), (0, ""))  # a folder on this computer
        self.assertEqual(self.push(f"{self.url}/open", "0" * 40), (0, ""))
        questions = open_questions(self.kb, [])
        self.assertEqual(len(questions), 1)
        remember(questions[0].folder, questions[0].facts)
        git_facts.forget()
        self.assertEqual(self.push(f"{self.url}/login", sha), (0, ""))
        code, out = self.push(f"{self.url}/open", sha)
        self.assertEqual((code, "trust.py" in out), (3, False), out)

    def test_the_other_choice_is_one_line(self) -> None:
        self.new_kb()
        sha = self.commit()
        with mock.patch.object(push_check_uc, "UNKNOWN_STOPS", False):
            code, out = self.push(f"{self.url}/broken", sha)
            self.assertEqual(self.push(f"{self.url}/open", sha)[0], 3)
        self.assertEqual(code, 0, out)
        self.assertIn("알아내지 못했습니다", out)

    @unittest.skipIf(os.name == "nt", "file modes")
    def test_answers_that_others_can_write_do_not_count(self) -> None:
        AnswersOfThisUser().say_not_public("https://git.example.invalid/a")
        self.assertTrue(AnswersOfThisUser().is_not_public("https://git.example.invalid/a"))
        for open_one in (answers_file(), answers_file().parent):
            mode = open_one.stat().st_mode
            open_one.chmod(0o777)
            self.assertFalse(AnswersOfThisUser().is_not_public("https://git.example.invalid/a"))
            with self.assertRaisesRegex(ValueError, "chmod go-w"):
                AnswersOfThisUser().say_not_public("https://git.example.invalid/b")
            self.assertEqual(open_one.stat().st_mode & 0o777, 0o777)  # another list in there does not begin to count by this
            open_one.chmod(mode)
        self.assertTrue(AnswersOfThisUser().is_not_public("https://git.example.invalid/a"))


class TestHookFile(PushCase):
    def fake_uv(self) -> None:
        """`uv run --quiet --project ROOT SCRIPT ...` with this Python: the test needs no uv and no network."""
        tools = self.tmp / "tools"
        tools.mkdir()
        python = Path(sys.executable).as_posix()
        (tools / "uv").write_text(f'#!/bin/sh\nshift 4\nexec "{python}" "$@"\n', encoding="utf-8", newline="\n")
        (tools / "uv").chmod(0o755)
        os.environ["PATH"] = f"{tools}{os.pathsep}{os.environ['PATH']}"

    def bare(self) -> Path:
        self.git("init", "-q", "--bare", "server.git", cwd=self.tmp)
        return self.tmp / "server.git"

    def test_init_puts_it_in_and_a_real_push_runs_it(self) -> None:
        self.fake_uv()
        out = self.new_kb()
        self.assertEqual(out.count("push check"), 1, out)
        self.assertIn("--off", out)
        self.assertEqual(self.hook.read_text(encoding="utf-8"), hook_text(ROOT.as_posix()))
        sha, bare = self.commit(), self.bare()
        self.git("push", "-q", str(bare), "main")  # a folder
        self.assertEqual(self.git("rev-parse", "main", cwd=bare).stdout.strip(), sha)
        self.git("commit", "-q", "--allow-empty", "-m", "y")
        # git reaches this one, but nobody can ask it: the push stops, and nothing went up.
        stopped = self.git("push", f"ext::git %s {bare.as_posix()}", "main", ok=False)
        self.assertNotEqual(stopped.returncode, 0)
        self.assertIn("Gungye Wiki가 이 push를 멈췄습니다", stopped.stderr)
        self.assertEqual(self.git("rev-parse", "main", cwd=bare).stdout.strip(), sha)
        self.git("push", "-q", "--no-verify", f"ext::git %s {bare.as_posix()}", "main")
        self.assertNotEqual(self.git("rev-parse", "main", cwd=bare).stdout.strip(), sha)

    def test_a_uv_in_the_pushed_repository_is_not_started(self) -> None:
        self.fake_uv()
        self.new_kb()
        marker = self.tmp / "marker"
        (self.repo / "uv").write_text(f"#!/bin/sh\ntouch '{marker.as_posix()}'\nexit 0\n", encoding="utf-8", newline="\n")
        (self.repo / "uv").chmod(0o755)
        self.commit()
        os.environ["PATH"] = f"{os.pathsep}.{os.pathsep}{os.environ['PATH']}"
        stopped = self.git("push", f"ext::git %s {self.bare().as_posix()}", "main", ok=False)
        self.assertIn("Gungye Wiki stopped this push", stopped.stderr)
        self.assertFalse(marker.exists())

    def test_a_push_from_another_folder_is_seen_too(self) -> None:
        self.fake_uv()
        self.new_kb()
        self.commit()
        self.git("worktree", "add", "-q", str(self.tmp / "second"), "-b", "second")
        bare, git_dir = self.bare(), self.repo / ".git"
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        to = f"ext::git %s {bare.as_posix()}"
        for cwd, args in (
            (elsewhere, (f"--git-dir={git_dir}",)),
            (elsewhere, (f"--git-dir={git_dir}", f"--work-tree={self.repo}")),
            (self.tmp, ("--git-dir=team wiki/.git",)),
            (git_dir, ()),
            (self.kb, ()),
            (self.tmp / "second", ()),
            (elsewhere, (f"--git-dir={git_dir / 'worktrees' / 'second'}",)),
        ):
            with self.subTest(cwd=cwd, args=args):
                done = self.git(*args, "push", to, "main", ok=False, cwd=cwd)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("Gungye Wiki stopped this push", done.stderr)
                self.assertIn("The knowledge base kb/ is not declared public", done.stderr)
        self.assertEqual(self.git("for-each-ref", cwd=bare).stdout, "")

    def test_a_broken_tool_lets_the_push_go_on_and_says_so(self) -> None:
        self.new_kb()
        self.commit()
        bare = self.bare()
        self.hook.write_text(hook_text((self.tmp / "gone's").as_posix()), encoding="utf-8", newline="\n")
        done = self.git("push", str(bare), "main")
        self.assertIn("Gungye Wiki WARN", done.stderr)
        self.assertEqual(done.stderr.count("Gungye Wiki WARN"), 2)  # one line in each language

    def test_a_hook_of_someone_else_stays_as_it_is(self) -> None:
        self.fake_uv()
        theirs = b"#!/bin/sh\ncat > seen-by-theirs\nexit 0\n"
        self.hook.parent.mkdir(exist_ok=True)
        self.hook.write_bytes(theirs)
        self.hook.chmod(0o755)
        out = self.new_kb()
        self.assertIn("NOT stopped yet", out)
        self.assertIn(LINE, out)
        code, out = self.run_(push_check, "--on", "--kb", str(self.kb))
        self.assertEqual((code, self.hook.read_bytes()), (1, theirs), out)
        self.commit()
        # The line, as a person adds it. Theirs still gets git's input.
        self.hook.write_bytes(theirs.replace(b"\n", b"\n" + LINE.encode() + b"\n", 1))
        self.assertEqual(self.run_(push_check, "--on", "--kb", str(self.kb))[0], 0)
        bare = self.bare()
        self.git("push", "-q", str(bare), "main")
        self.assertIn("refs/heads/main", (self.repo / "seen-by-theirs").read_text(encoding="utf-8"))
        self.git("commit", "-q", "--allow-empty", "-m", "y")
        self.assertNotEqual(self.git("push", f"ext::git %s {bare.as_posix()}", "main", ok=False).returncode, 0)

    def test_a_hook_folder_of_someone_else_stays_as_it_is(self) -> None:
        self.git("config", "core.hooksPath", ".husky/_")
        (self.repo / ".husky" / "_").mkdir(parents=True)
        out = self.new_kb()
        self.assertIn(LINE, out)
        self.assertFalse(self.hook.exists())
        self.assertEqual(list((self.repo / ".husky" / "_").iterdir()), [])
        self.assertTrue((self.repo / ".git" / BESIDE).is_file())
        self.assertIn("WARN push check", self.run_(check, "--kb", str(self.kb))[1])
        (self.repo / ".husky" / "pre-push").write_text(f"# {BESIDE} is not used here\n", encoding="utf-8")
        self.assertIn("WARN push check", self.run_(check, "--kb", str(self.kb))[1])
        (self.repo / ".husky" / "pre-push").write_text(LINE + "\n", encoding="utf-8")
        self.assertNotIn("push check", self.run_(check, "--kb", str(self.kb))[1])

    def switch(self, *args: str, answer: str | None = None) -> tuple[int, str]:
        return self.run_(push_check, *args, *(() if "--all" in args else ("--kb", str(self.kb))), answer=answer)

    def kept(self, say_off: bool = False) -> str:
        """What update.py and init.py do."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            push_check.keep_push_check(self.kb, say_off)
        return out.getvalue()

    def test_only_a_person_switches_it_off_and_off_stays_off(self) -> None:
        self.new_kb()
        toml, sha = (self.kb / "kb.toml").read_bytes(), self.commit()
        self.assertTrue(self.switch("--status")[1].startswith("on "))
        for answer in (None, "", "n"):
            self.assertEqual(self.switch("--off", answer=answer)[0], 4)
        self.assertEqual(self.push(f"{self.url}/open", sha)[0], 3)
        self.assertEqual(self.switch("--off", answer="y")[0], 0)
        self.assertFalse(self.hook.exists())
        self.assertEqual((self.kept(), self.hook.exists()), ("", False))  # update.py says nothing
        self.assertIn("it is off for this repository", self.kept(say_off=True))
        self.assertIn("it is off for this repository", self.run_(check, "--kb", str(self.kb))[1])
        self.assertIn("off for", self.switch("--status")[1])
        self.assertEqual(self.push(f"{self.url}/open", sha), (0, ""))  # started by a line in another hook
        self.assertEqual((self.kb / "kb.toml").read_bytes(), toml)
        other = self.tmp / "other"
        self.git("init", "-q", str(other))
        self.assertIn("from now on", self.new_kb(other / "kb"))  # only this repository
        self.assertEqual(self.switch("--on")[0], 4)
        self.assertFalse(self.hook.exists())
        self.assertEqual(self.switch("--on", answer="y")[0], 0)
        self.assertTrue(self.hook.exists())
        self.assertEqual(self.push(f"{self.url}/open", sha)[0], 3)
        self.hook.unlink()
        self.assertIn("NOT IN PLACE", self.switch("--status")[1])
        self.assertEqual(self.switch("--on")[0], 0)  # it was not off: nothing to ask
        self.assertTrue(self.hook.exists())

    def another_kb(self, folder: str, kb_id: str) -> None:
        """One that came by a pull: no command of ours has seen it."""
        shutil.copytree(self.kb, self.repo / folder)
        toml = self.repo / folder / "kb.toml"
        toml.write_text(re.sub(r'(?m)^id = ".*"$', f'id = "{kb_id * 32}"', toml.read_text(encoding="utf-8")), encoding="utf-8")

    def test_a_kb_that_comes_later_is_named_once_as_also_off(self) -> None:
        self.new_kb()
        self.commit()
        self.assertEqual(self.switch("--off", answer="y")[0], 0)
        self.another_kb("wiki two", "a")
        said = self.kept()
        self.assertEqual(said.count("push check"), 1, said)
        self.assertIn("before wiki two came into it", said)
        self.assertEqual(self.kept(), "")
        self.another_kb("wiki three", "b")
        sha = self.commit()
        code, said = self.push(f"{self.url}/open", sha)
        self.assertEqual((code, said.count("push check"), "before wiki three came into it" in said), (0, 1, True), said)
        self.assertEqual(self.push(f"{self.url}/open", sha), (0, ""))
        shutil.rmtree(self.kb)  # one of them is enough
        self.assertEqual(self.push(f"{self.url}/open", self.commit()), (0, ""))
        out = self.new_kb(self.repo / "four")
        self.assertEqual((out.count("push check"), "it is off for this repository" in out), (1, True), out)
        self.kb = self.repo / "four"
        self.assertEqual(self.kept(), "")

    def test_off_is_not_for_another_repository_at_the_same_place(self) -> None:
        self.new_kb()
        self.commit()
        self.git("clone", "-q", "--bare", str(self.repo), str(self.tmp / "same.git"), cwd=self.tmp)
        self.assertEqual(self.switch("--off", answer="y")[0], 0)

        self.repo.rename(self.tmp / "away")
        self.git("clone", "-q", str(self.tmp / "same.git"), str(self.repo), cwd=self.tmp)
        self.assertTrue(self.switch("--status")[1].startswith("off "))  # the same KB again
        self.assertEqual(self.kept(), "")
        self.repo.rename(self.tmp / "away too")
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.assertIn("from now on", self.new_kb())
        self.assertTrue(self.switch("--status")[1].startswith("on "))
        sha = self.commit()
        self.assertEqual(self.push(f"{self.url}/open", sha)[0], 3)
        shutil.rmtree(self.kb)  # only the commit holds it
        self.assertEqual(self.push(f"{self.url}/open", sha)[0], 3)
        self.git("checkout", "-q", "--", ".")
        self.assertEqual(self.switch("--off")[0], 4)  # a person has to say it for this one
        self.assertEqual(self.switch("--off", answer="y")[0], 0)
        self.assertEqual(self.push(f"{self.url}/open", sha), (0, ""))
        self.assertEqual(answers_file().read_text(encoding="utf-8").count("\n"), 1)
        self.assertEqual(self.switch("--on", answer="y")[0], 0)
        self.assertEqual(answers_file().read_text(encoding="utf-8"), "")

    def without_an_id(self, kb: Path) -> None:
        self.new_kb(kb)
        text = (kb / "kb.toml").read_text(encoding="utf-8")
        (kb / "kb.toml").write_text(re.sub(r'(?m)^id = ".*"$', "", text), encoding="utf-8")

    def test_off_for_a_kb_without_an_id(self) -> None:
        self.without_an_id(self.kb)
        sha = self.commit()
        self.assertEqual(self.switch("--off", answer="y")[0], 0)
        self.assertEqual(self.push(f"{self.url}/open", sha), (0, ""))
        self.assertEqual(self.kept(), "")
        self.without_an_id(self.repo / "team, 둘")  # it goes by its folder
        said = self.kept()
        self.assertEqual((said.count("push check"), "before team, 둘 came into it" in said), (1, True), said)
        self.assertEqual(self.kept(), "")
        self.assertEqual(self.push(f"{self.url}/open", self.commit()), (0, ""))

    def test_off_as_0_2_0_wrote_it_for_a_kb_without_an_id(self) -> None:
        self.without_an_id(self.kb)
        sha = self.commit()
        self.assertEqual(self.switch("--off", answer="y")[0], 0)
        file = answers_file()
        file.write_text(re.sub(r"(?m)^off \S+ ", "off - ", file.read_text(encoding="utf-8")), encoding="utf-8")
        self.assertTrue(file.read_text(encoding="utf-8").startswith("off - "))
        self.assertEqual(self.push(f"{self.url}/open", sha), (0, ""))
        self.assertEqual(self.kept(), "")
        self.assertEqual(self.switch("--on", answer="y")[0], 0)
        self.assertEqual(file.read_text(encoding="utf-8"), "")

    def test_a_bare_repository_is_not_the_one_around_it(self) -> None:
        self.fake_uv()
        self.new_kb()
        self.commit()
        self.assertEqual(self.switch("--off", answer="y")[0], 0)
        to = f"ext::git %s {self.bare().as_posix()}"
        self.git("push", "-q", to, "main:other")  # off
        for place in (self.tmp / "own.git", self.repo / "inside.git"):
            self.git("clone", "-q", "--bare", str(self.repo), str(place), cwd=self.tmp)
            (place / "hooks").mkdir(exist_ok=True)
            (place / "hooks" / "pre-push").write_text(hook_text(ROOT.as_posix()), encoding="utf-8", newline="\n")
            (place / "hooks" / "pre-push").chmod(0o755)
            for cwd in (self.repo, self.kb, self.tmp):
                with self.subTest(place=place, cwd=cwd):
                    done = self.git(f"--git-dir={place}", "push", to, "main", cwd=cwd, ok=False)
                    self.assertNotEqual(done.returncode, 0)
                    self.assertIn("Gungye Wiki stopped this push", done.stderr)

    def test_off_for_every_kb_on_this_computer(self) -> None:
        self.new_kb()
        sha = self.commit()
        self.assertEqual(self.switch("--off", "--all")[0], 4)
        self.assertEqual(self.switch("--off", "--all", answer="y")[0], 0)
        self.assertEqual(self.push(f"{self.url}/open", sha), (0, ""))  # its hook is still there
        other = self.tmp / "other"
        self.git("init", "-q", str(other))
        self.assertIn("it is off for every knowledge base on this computer", self.new_kb(other / "kb"))
        self.assertFalse((other / ".git" / "hooks" / "pre-push").exists())
        self.assertIn("every knowledge base", self.switch("--status")[1])
        self.assertTrue(self.switch("--status", "--all")[1].startswith("off "))
        self.assertEqual(self.switch("--on", answer="y")[0], 1)  # one alone cannot be on then
        self.assertEqual(self.switch("--on", "--all", answer="y")[0], 0)
        self.assertEqual(self.push(f"{self.url}/open", sha)[0], 3)

    def test_a_kb_cannot_switch_it_off_itself(self) -> None:
        self.new_kb()
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as out:
            out.write("\n[push_check]\noff = true\n")
        (self.kb / "push-check.txt").write_text("off for every knowledge base\n", encoding="utf-8")
        (self.repo / "push-check.txt").write_text("off for every knowledge base\n", encoding="utf-8")
        self.assertEqual(self.push(f"{self.url}/open", self.commit())[0], 3)

    def test_a_person_can_switch_it_off_where_git_is_not_accepted_yet(self) -> None:
        self.new_kb()
        sha = self.commit()
        self.git("worktree", "add", "-q", str(self.tmp / "second"), "-b", "second")
        self.git("config", "core.editor", "mine")
        self.assertEqual(self.switch("--off", answer="y")[0], 0)
        self.assertEqual(self.push(f"{self.url}/open", sha), (0, ""))
        self.assertIn("off for", self.run_(push_check, "--status", "--kb", str(self.tmp / "second" / "kb"))[1])

    def test_what_could_not_be_looked_at_is_not_called_in_place(self) -> None:
        self.new_kb()
        self.assertEqual([(f.state, f.do) for f in doctor._push_check(self.kb, "shop")], [("ok", "")])
        self.git("config", "core.editor", "mine")
        git_facts.forget()
        found, = doctor._push_check(self.kb, "shop")
        self.assertEqual((found.state, "could not be looked at" in found.said, "not accepted" in found.said), ("wrong", True, True), found)
        self.assertRegex(found.do, r" trust --kb \S")
        self.assertIn("could not be looked at", push_check.missing_push_check(self.kb))
        for problem in (RuntimeError("no git; really"), OSError("gone")):
            with self.subTest(problem=problem), mock.patch.object(push_check.GitPushHook, "state", side_effect=problem):
                found, = doctor._push_check(self.kb, "shop")
                self.assertEqual((found.state, "could not be looked at" in found.said), ("wrong", True), found)
                self.assertRegex(found.do, r"^uv run scripts/push_check\.py --status --kb \S")

    def test_switching_off_leaves_what_is_not_ours(self) -> None:
        self.new_kb()
        self.hook.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.assertEqual(self.run_(push_check, "--off", "--kb", str(self.kb), answer="y")[0], 0)
        self.assertTrue(self.hook.exists())

    def test_update_puts_it_in_for_a_colleague_and_renews_it(self) -> None:
        self.new_kb()
        self.hook.unlink()
        self.assertIn("--on", self.run_(check, "--kb", str(self.kb))[1])
        self.assertFalse(self.hook.exists())  # check.py changes nothing
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            push_check.keep_push_check(self.kb)
            push_check.keep_push_check(self.kb)
        self.assertEqual(out.getvalue().count("push check"), 1)
        self.hook.write_text(hook_text((self.tmp / "gone").as_posix()), encoding="utf-8")  # the program moved
        push_check.keep_push_check(self.kb)
        self.assertEqual(self.hook.read_text(encoding="utf-8"), hook_text(ROOT.as_posix()))

    def test_refresh_owned_hooks_updates_pinned_version_and_respects_foreign(self) -> None:
        self.new_kb()
        old_ver = self.tmp / "program" / "versions" / "0.8.1"
        (old_ver / "scripts").mkdir(parents=True)
        (old_ver / "scripts" / "push_check.py").write_text("", encoding="utf-8")
        (old_ver / ".shipped").write_text("", encoding="utf-8")
        self.hook.write_text(hook_text(old_ver.as_posix()), encoding="utf-8", newline="\n")
        refreshed = push_hook.refresh_owned_hooks([self.kb], ROOT)
        self.assertEqual(refreshed, [self.kb.resolve()])
        self.assertEqual(self.hook.read_text(encoding="utf-8"), hook_text(ROOT.as_posix()))
        # Foreign hook is never overwritten.
        foreign = "#!/bin/sh\nexit 0\n"
        self.hook.write_text(foreign, encoding="utf-8", newline="\n")
        self.assertEqual(push_hook.refresh_owned_hooks([self.kb], ROOT), [])
        self.assertEqual(self.hook.read_text(encoding="utf-8"), foreign)
        # Missing hook is never installed by refresh_owned_hooks.
        self.hook.unlink()
        self.assertEqual(push_hook.refresh_owned_hooks([self.kb], ROOT), [])
        self.assertFalse(self.hook.exists())

    def test_update_refreshes_the_exact_old_hook_and_it_checks_a_real_commit(self) -> None:
        self.fake_uv()
        self.new_kb()
        prior_root = (self.tmp / "old 'program'").as_posix()
        self.hook.write_text(push_hook._legacy_text(prior_root), encoding="utf-8", newline="\n")
        self.assertIn("old hook still needs to be updated", push_check.missing_push_check(self.kb))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            push_check.keep_push_check(self.kb)
        self.assertIn("updated the old Git push check hook", output.getvalue())
        self.assertEqual(self.hook.read_text(encoding="utf-8"), hook_text(ROOT.as_posix()))
        self.assertEqual(push_check.missing_push_check(self.kb), "")
        sha, bare = self.commit(), self.bare()
        done = self.git("push", "-q", str(bare), "main")
        self.assertEqual(done.stderr, "")
        self.assertEqual(self.git("rev-parse", "main", cwd=bare).stdout.strip(), sha)

    def test_update_preserves_a_foreign_hook_calling_the_old_side_file(self) -> None:
        self.new_kb()
        side = self.repo / ".git" / push_hook.LEGACY_BESIDE
        caller = f"#!/bin/sh\n{push_hook.LEGACY_LINE}\n# maintained separately\n".encode()
        self.hook.write_bytes(caller)
        side.write_bytes(push_hook._legacy_text(self.tmp.as_posix()).encode())
        push_check.keep_push_check(self.kb)
        self.assertEqual(self.hook.read_bytes(), caller)
        self.assertEqual(side.read_text(encoding="utf-8"), hook_text(ROOT.as_posix()))
        self.assertFalse((side.parent / push_hook.BESIDE).exists())
        self.assertEqual(push_check.missing_push_check(self.kb), "")

    def test_refresh_does_not_replace_customized_old_hooks(self) -> None:
        self.new_kb()
        body = (push_hook._legacy_text(self.tmp.as_posix()) + "# maintained separately\n").encode()
        paths = (self.hook, self.repo / ".git" / push_hook.LEGACY_BESIDE)
        for path in paths:
            path.write_bytes(body)
        self.assertEqual(push_hook.refresh_owned_hooks([self.kb], ROOT), [])
        push_check.keep_push_check(self.kb)
        for path in paths:
            self.assertEqual(path.read_bytes(), body)

    def test_deleted_installed_version_hook_falls_back_to_anc(self) -> None:
        self.new_kb()
        self.commit()
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        marker = self.tmp / "gye-ran"
        gye = bin_dir / "gye"
        gye.write_text(f"#!/bin/sh\necho \"$@\" > '{marker.as_posix()}'\nexit 0\n", encoding="utf-8", newline="\n")
        gye.chmod(0o755)
        old_ver = self.tmp / "program" / "versions" / "0.8.1"
        self.hook.write_text(hook_text(old_ver.as_posix()), encoding="utf-8", newline="\n")
        old_path = os.environ["PATH"]
        try:
            os.environ["PATH"] = f"{bin_dir}{os.pathsep}{old_path}"
            done = self.git("push", str(self.bare()), "main")
        finally:
            os.environ["PATH"] = old_path
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(marker.is_file())
        self.assertIn("push_check --hook", marker.read_text(encoding="utf-8"))
        self.assertNotIn("Gungye Wiki WARN", done.stderr)

    def test_worktrees_share_it(self) -> None:
        self.new_kb()
        self.commit()
        self.git("worktree", "add", "-q", str(self.tmp / "second"), "-b", "second")
        self.hook.unlink()
        push_check.keep_push_check(self.tmp / "second" / "kb")
        self.assertIn(MARK, self.hook.read_text(encoding="utf-8"))

    def test_a_kb_in_no_repository_has_no_hook(self) -> None:
        folder = self.tmp / "alone"
        self.assertNotIn("push check", self.new_kb(folder))
        self.assertEqual(self.run_(push_check, "--on", "--kb", str(folder))[0], 1)

    def test_update_warns_of_a_repository_that_is_public_already(self) -> None:
        self.new_kb()
        self.git("remote", "add", "origin", f"{self.url}/open")
        self.assertIn(f"{self.url}/open is a public repository", push_check.already_public(self.kb))
        self.git("remote", "set-url", "origin", f"{self.url}/login")
        self.assertEqual(push_check.already_public(self.kb), "")
        self.git("remote", "set-url", "origin", f"{self.url}/open")
        self.run_(peers, "name", "--visibility", "public", "--kb", str(self.kb), answer="y")
        asked = len(self.asked)
        self.assertEqual((push_check.already_public(self.kb), len(self.asked)), ("", asked))


class TestDeclaring(PushCase):
    def test_a_person_is_asked_before_a_kb_is_declared_public(self) -> None:
        self.new_kb()
        before = (self.kb / "kb.toml").read_bytes()
        for answer in (None, "n", ""):
            code, out = self.run_(peers, "name", "--visibility", "public", "--kb", str(self.kb), answer=answer)
            self.assertEqual((code, (self.kb / "kb.toml").read_bytes()), (4, before), out)
        self.assertEqual(self.run_(peers, "name", "--visibility", "public", "--kb", str(self.kb), answer="y")[0], 0)
        self.assertEqual(read_identity(self.kb).visibility, "public")
        self.assertEqual(self.run_(peers, "name", "--visibility", "public", "--kb", str(self.kb))[0], 0)  # nothing changes
        self.assertEqual(self.run_(peers, "name", "--visibility", "private", "--kb", str(self.kb))[0], 0)  # stricter

    def test_init_asks_too(self) -> None:
        args = ("--pack", "packs/code-repo", "--kb", str(self.kb), "--visibility", "public")
        self.assertEqual(self.run_(init, *args)[0], 4)
        self.assertFalse(self.kb.exists())
        self.assertEqual(self.run_(init, *args, answer="yes")[0], 0)
        self.assertEqual(read_identity(self.kb).visibility, "public")


if __name__ == "__main__":
    unittest.main()

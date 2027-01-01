"""`gye log init`, `add` and `confirm`: nothing before a person's yes, and only a person makes a line more than unconfirmed."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.own_log import read_own_log, write_own_log  # noqa: E402
from gungye_wiki.adapters.peers import read_identity, read_list  # noqa: E402
from gungye_wiki.adapters.which_kb import read_defaults  # noqa: E402
from gungye_wiki.domain.log_lines import placed  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.shell_words import quoted  # noqa: E402
from scripts import init, log, peers  # noqa: E402
from gungye_wiki.adapters.ai_session import NAMES  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from tests.test_peers import run  # noqa: E402
from tests.living_codec import read_rows  # noqa: E402

DAY = "2026-12-14"


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


class WriteCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.enterContext(mock.patch.dict(os.environ, {
            "HOME": str(self.home), "USERPROFILE": str(self.home), "GUNGYE_WIKI_CONFIG_DIR": str(self.tmp / "settings"), "GUNGYE_WIKI_CACHE_DIR": str(self.tmp / "cache"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}))
        for mark in NAMES:  # an AI tool may have started the tests
            os.environ.pop(mark, None)
        self.kb = self.home / "gungye-wiki" / "work"
        self.day = self.kb / "log" / f"{DAY}.md"

    def call(self, *args: str, typed: str | None = None, command=log) -> tuple[int, str]:
        """`typed`: what a person answers in a terminal; None = nobody sits there."""
        out = io.StringIO()
        given = io.StringIO() if typed is None else Terminal(typed)
        with mock.patch.object(sys, "stdin", given), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = command.main(list(args))
            except SystemExit as stopped:
                code = int(stopped.code or 0)
        return code, out.getvalue()

    def run_as(self, expected: int, *args: str, typed: str | None = None, command=log) -> str:
        code, out = self.call(*args, typed=typed, command=command)
        self.assertEqual(code, expected, out)
        return out

    def add(self, kind: str, *lines: str, expected: int = 0, typed: str | None = None) -> str:
        return self.run_as(expected, "add", kind, *lines, "--day", DAY, typed=typed)

    def rows(self) -> Rows:
        ctx = load_kb_context(str(self.kb), sources="skip")
        return read_rows(ctx.codec, str(ctx.dump_dir))

    def grades(self) -> dict[str, str]:
        return {n["id"].rpartition(".")[2]: n["confidence"] for n in self.rows().table("node") if n["id"].startswith("log.")}

    def everything(self) -> dict[str, bytes]:
        """All files but the lock and the cache, which a question may write."""
        return {str(p.relative_to(self.tmp)): p.read_bytes() for p in sorted(self.tmp.rglob("*"))
                if p.is_file() and p.name != "dumps.lock" and p.relative_to(self.tmp).parts[0] != "cache"}


class TestInit(WriteCase):
    def test_the_first_line_makes_a_private_log_without_a_person(self) -> None:
        self.add("done", "[shop] 고침 ^a1")
        who = read_identity(self.kb)
        self.assertEqual((who.name, who.visibility), ("work", "private"))
        self.run_as(0, "index")
        self.assertEqual(self.grades(), {"a1": "heuristic"})

    def test_it_is_not_made_where_something_is_already(self) -> None:
        self.kb.mkdir(parents=True)
        (self.kb / "mine.txt").write_text("mine", encoding="utf-8")
        before = self.everything()
        self.assertIn("uv run scripts/log.py init", self.add("done", "[shop] 고침", expected=4))
        self.assertEqual(self.everything(), before)

    def test_the_first_line_stops_when_the_old_log_is_not_registered(self) -> None:
        legacy = self.home / "anchorwiki" / "work"
        legacy.mkdir(parents=True)
        (legacy / "kb.toml").write_text('[kb]\nname = "work"\n', encoding="utf-8")
        before = self.everything()
        output = self.add("done", "[shop] 고침", expected=4)
        self.assertIn(str(legacy), output)
        self.assertIn("init --as-default --kb", output)
        self.assertEqual(self.everything(), before)
        self.assertFalse(self.kb.exists())

    def test_an_old_log_below_the_old_folder_is_named_and_found_again(self) -> None:
        old = self.home / "anchorwiki" / "work" / "kb"
        self.run_as(0, "init", "--kb", str(old), typed="y\n")
        self.add("done", "[shop] before the upgrade ^a1")
        shutil.rmtree(self.tmp / "settings")  # an account without the list and without the choice of a log
        before = self.everything()
        output = self.add("done", "[shop] 고침", expected=4)
        self.assertEqual(self.everything(), before)
        self.assertFalse(self.kb.exists())
        self.assertIn(f"init --as-default --kb {quoted(str(old))}", output)
        self.run_as(0, "init", "--as-default", "--kb", str(old), typed="y\n")
        self.assertIn("before the upgrade", self.run_as(0, "ask", "upgrade"))

    def test_every_old_log_is_named(self) -> None:
        legacy = self.home / "anchorwiki" / "work"
        wikis = [legacy, legacy / "kb", legacy / "teams" / "web shop"]
        for wiki in wikis:
            wiki.mkdir(parents=True, exist_ok=True)
            (wiki / "kb.toml").write_text('[kb]\nname = "work"\n', encoding="utf-8")
        before = self.everything()
        output = self.add("done", "[shop] 고침", expected=4)
        for wiki in wikis:
            self.assertIn(f"init --as-default --kb {quoted(str(wiki))}", output)
        self.assertEqual(self.everything(), before)
        self.assertFalse(self.kb.exists())

    def test_an_old_folder_without_a_wiki_does_not_stop_the_first_line(self) -> None:
        (self.home / "anchorwiki" / "work" / "kb").mkdir(parents=True)
        self.add("done", "[shop] 고침")
        self.assertTrue((self.kb / "kb.toml").is_file())

    def test_it_is_not_made_in_a_repository_with_a_remote(self) -> None:
        for args in (("init", "-q", str(self.home)), ("-C", str(self.home), "remote", "add", "origin", "https://example.com/dots.git")):
            subprocess.run(["git", *args], check=True, capture_output=True)
        self.assertIn("uv run scripts/log.py init", self.add("done", "[shop] 고침", expected=4))
        self.assertFalse(self.kb.exists())

    def test_nothing_happens_before_a_yes(self) -> None:
        for args in (("index",), ("confirm", "k3f9")):
            for typed in (None, "y\ny\n"):
                self.assertIn("uv run scripts/log.py add", self.run_as(4, *args, typed=typed))
        self.assertIn("uv run scripts/log.py init", self.run_as(4, "init"))
        self.run_as(4, "init", typed="n\n")
        self.run_as(4, "init", typed="")
        self.assertEqual(self.everything(), {})
        self.assertEqual(list(self.home.iterdir()), [])

    def test_a_yes_makes_a_private_kb_of_its_own(self) -> None:
        out = self.run_as(0, "init", typed="y\n")
        self.assertIn(str(self.kb), out)
        who = read_identity(self.kb)
        self.assertEqual((who.name, who.visibility), ("work", "private"))
        self.assertEqual([(kb.name, kb.path) for kb in read_list()], [("work", str(self.kb))])
        self.assertEqual(read_defaults().everywhere, "")  # which KB answers is not changed
        self.add("done", "[shop] 고침 ^a1")
        self.run_as(0, "index")
        self.assertEqual(self.grades(), {"a1": "heuristic"})

    @unittest.skipIf(os.name == "nt", "Windows has no such modes")
    def test_nobody_else_can_read_it(self) -> None:
        before = os.umask(0o022)
        try:
            self.run_as(0, "init", typed="y\n")
            self.add("done", "[shop] 고침")
            self.run_as(0, "index")
        finally:
            self.assertEqual(os.umask(before), 0o022)  # the commands put it back
        for place in (self.kb.parent, self.kb, *self.kb.rglob("*")):
            self.assertEqual(place.stat().st_mode & 0o077, 0, place)

    def test_no_verb_shows_a_key(self) -> None:
        key, name = "ghp_" + "Zk3" * 12, "sk" + "-" + "a1b2" * 6  # invented; the second one may be the name of a KB

        def said(*args: str, typed: str | None = None) -> str:
            given = io.StringIO() if typed is None else Terminal(typed)
            with mock.patch.object(sys, "stdin", given):
                code, *out = run(log, *args)
            self.assertNotIn("invalid choice", "".join(map(str, out)))
            self.assertFalse(key in "".join(map(str, out)) or name in "".join(map(str, out)), [a.replace(key, "KEY") for a in args])
            return str(code)

        self.assertEqual(said("init", "--name", name, typed="y\n"), "0")
        self.assertEqual(said("add", "lesson", "[shop] 짧았다 -> 먼저 시험한다 ^l1", "--day", DAY), "0")
        for line in (f"[shop] {key}", f"[{key}] x", f"[shop] x (files: {key}.py)", f"[shop] x (from: ^{key})"):
            self.assertNotEqual(said("add", "done", line, "--day", DAY), "0")
        self.assertNotEqual(said("add", "done", f"[shop] {key}", "--day", DAY, typed="y\n"), "0")
        self.assertEqual(said("index"), "0")
        with self.day.open("a", encoding="utf-8") as day:
            day.write(f"\n## 한 일\n- [{key}] a\n- [shop] b (ticket: {key})\n")
        (self.day.parent / f"{key}.md").write_text("x", encoding="utf-8")
        self.assertEqual(said("index"), "5")
        text = self.tmp / "text.md"
        text.write_text(f"{key}\n", encoding="utf-8")
        for args in (
            ("ask", key), ("ask", "--project", key), ("ask", "--when", key), ("ask", "시험", "--type", "lesson"), ("ask", "--type", "lesson", "--json"),
            ("lessons", key), ("lessons", "--files", key), ("lessons", "--project", "shop"), ("report", "--day", DAY), ("report", "--day", DAY, "--json"),
            ("report", "--day", DAY, "--check", str(text)), ("confirm", key), ("share", "l1", "--to", key), ("repos", "remove", key), ("collect",),
        ):
            said(*args)
        for args in (("confirm", key), ("share", "l1", "--to", key)):
            said(*args, typed="y\n")
        clone = self.home / f"clone_{key}"
        subprocess.run(["git", "init", "-q", str(clone)], check=True)
        self.assertEqual(said("repos", "add", str(clone), "--email", "a@example.org", "--name", key, typed="y\n"), "0")
        said("repos", "list")
        said("collect")

    def test_a_line_in_a_repository_is_found_before_it_is_committed(self) -> None:
        self.run_as(0, "init", typed="y\n")
        git = ["git", "-C", str(self.kb), "-c", "user.name=n", "-c", "user.email=n@example.com", "-c", "commit.gpgsign=false"]
        for step in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "x")):
            subprocess.run([*git, *step], check=True)
        self.add("done", "[shop] 기린 줄을 적음 ^a1")
        self.run_as(0, "index")
        self.assertIn("기린 줄을 적음", self.run_as(0, "ask", "기린"))

    def test_a_repository_made_later_gets_the_push_check(self) -> None:
        def hook() -> Path:
            return self.kb / ".git" / "hooks" / "pre-push"

        def fresh() -> None:
            hook().unlink()

        self.run_as(0, "init", typed="y\n")
        self.add("done", "[shop] 고침 ^a1")
        self.run_as(0, "index")
        self.assertNotIn("push check", self.run_as(0, "ask", "고침"))  # no repository, nothing to say
        subprocess.run(["git", "init", "-q", str(self.kb)], check=True)
        self.assertIn("WARN push check", self.run_as(0, "ask", "고침"))
        self.assertFalse(hook().exists())  # asking writes nothing
        for verb in (("index",), ("add", "done", "[shop] 또 고침", "--day", DAY), ("init",)):
            with self.subTest(verb=verb):
                self.run_as(0, *verb, typed="y\n" if verb == ("init",) else None)
                self.assertIn("Gungye Wiki push check", hook().read_text(encoding="utf-8"))
                self.assertNotIn("push check", self.run_as(0, "ask", "고침"))
                fresh()
        subprocess.run(["git", "-C", str(self.kb), "remote", "add", "origin", "https://example.com/x.git"], check=True)
        self.run_as(4, "index")  # nobody agreed to the remote, and yet a push is looked at from here on
        self.assertIn("Gungye Wiki push check", hook().read_text(encoding="utf-8"))

    def test_a_repository_with_a_remote_is_asked_about(self) -> None:
        repository = self.tmp / "repository"
        subprocess.run(["git", "init", "-q", str(repository)], check=True)
        self.kb = repository / "work"
        where = ("--kb", str(self.kb))
        subprocess.run(["git", "-C", str(repository), "remote", "add", "origin", "https://user:" + "word@example.com/x.git"], check=True)
        before = self.everything()
        out = self.run_as(4, "init", *where, typed="y\nn\n")
        self.assertIn("origin", out)
        self.assertNotIn("user:word", out)
        self.assertEqual(self.everything(), before)
        self.run_as(0, "init", *where, typed="y\ny\n")
        self.add("done", "[shop] 고침 ^a1")
        self.run_as(0, "index")
        subprocess.run(["git", "-C", str(repository), "remote", "add", "second", "https://example.com/y.git"], check=True)
        day = self.kb / "log" / f"{DAY}.md"
        text = day.read_bytes()
        self.assertIn("log.py init --kb", self.add("done", "[shop] 또 고침", expected=4))
        self.run_as(4, "index")
        self.assertEqual(day.read_bytes(), text)
        self.run_as(0, "init", *where, typed="y\ny\n")
        self.run_as(0, "index")

    def test_a_kb_made_by_hand_in_such_a_repository_stops_too(self) -> None:
        repository = self.tmp / "repository"
        subprocess.run(["git", "init", "-q", str(repository)], check=True)
        kb = repository / "kb"
        self.run_as(0, "--pack", "packs/work-log", "--kb", str(kb), "--name", "mine", "--visibility", "private", command=init)
        self.run_as(1, "index", "--kb", str(kb))  # no day yet: it got that far
        subprocess.run(["git", "-C", str(repository), "remote", "add", "origin", "https://example.com/x.git"], check=True)
        self.assertIn("remote", self.run_as(4, "index", "--kb", str(kb)))

    def test_a_log_that_is_there_is_taken_up_again(self) -> None:
        self.run_as(0, "init", typed="y\n")
        self.add("done", "[shop] 고침 ^a1")
        self.run_as(0, "index")
        before = {k: v for k, v in self.everything().items() if k.startswith("home")}
        for file in (self.tmp / "settings").iterdir():
            file.unlink()
        self.run_as(4, "index")
        self.run_as(0, "init", typed="y\n")
        self.assertEqual({k: v for k, v in self.everything().items() if k.startswith("home")}, before)
        self.assertIn("nothing to change", self.run_as(0, "index"))

    def test_a_folder_or_kb_that_does_not_fit_is_left_alone(self) -> None:
        full = self.tmp / "full"
        full.mkdir()
        (full / "a.txt").write_text("x", encoding="utf-8")
        code, team = self.tmp / "code", self.tmp / "team"
        self.run_as(0, "--pack", "packs/code-repo", "--kb", str(code), "--name", "code", "--visibility", "private", command=init)
        self.run_as(0, "--pack", "packs/work-log", "--kb", str(team), "--name", "team", command=init)
        def outside_the_cache() -> dict[str, bytes]:  # to look at a wiki makes its database there
            return {name: data for name, data in self.everything().items() if not name.startswith("cache" + os.sep)}

        before = outside_the_cache()
        for folder in (full, code, team):
            self.run_as(1, "init", "--kb", str(folder), typed="y\ny\n")
        self.assertEqual(outside_the_cache(), before)

    def test_the_name_may_be_taken(self) -> None:
        other = self.tmp / "other"
        self.run_as(0, "--pack", "packs/code-repo", "--kb", str(other), "--name", "work", command=init)
        self.run_as(0, "add", str(other), command=peers)
        self.assertIn("--name", self.run_as(1, "init", typed="y\n"))
        self.assertFalse(self.kb.exists())
        self.run_as(0, "init", "--name", "my-log", typed="y\n")
        self.add("done", "[shop] 고침")
        self.assertTrue(self.day.exists())


class LogThere(WriteCase):
    def setUp(self) -> None:
        super().setUp()
        self.run_as(0, "init", typed="y\n")


class TestTheDefaultLog(LogThere):
    """The default log takes the lines of every project. A yes to a log inside a repository with a remote is for that log alone."""

    def setUp(self) -> None:
        super().setUp()
        self.repository = self.tmp / "repository"
        subprocess.run(["git", "init", "-q", str(self.repository)], check=True)
        subprocess.run(["git", "-C", str(self.repository), "remote", "add", "origin", "https://example.com/x.git"], check=True)
        self.theirs = self.repository / "log-of-shop"

    def told(self, *more: str, typed: str = "y\ny\n", expected: int = 0) -> str:
        return self.run_as(expected, "init", "--kb", str(self.theirs), "--name", "shop-log", *more, typed=typed)

    def lines(self, kb: Path) -> str:
        day = kb / "log" / f"{DAY}.md"
        return day.read_text(encoding="utf-8") if day.exists() else ""

    def test_a_yes_to_another_log_leaves_the_default_as_it_is(self) -> None:
        out = self.told()
        self.assertIn("Your default log stays work; lines go into this one only with --kb.", out)
        self.assertNotIn("lines of all projects", out)
        self.assertIn("as shop-log; your default log stays work; next: ", out)
        self.assertEqual(read_own_log().kb, "work")
        for number in range(2):  # in turns, and nobody is asked again
            self.add("done", f"[shop] mine {number}")
            self.add("done", f"[shop] theirs {number}", "--kb", str(self.theirs))
        self.assertEqual((self.lines(self.kb).count("mine"), self.lines(self.kb).count("theirs")), (2, 0))
        self.assertEqual((self.lines(self.theirs).count("mine"), self.lines(self.theirs).count("theirs")), (0, 2))

    def test_without_the_yes_the_refusal_says_what_the_command_does(self) -> None:
        self.told(typed="y\nn\n", expected=4)
        self.assertFalse(self.theirs.exists())
        self.run_as(0, "--pack", "packs/work-log", "--kb", str(self.theirs), "--name", "shop-log", "--visibility", "private", command=init)
        out = self.run_as(4, "add", "done", "[shop] x", "--kb", str(self.theirs))
        self.assertIn("The yes is for this log alone, and your default log stays work. Ask the user", out)
        self.told()
        self.run_as(0, "add", "done", "[shop] x", "--kb", str(self.theirs))

    def test_without_default_log_the_refusal_mentions_apart_add(self) -> None:
        from gungye_wiki.adapters.own_log import OwnLog

        self.told(typed="y\nn\n", expected=4)
        self.run_as(0, "--pack", "packs/work-log", "--kb", str(self.theirs), "--name", "shop-log", "--visibility", "private", command=init)
        with mock.patch("scripts.log.read_own_log", return_value=OwnLog()):
            out = self.run_as(4, "add", "done", "[shop] x", "--kb", str(self.theirs))
        self.assertIn("There is no default log yet, so this makes it the default for every folder", out)
        self.assertIn(f"apart add {quoted('<folder>')} --name shop-log", out)

    def test_the_default_moves_only_with_its_own_option(self) -> None:
        self.told()
        out = self.told("--as-default", typed="y\n")  # the remotes were agreed to already
        self.assertIn("The default log changes from work to shop-log.\n", out.partition("[y/N]")[0].splitlines(keepends=True)[0])
        self.assertIn("The lines of all projects go there", out)
        self.assertNotIn("on this computer only", out)
        self.assertIn("it is the default log now, before it was work", out)
        self.add("done", "[shop] theirs")
        self.assertIn("theirs", self.lines(self.theirs))
        self.run_as(0, "init", "--as-default", typed="y\n")
        self.assertEqual(read_own_log().kb, "work")
        self.add("done", "[shop] theirs too", "--kb", str(self.theirs))  # its yes stays with it
        self.add("done", "[shop] mine")
        self.assertIn("mine", self.lines(self.kb))

    def test_the_yes_of_an_older_version_is_for_its_default_log(self) -> None:
        self.told("--as-default")
        own = read_own_log()
        self.assertEqual((own.kb, bool(own.remotes), own.agreed), ("shop-log", True, ()))  # as 0.8.3 writes it
        subprocess.run(["git", "-C", str(self.repository), "remote", "add", "second", "https://example.com/y.git"], check=True)
        self.add("done", "[shop] x", expected=4)
        write_own_log(replace(own, kb="work"))  # the default is another one: a yes for one log is none for the next
        self.add("done", "[shop] x", "--kb", str(self.theirs), expected=4)


class TestAdd(LogThere):
    def test_outside_a_terminal_a_line_is_by_an_agent(self) -> None:
        self.add("done", "[shop] 고침 (result: 됨)", "- [shop] 또 고침", "[shop] 셋 (by: agent)")
        self.assertRegex(self.day.read_text(encoding="utf-8"), (
            r"^# 2026-12-14\n\n## 한 일\n- \[shop\] 고침 \(result: 됨, by: agent\) \^[a-z0-9]{4}\n"
            r"- \[shop\] 또 고침 \(by: agent\) \^[a-z0-9]{4}\n- \[shop\] 셋 \(by: agent\) \^[a-z0-9]{4}\n$"))
        self.run_as(0, "index")
        self.assertEqual(set(self.grades().values()), {"heuristic"})

    def test_nobody_else_can_say_it_was_a_person_or_git(self) -> None:
        self.assertIn("terminal", self.add("done", "[shop] 고침 (by: person)", expected=4))
        for typed in (None, "y\n"):
            self.add("done", "[shop] 고침 (repo: shop, commit: 1a2b3c4, by: git)", expected=1, typed=typed)
        self.assertFalse(self.day.exists())

    def test_no_other_spelling_makes_it_a_person(self) -> None:
        for line in (
            "[shop] 하나 (by: agent) (by: person)", "[shop] 둘 (by: person) (by: agent)", "[shop] 셋 (result: 됨 (by: person))", "[shop] 넷 (BY: person)",
            "[shop] 다섯 \uff08by: person\uff09", "[shop] 여섯 (by:person)", "[shop] 일곱 (by: Person)", "[shop] 여덟 (by: person",
        ):
            self.call("add", "done", line, "--day", DAY)
        self.run_as(0, "index")
        self.assertEqual(list(self.grades().values()), ["heuristic"] * 3)

    def test_a_person_in_a_terminal_is_asked(self) -> None:
        out = self.add("done", "[shop] 고침", expected=4, typed="n\n")
        self.assertIn("[shop] 고침", out)
        self.assertFalse(self.day.exists())
        self.add("done", "[shop] 고침 ^a1", typed="y\n")
        self.add("done", "[shop] 기계가 적음 (by: agent) ^a2", typed="")  # says so by itself: nobody is asked
        self.assertIn("고침 (by: person) ^a1\n", self.day.read_text(encoding="utf-8"))
        self.run_as(0, "index")
        self.assertEqual(self.grades(), {"a1": "tool-checked", "a2": "heuristic"})

    def test_a_wrong_line_is_not_written(self) -> None:
        self.add("todo", "[shop] 다듬기 ^t1")
        before = self.everything()
        value = "ghp_" + "Zk3" * 12
        for kind, line in (
            ("done", "프로젝트 없음"), ("done", "[shop] 고침 (due: 2026-12-18)"), ("done", "[shop] 고침 (ends: ^nope)"), ("done", "[shop] 고침 ^t1"),
            ("lesson", "[shop] 한쪽만"), ("done", f"[shop] 열쇠 {value}"), ("done", "[shop] 하나\n[shop] 둘"),
        ):
            out = self.add(kind, "[shop] 맞는 줄 -> 이어짐" if kind == "lesson" else "[shop] 맞는 줄", line, expected=1)
            self.assertNotIn(value, out)
            self.assertEqual(self.everything(), before, line)
        self.assertNotIn(value, self.add("done", f"[shop] 열쇠 {value}", expected=1, typed="y\n"))  # nobody is asked with it either

    def test_a_line_may_name_one_that_is_there_or_comes_with_it(self) -> None:
        self.add("todo", "[shop] 다듬기 ^t1")
        self.add("done", "[shop] 다듬음 (ends: ^t1) ^a1", "[shop] 살펴봄 (from: ^a1)")
        self.add("교훈", "[shop] 늦었다 -> 먼저 한다 (from: ^a1)")
        self.run_as(0, "index")
        self.assertEqual({e["rel"] for e in self.rows().table("edge")}, {"in_project", "follows", "learned_from"})

    def test_a_day_is_today_unless_said(self) -> None:
        with mock.patch.object(log, "_today", lambda _: date(2026, 12, 20)):
            self.run_as(0, "add", "done", "[shop] 고침")
            self.run_as(1, "add", "done", "[shop] 고침", "--day", "2026-12-21")
            self.run_as(2, "add", "done", "[shop] 고침", "--day", "12/14")
        self.assertEqual([p.name for p in (self.kb / "log").iterdir()], ["2026-12-20.md"])

    def test_the_next_question_finds_it(self) -> None:
        out = self.add("decision", "[shop] 기린은 이레를 기다린다 ^d1", "[shop] 코끼리는 하루를 기다린다 ^d2")
        self.assertIn("ok log add: 2 lines in 2026-12-14.md:4, 5 (d1, d2), found from now on\n", out)
        self.assertNotIn("WARN", self.run_as(0, "ask", "기린"))
        self.assertIn("nothing to change", self.run_as(0, "index"))

    def test_ids_are_asked_for_in_pieces_and_none_is_forgotten(self) -> None:
        self.add("done", "[shop] one ^a1", "[shop] two ^a2", "[shop] three ^a3")
        ctx, there = load_kb_context(str(self.kb), sources="skip"), [f"log.2026-12-14.a{n}" for n in (1, 2, 3)]
        with mock.patch.object(log, "ROWS_AT_ONCE", 2):
            self.assertTrue(log._stored(ctx, there))
            self.assertFalse(log._stored(ctx, [*there, "log.2026-12-14.b1"]))

    def test_older_lines_without_an_id_are_changed_only_after_a_yes(self) -> None:
        text = "## 한 일\n" + "".join(f"- [shop] 옛일 {n}\n" for n in range(30))
        self.day.write_text(text, encoding="utf-8")
        for given in (("add", "done", "[shop] 고침 ^a1", "--day", DAY), ("learn", "짧았다", "먼저 시험한다", "--project", "shop", "--when", "x")):
            with self.subTest(given[0]):
                out = self.run_as(0, *given)
                self.assertIn("found from now on", out)
                self.assertIn("30 unnumbered line(s) left untouched", out)
                self.assertIn("--write-ids", out)
        self.run_as(4, "index")
        self.assertTrue(self.day.read_text(encoding="utf-8").startswith(text))
        self.assertEqual(len(self.grades()), 2)
        self.run_as(0, "index", "--write-ids")
        self.assertEqual(len(self.grades()), 32)

    def test_what_somebody_writes_meanwhile_stays(self) -> None:
        self.day.write_text("## 한 일\n- [shop] 하나 ^a1\n", encoding="utf-8")
        real = LocalFS.exchange_bytes
        times: list[int] = []

        def slow(fs: LocalFS, path: str, before: bytes, after: bytes) -> bool:
            if not times:
                self.day.write_text("## 한 일\n- [shop] 하나 ^a1\n- [shop] 그 사이 ^a2\n", encoding="utf-8")
            times.append(1)
            return real(fs, path, before, after)

        with mock.patch.object(LocalFS, "exchange_bytes", slow):
            self.add("done", "[shop] 셋 ^a3")
        self.assertEqual(self.day.read_text(encoding="utf-8"), "## 한 일\n- [shop] 하나 ^a1\n- [shop] 그 사이 ^a2\n- [shop] 셋 (by: agent) ^a3\n")

    def test_a_day_that_somebody_begins_meanwhile_stays(self) -> None:
        real = LocalFS.create_private
        times: list[int] = []

        def slow(fs: LocalFS, path: str, data: bytes) -> bool:
            if not times:
                self.day.write_text("## 한 일\n- [shop] 그 사이 ^a1\n", encoding="utf-8")
            times.append(1)
            return real(fs, path, data)

        with mock.patch.object(LocalFS, "create_private", slow):
            self.add("done", "[shop] 둘 ^a2")
        self.assertEqual(self.day.read_text(encoding="utf-8"), "## 한 일\n- [shop] 그 사이 ^a1\n- [shop] 둘 (by: agent) ^a2\n")

    def test_a_place_that_would_swallow_the_line_is_refused(self) -> None:
        text = "## 한 일\n- [shop] 하나 ^a1\n```\n열어 둔 코드\n"
        self.day.write_text(text, encoding="utf-8")
        self.add("done", "[shop] 둘", expected=1)
        self.assertEqual(self.day.read_text(encoding="utf-8"), text)


class TestThePlace(unittest.TestCase):
    def test_below_its_heading_and_nothing_else_moves(self) -> None:
        new = ["- NEW"]
        for before, after in (
            ("", "# 2026-12-14\n\n## 한 일\n- NEW\n"),
            ("# x\n\n## 한 일\n- a\n  more\n\n## 결정\n- b\n", "# x\n\n## 한 일\n- a\n  more\n- NEW\n\n## 결정\n- b\n"),
            ("# x\n\n## 결정\n- b", "# x\n\n## 결정\n- b\n\n## 한 일\n- NEW\n"),
            ("## 한 일\n\n## 결정\n- b\n", "## 한 일\n- NEW\n\n## 결정\n- b\n"),
            ("## 한 일\n- a\n### 메모\n글\n", "## 한 일\n- a\n- NEW\n### 메모\n글\n"),
            ("\ufeff## 한 일\r\n- a\r\n", "\ufeff## 한 일\r\n- a\r\n- NEW\r\n"),
            ("## Done:\n- a\n```\n## 한 일\n```\n", "## Done:\n- a\n```\n## 한 일\n```\n- NEW\n"),
            ("## 한 일\n- a\n```\n## 결정\n```\n- b\n", "## 한 일\n- a\n```\n## 결정\n```\n- b\n- NEW\n"),
        ):
            self.assertEqual(placed(before, f"{DAY}.md", "done", new), after)


class TestConfirm(LogThere):
    def setUp(self) -> None:
        super().setUp()
        self.add("done", "[shop] 고침 ^a1", "[shop] 또 고침 (from: ^a1) ^a2")
        self.run_as(0, "index")

    def ties(self, line_id: str) -> set[str]:
        return {e["confidence"] for e in self.rows().table("edge") if e["src"].endswith(line_id)}

    def test_only_a_person_who_types_the_id_confirms(self) -> None:
        before = self.everything()
        self.assertIn("terminal", self.run_as(4, "confirm", "a1"))
        for typed in ("", "y\n", "a2\n"):
            self.assertIn("[shop] 고침", self.run_as(4, "confirm", "a1", typed=typed))
        self.assertEqual(self.everything(), before)
        self.run_as(0, "confirm", "^a1", typed="a1\n")
        self.assertEqual(self.grades(), {"a1": "confirmed", "a2": "heuristic"})
        self.assertEqual((self.ties("a1"), self.ties("a2")), ({"tool-checked"}, {"heuristic"}))
        self.assertIn("nothing to change", self.run_as(0, "index"))

    def test_several_at_once_each_for_itself(self) -> None:
        self.run_as(4, "confirm", "a1", "a2", typed="a1\nno\n")
        self.assertEqual(self.grades(), {"a1": "confirmed", "a2": "heuristic"})

    def test_what_is_asked_about_is_the_line_as_it_is_now(self) -> None:
        self.day.write_text(self.day.read_text(encoding="utf-8").replace("또 고침", "새로 씀"), encoding="utf-8")
        self.assertIn("새로 씀", self.run_as(0, "confirm", "a2", typed="a2\n"))
        self.assertEqual(self.grades()["a2"], "confirmed")
        self.day.write_text(self.day.read_text(encoding="utf-8").replace("새로 씀", "아주 새로 씀"), encoding="utf-8")
        self.run_as(0, "index")
        self.assertEqual(self.grades()["a2"], "heuristic")

    def test_an_item_that_a_model_ended_shows_that_line_too(self) -> None:
        self.add("todo", "[shop] 다듬기 (by: person) ^t1", typed="y\n")
        self.add("done", "[shop] 다듬음 (ends: ^t1) ^a3")
        out = self.run_as(0, "confirm", "t1", typed="t1\n")
        self.assertIn("다듬음", out)
        node = self.rows().get("node", (f"log.{DAY}.t1",))
        assert node is not None
        self.assertEqual((node["confidence"], json.loads(node["attrs_json"])["status"]), ("confirmed", "ended"))

    def test_an_id_that_is_not_there_or_needs_nothing(self) -> None:
        self.run_as(1, "confirm", "zz9", typed="zz9\n")
        self.add("done", "[shop] 내가 함 ^p1", typed="y\n")
        self.assertIn("nothing to confirm", self.run_as(0, "confirm", "p1", typed=""))


class TestShare(WriteCase):
    def setUp(self) -> None:
        super().setUp()
        self.run_as(0, "init", typed="y\n")
        self.team = self.tmp / "team"
        self.run_as(0, "--pack", "packs/work-log", "--kb", str(self.team), command=init)
        self.add("done", "[shop] 비밀 이야기 ^a1")
        self.add("lesson", "[shop] 짧았다 -> 더한다 (when: 날짜 계산, files: refund.py, ticket: SHOP-1, commit: 1a2b3c4, from: ^a1) ^l1")

    def shared(self) -> str:
        return "".join(p.read_text(encoding="utf-8") for p in sorted((self.team / "log").glob("*.md")))

    def test_only_a_person_after_seeing_the_exact_line(self) -> None:
        self.assertIn("log.py share l1 --to", self.run_as(4, "share", "l1", "--to", str(self.team)))
        self.run_as(4, "share", "l1", "--to", str(self.team), typed="n\n")
        self.assertEqual(self.shared(), "")
        out = self.run_as(0, "share", "^l1", "--to", str(self.team), typed="y\n")
        self.assertIn("[shop] 짧았다 -> 더한다 (when: 날짜 계산, files: refund.py)", out)
        self.assertIn("그 KB를 읽는 사람은 모두", out)

    def test_it_is_unconfirmed_there_and_says_nothing_else_of_the_log(self) -> None:
        self.run_as(0, "share", "l1", "--to", str(self.team), typed="y\n")
        said = self.shared()
        for private in ("SHOP-1", "1a2b3c4", "a1", "by:", "비밀"):
            self.assertNotIn(private, said)
        ctx = load_kb_context(str(self.team), sources="skip")
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        found = [n for n in rows.table("node") if n["type"] == "lesson"]
        self.assertEqual([(n["confidence"], n["label"]) for n in found], [("heuristic", "더한다")])
        self.assertTrue([e for e in rows.table("evidence") if e["row_key"] == f"node:{found[0]['id']}"])
        self.assertIn("stands there already", self.run_as(1, "share", "l1", "--to", str(self.team), typed="y\n"))

    def test_all_of_the_line_its_day_and_its_readers_are_shown(self) -> None:
        self.add("lesson", "[shop] " + "길" * 5000 + " 끝에숨은말 -> 더한다 ^l5")
        out = self.run_as(4, "share", "l5", "--to", str(self.team), typed="n\n")
        self.assertIn("끝에숨은말", out)
        self.assertIn(f"the file of {DAY}", out)
        self.run_as(0, "name", "--name", "team", "--visibility", "private", "--kb", str(self.team), command=peers)
        self.assertNotIn("Whoever reads", self.run_as(4, "share", "l1", "--to", str(self.team), typed="n\n"))
        subprocess.run(["git", "init", "-q", str(self.team)], check=True)
        subprocess.run(["git", "-C", str(self.team), "remote", "add", "origin", "https://git.example.invalid/team.git"], check=True)
        out = self.run_as(4, "share", "l1", "--to", str(self.team), typed="n\n")
        self.assertIn("Whoever reads", out)
        self.assertIn("git remote: origin", out)

    def test_a_sign_that_cannot_be_shown_is_refused_without_a_question(self) -> None:
        for sign in ("\x1b[2K", "\u202e"):
            self.day.write_text(f"## 교훈\n- [shop] 하나{sign} -> 가 (by: person) ^l9\n", encoding="utf-8")
            out = self.run_as(1, "share", "l9", "--to", str(self.team), typed="y\n")
            self.assertNotIn("[y/N]", out)
            self.assertEqual(self.shared(), "")

    def test_what_is_not_shared(self) -> None:
        self.assertIn("no lesson", self.run_as(1, "share", "a1", "--to", str(self.team), typed="y\n"))
        self.assertIn("already", self.run_as(1, "share", "l1", "--to", str(self.kb), typed="y\n"))
        code = self.tmp / "code"
        self.run_as(0, "--pack", "packs/code-repo", "--kb", str(code), command=init)
        self.assertIn("work-log", self.run_as(1, "share", "l1", "--to", str(code), typed="y\n"))
        self.add("lesson", "[shop] 틀렸다 -> 표를 읽는다 (corrects: ^l1, by: person) ^l2", typed="y\n")
        self.assertIn("share that one", self.run_as(1, "share", "l1", "--to", str(self.team), typed="y\n"))

    def test_add_and_learn_succeed_when_another_line_has_no_id(self) -> None:
        self.day.write_text("## 한 일\n- [shop] 번호 없는 기존 줄\n", encoding="utf-8")
        out = self.add("done", "[shop] 새로 추가한 줄")
        self.assertIn("새로 추가한 줄", out)
        self.assertIn("\n- [shop] 번호 없는 기존 줄\n", self.day.read_text(encoding="utf-8"))
        learn_out = self.run_as(0, "learn", "같은 실수", "먼저 확인한다", "--project", "shop", "--when", "수정 전")
        self.assertIn("ok log learn:", learn_out)
        self.assertIn("번호 없는 기존 줄", self.day.read_text(encoding="utf-8"))
        self.add("done", "[shop] 첫 줄 ^dup1")
        dup_out = self.add("done", "[shop] 중복 줄 ^dup1", expected=1)
        self.assertIn("is taken", dup_out)


if __name__ == "__main__":
    unittest.main()

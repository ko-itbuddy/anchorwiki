"""One command asks the user about everything a KB needs on this machine, and answers to nobody else."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import TextIO
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own
from tests.links_here import LINKS, NO_LINKS  # noqa: E402
from test_fresh_read import commit_push, git  # noqa: E402
from test_untrusted_folders import Case, lines_of  # noqa: E402
from test_terminal import typed_bytes  # noqa: E402

from gungye_wiki.adapters.peers import write_list  # noqa: E402
from gungye_wiki.adapters.vcs import git_env, trust as trust_list  # noqa: E402
from gungye_wiki.adapters.vcs.all_settings import short_name  # noqa: E402
from scripts import trust  # noqa: E402


class Screen(io.StringIO):
    def isatty(self) -> bool:
        return True


class Typed(io.StringIO):
    def isatty(self) -> bool:
        return True


class TestTrust(Case):
    """A KB with two folders of the user outside its repository, and a source whose repository has a deploy key."""

    def setUp(self) -> None:
        super().setUp()
        self.register()
        self.outside = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for name in ("one", "two"):
            (self.outside / name).mkdir()
            (self.outside / name / "a.md").write_text(f"# {name}\n\nwords of {name}\n", encoding="utf-8")
            self.ok("add_source", name, str(self.outside / name), "--kind", "doc")
        git(self.user, "config", "core.sshCommand", "ssh -i deploy")
        self.list.unlink()  # the same KB on another machine

    def test_what_cannot_be_read_is_asked_again_and_what_was_accepted_stays(self) -> None:
        code, said = self.answer(stdin=typed_bytes(b"y", b"\xe3", "ㅛ".encode()))  # then the input ends
        self.assertEqual((code, said.count("Not understood"), len(self.lines())), (4, 2, 1), said)

    def test_on_the_numbered_screen_all_accepts_what_is_shown_and_y_nothing(self) -> None:
        code, said = self.answer(args=("--also", str(self.kb)), stdin=typed_bytes(b"\xe3", "ㅛ".encode(), b"y"))
        self.assertEqual((said.count("Not understood"), self.lines()), (2, []), said)
        self.assertIn("type all for the 3 thing(s) above", said)
        code, said = self.answer(args=("--also", str(self.kb)), stdin=typed_bytes(b"y", b"all"))
        self.assertEqual((code, len(self.lines())), (0, 3), said)

    def lines(self) -> list[str]:
        return self.list.read_text(encoding="utf-8").splitlines() if self.list.exists() else []

    def answer(self, *typed: str, args: tuple[str, ...] = (), stdin: TextIO | None = None) -> tuple[int, str]:
        out = Screen()
        given = stdin or Typed("".join(f"{x}\n" for x in typed))
        with mock.patch.object(sys, "stdin", given), redirect_stdout(out), redirect_stderr(out), mock.patch.dict(os.environ):
            for of_a_session in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "ANTIGRAVITY_CONVERSATION_ID"):
                os.environ.pop(of_a_session, None)  # the user in a terminal of their own
            code = trust.main(["--kb", str(self.kb), *args])
        return code, out.getvalue()

    def test_one_message_names_the_command_first_and_everything_open(self) -> None:
        commit_push(self.author, {"code/app.py": "x = 2\n"}, "newer")
        newer = git(self.author, "rev-parse", "HEAD")
        for command, args in (("query", ("words",)), ("fetch", ()), ("ingest", ()), ("update", ()), ("sync", ("plan",))):
            with self.subTest(command):
                done = self.cli(command, *args)
                self.assertEqual(done.returncode, 4, done.stderr)
                self.assertEqual(len(set(lines_of(done.stderr))), len(lines_of(done.stderr)))
                self.assertEqual(len(lines_of(done.stderr)), 3, done.stderr)
                self.assertIn("core.sshcommand", done.stderr)
                self.assertIn(" trust --kb ", done.stderr)
                self.assertNotIn("trusted-folders.txt", done.stderr)
                self.assertNotIn("[load]", done.stdout)
        known = subprocess.run(["git", "cat-file", "-e", newer], cwd=self.user, capture_output=True, check=False)
        self.assertNotEqual(known.returncode, 0, "nothing was fetched")
        for line in lines_of(done.stderr):
            self.accept(f"  {line}")
        self.ok("query", "words")

    def test_yes_to_all_opens_the_kb(self) -> None:
        code, said = self.answer("y", "yes", "Y")
        self.assertEqual((code, said.count("[y/N]"), len(self.lines())), (0, 3, 3), said)
        self.ok("fetch")
        self.ok("query", "words")
        self.assertEqual(self.answer()[0], 0)  # nothing to ask

    def test_a_no_leaves_the_rest_accepted(self) -> None:
        code, said = self.answer("y", "", "y")
        self.assertEqual((code, len(self.lines())), (4, 2), said)
        self.assertIn("1 not accepted", said)
        code, said = self.answer("y")
        self.assertEqual((code, said.count("[y/N]")), (0, 1), said)

    def test_only_yes_is_yes(self) -> None:
        code, _ = self.answer("n", "yes please")  # the third is never answered
        self.assertEqual((code, self.lines()), (4, []))

    def test_without_a_terminal_nothing_is_written(self) -> None:
        code, said = self.answer(stdin=io.StringIO("y\ny\ny\n"))
        self.assertEqual((code, len(lines_of(said)), self.lines()), (4, 3, []), said)
        self.answer("y", "y", "y")
        before = self.lines()
        self.assertEqual(self.answer(args=("--remove", str(self.user)), stdin=io.StringIO())[0], 4)
        self.assertEqual(self.lines(), before)
        self.assertEqual(self.answer(stdin=io.StringIO())[0], 0)

    @unittest.skipUnless(LINKS, NO_LINKS)
    def test_a_link_is_shown_with_the_folder_it_leads_to(self) -> None:
        link, real = self.outside / "one", self.outside / "real-folder"
        link.rename(real)
        link.symlink_to(real)
        rows = (self.kb / "dumps" / "source.sql").read_text(encoding="utf-8")
        self.assertIn(link.as_posix(), rows)  # one way of writing on every system; a person is told the way of this one
        code, said = self.answer("y", "y", "y")
        self.assertEqual(code, 0, said)
        self.assertIn(f"outside its own repository: {real} (the knowledge base says {link}, which leads there)", said)
        self.assertIn(str(real), [line.partition(" ")[2] for line in self.lines()])
        link.unlink()
        shutil.copytree(real, link)  # another folder in its place is asked about again
        self.assertEqual(self.answer("n")[0], 4)

    @unittest.skipUnless(LINKS, NO_LINKS)
    def test_a_folder_of_the_kb_that_lies_elsewhere_is_asked_first(self) -> None:
        shutil.move(self.kb / "snapshots", self.outside / "kept") if (self.kb / "snapshots").exists() else (self.outside / "kept").mkdir()
        (self.kb / "snapshots").symlink_to(self.outside / "kept")
        for command, args in (("check", ()), ("query", ("words",)), ("update", ()), ("fetch", ()), ("sync", ("plan",)), ("words", ("--missing",))):
            with self.subTest(command):
                done = self.cli(command, *args)
                self.assertEqual(done.returncode, 4, done.stderr)
                self.assertIn("Nothing was fetched", done.stderr)
                self.assertIn(" trust --kb ", done.stderr)
                self.assertNotIn("trusted-folders.txt", done.stderr)
        code, said = self.answer("y", "y", "y", "y")
        self.assertEqual((code, said.count("[y/N]")), (0, 4), said)
        self.assertLess(said.index("snapshots is a link"), said.index("outside its own repository"))

    def test_everything_that_a_yes_accepts_is_on_the_screen(self) -> None:
        self.answer("y", "y", "y")
        for i in range(28):
            git(self.user, "config", f"odd{i}.name", f"value-{i}")
        git(self.user, "config", "alias.zz", "!start-this")
        git(self.user, "config", "http.https://h.invalid/.extraHeader", "AUTHORIZATION: basic aGVsbG8=")
        git(self.user, "config", "http.https://h.invalid/.sslVerify", "false")
        git(self.user, "config", "credential.helper", "!f() { echo password=pa55; run-it $(also-this); }; f")
        short = self.cli("query", "words").stderr
        self.assertIn("33 in all; scripts/trust.py shows each", short)
        code, said = self.answer("n")
        self.assertEqual(code, 4)
        for i in range(28):
            self.assertIn(f"  odd{i}.name = value-{i}\n", said)
        for told in ("core.sshcommand = ssh -i deploy", "alias.zz = !start-this", "echo password=pa55; run-it $(also-this)", "extraheader = value hidden",
                     "Do not share this screen",
                     "git --no-pager config --show-origin --get-all http.https://h.invalid/.extraheader", "http.https://h.invalid/.sslverify = false"):
            self.assertIn(told, said)
        self.assertNotIn("aGVsbG8", said + short)
        self.assertNotIn("pa55", short)
        for early in ("core.sshcommand =", "alias.zz =", "credential.helper ="):
            self.assertLess(said.index(early), said.index("Other settings"))
        self.assertLess(said.index("odd27.name"), said.index("[y/N]"))

    def test_what_is_too_much_for_a_screen_gets_no_yes(self) -> None:
        self.answer("y", "y", "y")
        before = self.lines()
        for name, value, many in (("odd.name", "x" * 990 + "; start-this", 1), ("odd{}.name", "x", 101), ("odd{}.name", "y" * 900, 30)):
            with self.subTest(name, many=many):
                saved = (self.user / ".git" / "config").read_bytes()
                with (self.user / ".git" / "config").open("a", encoding="utf-8") as out:
                    out.write("".join(f'[odd{i}]\n\tname = "{value}"\n' for i in range(many)))
                code, said = self.answer("y", "y")
                self.assertEqual((code, said.count("[y/N]"), self.lines()), (4, 0, before), said)
                self.assertIn(str(self.user / ".git" / "config"), said)
                (self.user / ".git" / "config").write_bytes(saved)

    def test_long_paths_and_odd_characters_are_shown_in_full(self) -> None:
        deep = self.outside.joinpath(*["d" * 100] * 5)
        deep.mkdir(parents=True)
        (deep / "a.md").write_text("# deep\n\nwords\n", encoding="utf-8")
        self.ok("add_source", "deep", str(deep), "--kind", "doc")
        self.list.unlink()
        git(self.user, "config", "odd.name", "a\x1b[2Kb\nc")
        said = self.answer("n")[1]
        self.assertIn(f"outside its own repository: {deep}.", said)
        self.assertRegex(said, r"odd\.name = a\\x1b\[2Kb\\nc +<- contains characters that cannot be shown")
        self.assertNotIn("\x1b", said)
        git(self.user, "config", "odd.name", "a\\x1b[2Kb\\nc")  # the same as typed text
        self.assertRegex(self.answer("n")[1], r"(?m)odd\.name = a\\x1b\[2Kb\\nc$")

    def test_nothing_in_a_setting_hides_the_rest_of_it(self) -> None:
        """Whoever says yes has read all of it: what looks like a key could else cover a command behind it."""
        head, key = "-----BEGIN PRIVATE" + " KEY-----", "gh" + "p_" + "a1B2" * 9
        self.answer("y", "y", "y")
        git(self.user, "config", "core.sshCommand", f"ssh -o X={head} {key}; start-this")
        self.assertIn(f"core.sshcommand = ssh -o X={head} {key}; start-this\n", self.answer("n")[1])
        before = self.lines()
        with mock.patch.object(Screen, "isatty", lambda _: False):  # a person types, and what is shown goes into a file
            code, said = self.answer("y", "y")
        self.assertEqual((code, said.count("[y/N]"), self.lines()), (4, 0, before), said)
        self.assertNotRegex(said, f"{key}|start-this")
        self.assertIn("a part of this is hidden", said)
        done = self.cli("query", "words")
        self.assertNotRegex(done.stdout + done.stderr, f"{key}|start-this")

    def test_a_login_is_in_no_message_and_hides_no_program(self) -> None:
        """What can start something is in full on the terminal; no other command prints a value."""
        self.answer("y", "y", "y")
        git(self.user, "config", "--unset", "core.sshCommand")
        at, two = "@h.invalid/", "ab@pw-word-8"
        starts = (
            ("core.sshCommand", "sh -c 'token=/tmp/u/payload; $token'"), ("filter.x.smudge", "env api_key=pw-word-1 secret=pw-word-2 sh"),
            ("http.proxy", "login-name:pw-word-3@proxy.invalid:8080"), ("core.gitProxy", "sshpass -p pw-word-4 ssh"), (f"url.https://login-name:Pa$pw-word-5{at}.insteadOf", "x:"),
        )
        others = (
            ("remote.origin.token", "pw-word-6"), ("lfs.url", f"https://login-name:Pa$pw-word-7{at}x"), ("lfs.pushurl", f"https://login-name:{two}{at}x"),
            ("http.extraHeader", "Authorization: Bearer pw-word-9"), (f"http.https://login-name:pw-word-0{at}.sslVerify", "false"),
        )
        for name, value in (*starts, *others):
            git(self.user, "config", name, value)
        borrowed = self.user / ".git" / "objects" / "info" / "http-alternates"
        borrowed.write_text(f"https://login-name:pw-word-a{at}x\n", encoding="utf-8")
        for command, args in (("query", ("words",)), ("update", ()), ("check", ()), ("fetch", ()), ("sync", ("plan",))):
            with self.subTest(command):
                done = self.cli(command, *args)
                self.assertEqual(done.returncode, 4)
                self.assertNotRegex(done.stdout + done.stderr, "pw-word-[0-9a]|payload|login-name")
        self.assertNotRegex(self.answer(stdin=io.StringIO())[1], "pw-word-[0-9a]|payload|login-name")
        said = self.answer("n")[1]
        for name, value in starts:
            section, _, rest = name.partition(".")
            self.assertIn(f"{section}.{rest.rpartition('.')[0]}{'.' * ('.' in rest)}{rest.rpartition('.')[2].lower()} = {value}\n", said)
        for hidden in ("pw-word-6", "pw-word-7", "pw-word-8", "pw-word-9"):
            self.assertNotIn(hidden, said)
        self.assertEqual(said.count("value hidden, it can hold a password"), 4)
        self.assertNotIn("(hidden)", said)
        self.assertEqual(short_name(starts[4][0].lower()), "url.(...).insteadof")
        self.assertEqual(short_name("http.https://h.invalid/.sslverify"), "http.https://h.invalid/.sslverify")

    def test_two_settings_never_share_one_yes(self) -> None:
        self.answer("y", "y", "y")
        config = self.user / ".git" / "config"
        git(self.user, "config", "--unset", "core.sshCommand")
        plain = config.read_text(encoding="utf-8")
        for sign in ("=", " = "):
            with self.subTest(sign):
                config.write_text(f'{plain}[core "sshcommand{sign}sh ./p #"]\n\tz = 1\n', encoding="utf-8")
                code, said = self.answer("y")
                self.assertEqual(code, 0, said)
                self.assertIn("characters are the name", said)
                config.write_text(f'{plain}[core]\n\tsshCommand = "sh ./p #.z{sign}1"\n', encoding="utf-8")
                code, said = self.answer("n")
                self.assertEqual((code, said.count("[y/N]")), (4, 1), said)
        # A line accepted by an earlier version still counts.
        facts = json.dumps([str(self.user), "core.sshcommand=ssh -i old"])
        with self.list.open("a", encoding="utf-8") as out:
            out.write(f"{hashlib.sha256(facts.encode()).hexdigest()} {self.user}\n")
        config.write_text(f'{plain}[core]\n\tsshCommand = ssh -i old\n', encoding="utf-8")
        self.assertEqual(self.answer()[0], 0)

    def test_a_command_to_paste_starts_nothing_else(self) -> None:
        for text, bare in (("team/my-kb_1.0", True), ("C:\\a$ b", False), ("C:\\$(calc)", False), ("C:\\it's %x%", False), ("C:\\x\u2019; calc", False), ("-x", False), ("--%", False), ("+refs/heads/main:refs/remotes/origin/main", True), ("+$(calc)", False), ("--kb", True), ("--row-key", True), ("--kb;calc", False), ("a&b\u2019", False)):
            with self.subTest(text):
                got = trust_list.quoted(text, windows=True)
                self.assertEqual((got == text, trust_list.in_powershell(text, windows=True) == ""), (bare, bare))
                if not bare:
                    self.assertEqual((got[0], got[-1]), ("'", "'"))
                    inner = got[1:-1]
                    for quote in "'\u2018\u2019\u201a\u201b":
                        self.assertNotIn(quote, inner.replace(quote * 2, ""))
        for text in ("C:\\team\\my-kb_1.0", "C:\\a b", "C:\\it's", "+", "a&b", "a|b;c", "(calc)", "@(calc)", "<x>", "\ud658\ubd88 {a}"):
            with self.subTest(text):
                self.assertEqual((trust_list.quoted(text, windows=True), trust_list.in_powershell(text, windows=True)), (f'"{text}"', ""))
        for sign in "$`\"%!\u201c\u201d\u201e\n\0":
            with self.subTest(sign=sign):  # each of them means something between double quotes, in one shell or another
                self.assertEqual(trust_list.quoted(f"C:\\a b{sign}c", windows=True)[0], "'")
        self.assertEqual(trust_list.quoted("/a b", windows=False), "'/a b'")
        tab = trust_list.how_to_accept(Path("/x/a\tb"))
        self.assertIn("rename the folder", tab)
        self.assertNotIn("uv run", tab)

    def test_the_list_keeps_its_line_ends_and_holds_nothing_twice(self) -> None:
        self.answer("y", "y", "y")
        # On Windows the list has these line ends already.
        self.list.write_bytes(self.list.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n") + b"# note\r\n")
        self.assertEqual(self.answer(args=("--remove", str(self.outside / "one")))[0], 0)
        kept = self.list.read_bytes()
        self.assertEqual((kept.count(b"\r\n"), kept.count(b"\n")), (3, 3))
        if hasattr(os, "getuid"):
            self.list.chmod(0o666)
            self.answer("y")
            self.assertEqual(self.list.read_bytes(), kept)

    def test_folders_that_are_gone_are_taken_out_after_one_yes(self) -> None:
        self.answer("y", "y", "y")
        gone, note = self.outside / "one", "# my note"
        with self.list.open("a", encoding="utf-8") as out:
            out.write(f"{note}\n{'0' * 64} {gone}\n")
        before = self.lines()
        self.assertEqual(self.answer("y", args=("--remove-missing",)), (0, "ok no accepted folder is missing\n"))
        shutil.rmtree(gone)
        self.assertEqual(self.answer(args=("--remove-missing",), stdin=io.StringIO("y\n"))[0], 4)
        for typed in ("", "n", "yes please"):
            with self.subTest(typed):
                code, said = self.answer(typed, args=("--remove-missing",))
                self.assertEqual((code, said.count("[y/N]"), f"{gone} (2 times)" in said, "nothing was changed" in said), (0, 1, True, True), said)
                self.assertNotIn(str(self.outside / "two"), said)
        self.assertEqual(self.lines(), before)
        code, said = self.answer("y", args=("--remove-missing",))
        self.assertEqual((code, "took back 2 line(s)" in said), (0, True), said)
        self.assertEqual(self.lines(), [line for line in before if not line.endswith(str(gone))])
        self.assertIn(note, self.lines())

    def moved(self) -> list[Path]:
        """Three KBs that were accepted, each with a folder of its own, all moved to another place."""
        old, new, kbs = self.outside / "old", self.outside / "new", []
        first = self.kb
        for name in ("a", "b", "c"):
            (old / name).mkdir(parents=True)
            (old / f"{name}-docs").mkdir()
            (old / f"{name}-docs" / "a.md").write_text(f"# {name}\n", encoding="utf-8")
            shutil.copytree(first, old / name / "kb")
            self.kb = old / name / "kb"
            self.ok("add_source", f"docs-{name}", str(old / f"{name}-docs"), "--kind", "doc")
            kbs.append(new / name / "kb")
        self.assertEqual(self.answer(*"yyyyyy")[0], 0)  # what all three share
        old.rename(new)
        for kb in kbs:
            for file in kb.rglob("*.sql"):
                text = file.read_text(encoding="utf-8")
                for was, now in ((str(old), str(new)), (old.as_posix(), new.as_posix())):  # a dump writes it with "/" on Windows too
                    text = text.replace(was, now)
                file.write_text(text, encoding="utf-8", newline="\n")
        self.kb = kbs[0]
        return kbs

    @staticmethod
    def numbers(said: str, *kbs: Path) -> str:
        """The numbers on the screen that stand under these KBs."""
        found = re.findall(r"^--- for (.+)$(?:(?!^--- for )[\s\S])*?^\[(\d+)\]", said, re.MULTILINE)
        return " ".join(number for kb, number in found if kb in map(str, kbs))

    def test_several_kbs_are_accepted_in_one_run_and_only_the_chosen_folders(self) -> None:
        a, b, c = self.moved()
        before = self.lines()
        also = ("--also", str(b), str(c))
        code, said = self.answer(args=also, stdin=io.StringIO("1 2 3\n"))
        self.assertEqual((code, self.lines()), (4, before), said)  # no terminal, no person
        for typed in ("", "y", "all 1", "1 99", "0", "-1", "1-3"):
            with self.subTest(typed):
                code, said = self.answer(typed, args=also)
                self.assertEqual((code, self.lines()), (4, before), said)
        code, said = self.answer(self.numbers(said, a, c), args=also)
        self.assertEqual(code, 4, said)
        for kb in (a, b, c):
            self.assertIn(f"{kb.parent}-docs", said)
        self.assertIn(f"ok nothing is open for {a}", said)
        self.assertIn(f"something is still open for {b}", said)
        self.assertIn(f"ok nothing is open for {c}", said)
        self.assertIn(str(self.outside / "old"), said[said.index("not on this machine now"):])
        self.assertFalse([line for line in self.lines() if line.endswith(f"{b.parent}-docs")])
        code, said = self.answer("", args=also)
        self.assertEqual(self.numbers(said, a, c), "", said)
        code, said = self.answer(self.numbers(said, b), args=also)
        self.assertEqual(code, 0, said)
        self.assertNotIn("Type the numbers", self.answer(args=also)[1])

    def test_one_kb_that_cannot_be_read_does_not_hold_up_the_others(self) -> None:
        a, b, c = self.moved()
        (b / "kb.toml").write_text("= broken", encoding="utf-8")
        also = ("--also", str(b), str(c))
        code, said = self.answer(self.numbers(self.answer("", args=also)[1], a, c), args=also)
        self.assertEqual(code, 1, said)
        self.assertIn(f"FAIL trust {b}", said)
        self.assertIn(f"ok nothing is open for {c}", said)

    def test_what_cannot_be_looked_at_is_not_missing(self) -> None:
        there, gone = str(self.outside / "one"), str(self.outside / "gone")
        self.assertEqual(trust_list.missing([there, gone, gone]), [gone])
        with mock.patch.object(trust_list.os, "lstat", side_effect=PermissionError):
            self.assertEqual(trust_list.missing([there, gone]), [])

    def test_show_and_take_back(self) -> None:
        self.answer("y", "y", "y")
        with self.list.open("a", encoding="utf-8") as out:
            out.write("# my note, without an end")
        self.assertIn(str(self.outside / "one"), self.answer(args=("--list",))[1])
        self.assertEqual(self.answer(args=("--remove", str(self.outside / "one")))[0], 0)
        self.assertEqual(self.answer(args=("--remove", str(self.outside / "one")))[0], 1)
        self.assertNotIn(str(self.outside / "one"), self.answer(args=("--list",))[1])
        self.assertEqual(self.lines()[-1], "# my note, without an end")
        self.assertEqual(self.answer("y")[0], 0)
        self.assertEqual(self.lines()[-2], "# my note, without an end")
        self.ok("query", "words")

    @unittest.skipUnless(hasattr(os, "getuid"), "needs file modes")
    def test_a_list_that_others_can_change_does_not_count(self) -> None:
        self.list.write_text("", encoding="utf-8")
        self.list.chmod(0o666)
        code, said = self.answer("y")
        self.assertEqual(code, 1, said)
        self.assertIn("others can write", said)

    @unittest.skipUnless(hasattr(os, "getuid"), "needs file modes")
    def test_what_the_program_makes_is_for_the_user_alone(self) -> None:
        """A umask of 0002, as some systems give it, opens new files to the group."""
        for umask in (0o002, 0o022, 0):
            with self.subTest(oct(umask)):
                home = self.tmp / f"home{umask}"
                folder = home / ".config" / "gungye-wiki"
                before = os.umask(umask)
                try:
                    with mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(folder)):
                        self.assertEqual(self.answer("y", "y", "y")[0], 0)
                        git_env.add_to_own(folder / "contacted-hosts.txt", "h.invalid /x\n")
                        write_list(lambda _: [])
                        self.assertEqual(self.answer(args=("--remove", str(self.outside / "one")))[0], 0)
                        self.assertEqual(self.answer("y")[0], 0)
                finally:
                    os.umask(before)
                self.assertEqual({p.name: oct(p.stat().st_mode & 0o777) for p in (home, *home.rglob("*"))}, {
                    home.name: "0o700", ".config": "0o700", "gungye-wiki": "0o700", "trusted-folders.txt": "0o600",
                    "contacted-hosts.txt": "0o600", "knowledge-bases.toml": "0o600", "knowledge-bases.toml.lock": "0o600"})

    @unittest.skipUnless(hasattr(os, "getuid"), "needs file modes")
    def test_a_line_added_by_hand_to_an_open_list(self) -> None:
        """The message says why it did not help, and what helps."""
        folder, facts = self.outside / "one", ["a=b"]
        self.list.write_text(trust_list.how_to_trust(folder, facts).splitlines()[1].strip() + "\n", encoding="utf-8")
        self.list.chmod(0o600)
        self.assertTrue(trust_list.is_trusted(folder, facts))
        for place, opened, closed in ((self.list, 0o664, 0o600), (self.list.parent, 0o775, 0o700)):
            with self.subTest(place.name):
                place.chmod(opened)
                self.assertFalse(trust_list.is_trusted(folder, facts))
                self.assertIn("chmod go-w", trust_list.how_to_trust(folder, facts))
                self.assertIn("chmod go-w", self.cli("query", "words").stderr)
                place.chmod(closed)
                self.assertTrue(trust_list.is_trusted(folder, facts))
                self.assertNotIn("chmod", trust_list.how_to_trust(folder, facts))

    @unittest.skipUnless(sys.platform != "win32", "needs a terminal of its own")
    def test_in_a_real_terminal_and_through_anc(self) -> None:
        import pty

        ours, theirs = pty.openpty()
        os.write(ours, b"y\ny\ny\n")
        done = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "gye.py"), "trust", "--kb", str(self.kb)],
            stdin=theirs, capture_output=True, text=True, check=False,
        )
        os.close(ours)
        os.close(theirs)
        self.assertEqual((done.returncode, len(self.lines())), (0, 3), done.stdout + done.stderr)
        self.assertEqual(trust_list.accepted().count(str(self.user)), 1)

    @unittest.skipUnless(sys.platform != "win32", "needs a terminal of its own")
    def test_a_real_terminal_shows_the_whole_question(self) -> None:
        import pty

        head, key = "-----BEGIN PRIVATE" + " KEY-----", "gh" + "p_" + "a1B2" * 9
        self.answer("y", "y", "y")
        before = self.lines()
        git(self.user, "config", "core.sshCommand", f"ssh -o X={head} {key}; start-this")
        ours, theirs = pty.openpty()
        os.write(ours, b"n\n")
        with subprocess.Popen(
            [sys.executable, str(ROOT / "scripts" / "gye.py"), "trust", "--kb", str(self.kb)], stdin=theirs, stdout=theirs, stderr=theirs,
        ) as run:
            os.close(theirs)
            said = b""
            with contextlib.suppress(OSError):  # Linux says so at the end
                while piece := os.read(ours, 4096):
                    said += piece
            code = run.wait()
        os.close(ours)
        shown = said.decode("utf-8", "replace").replace("\r\n", "\n")
        self.assertIn(f"core.sshcommand = ssh -o X={head} {key}; start-this\n", shown)
        self.assertLess(shown.index("start-this"), shown.index("[y/N]"))
        self.assertEqual((code, self.lines()), (4, before), shown)


if __name__ == "__main__":
    unittest.main()

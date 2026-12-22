"""One command asks the user about everything a KB needs on this machine, and answers to nobody else."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

from test_fresh_read import commit_push, git  # noqa: E402
from test_untrusted_folders import LINE, Case  # noqa: E402

from kagkit.adapters.vcs import trust as trust_list  # noqa: E402
from scripts import trust  # noqa: E402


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

    def lines(self) -> list[str]:
        return self.list.read_text(encoding="utf-8").splitlines() if self.list.exists() else []

    def answer(self, *typed: str, args: tuple[str, ...] = (), stdin: io.StringIO | None = None) -> tuple[int, str]:
        out = io.StringIO()
        given = stdin or Typed("".join(f"{x}\n" for x in typed))
        with mock.patch.object(sys, "stdin", given), redirect_stdout(out), redirect_stderr(out):
            code = trust.main(["--kb", str(self.kb), *args])
        return code, out.getvalue()

    def test_one_message_names_the_command_first_and_everything_open(self) -> None:
        commit_push(self.author, {"code/app.py": "x = 2\n"}, "newer")
        newer = git(self.author, "rev-parse", "HEAD")
        for command, args in (("query", ("words",)), ("fetch", ()), ("ingest", ()), ("update", ()), ("sync", ("plan",))):
            with self.subTest(command):
                done = self.cli(command, *args)
                self.assertEqual(done.returncode, 4, done.stderr)
                self.assertEqual(len(set(LINE.findall(done.stderr))), len(LINE.findall(done.stderr)))
                self.assertEqual(len(LINE.findall(done.stderr)), 3, done.stderr)
                self.assertIn("core.sshcommand", done.stderr)
                self.assertLess(done.stderr.index("scripts/trust.py --kb"), done.stderr.index("trusted-folders.txt"))
                self.assertNotIn("[load]", done.stdout)
        known = subprocess.run(["git", "cat-file", "-e", newer], cwd=self.user, capture_output=True, check=False)
        self.assertNotEqual(known.returncode, 0, "nothing was fetched")
        for line in LINE.findall(done.stderr):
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
        self.assertEqual((code, len(LINE.findall(said)), self.lines()), (4, 3, []), said)
        self.answer("y", "y", "y")
        before = self.lines()
        self.assertEqual(self.answer(args=("--remove", str(self.user)), stdin=io.StringIO())[0], 4)
        self.assertEqual(self.lines(), before)
        self.assertEqual(self.answer(stdin=io.StringIO())[0], 0)

    @unittest.skipUnless(os.name == "posix", "needs links")
    def test_a_link_is_shown_with_the_folder_it_leads_to(self) -> None:
        link, real = self.outside / "one", self.outside / "real-folder"
        link.rename(real)
        link.symlink_to(real)
        rows = (self.kb / "dumps" / "source.sql").read_text(encoding="utf-8")
        self.assertIn(str(link), rows)
        code, said = self.answer("y", "y", "y")
        self.assertEqual(code, 0, said)
        self.assertIn(f"outside its own repository: {real} (the knowledge base says {link}, which leads there)", said)
        self.assertIn(str(real), [line.partition(" ")[2] for line in self.lines()])
        link.unlink()
        shutil.copytree(real, link)  # another folder in its place is asked about again
        self.assertEqual(self.answer("n")[0], 4)

    @unittest.skipUnless(os.name == "posix", "needs links")
    def test_a_folder_of_the_kb_that_lies_elsewhere_is_asked_first(self) -> None:
        shutil.move(self.kb / "snapshots", self.outside / "kept") if (self.kb / "snapshots").exists() else (self.outside / "kept").mkdir()
        (self.kb / "snapshots").symlink_to(self.outside / "kept")
        done = self.cli("check")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("scripts/trust.py --kb", done.stdout + done.stderr)
        code, said = self.answer("y", "y", "y", "y")
        self.assertEqual((code, said.count("[y/N]")), (0, 4), said)
        self.assertLess(said.index("snapshots is a link"), said.index("outside its own repository"))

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

    @unittest.skipUnless(sys.platform != "win32", "needs a terminal of its own")
    def test_in_a_real_terminal_and_through_anc(self) -> None:
        import pty

        ours, theirs = pty.openpty()
        os.write(ours, b"y\ny\ny\n")
        done = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "anc.py"), "trust", "--kb", str(self.kb)],
            stdin=theirs, capture_output=True, text=True, check=False, timeout=60,
        )
        os.close(ours)
        os.close(theirs)
        self.assertEqual((done.returncode, len(self.lines())), (0, 3), done.stdout + done.stderr)
        self.assertEqual(trust_list.accepted().count(str(self.user)), 1)


if __name__ == "__main__":
    unittest.main()

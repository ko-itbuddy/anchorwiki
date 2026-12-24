"""A source whose folder is away is not called checked: the answer says when it was last read."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own

from kagkit.application.snapshot_uc import age_of_read, age_of_unread  # noqa: E402


class WordsTest(unittest.TestCase):
    NOW = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)

    def test_a_source_that_was_not_read_is_in_the_other_line_only(self) -> None:
        stamp = {"docs": "2026-01-10T11:58:30+00:00", "code": "2026-01-10T11:59:50+00:00", "far": "2026-01-07T12:00:00+00:00"}
        unread = ["new", "far", "code"]
        self.assertEqual(age_of_read([], stamp, ["code", "docs", "far", "new"], self.NOW, unread), "docs from this machine, last checked 1 minute ago")
        self.assertEqual(
            age_of_unread(unread, stamp, self.NOW),
            "code, last read less than a minute ago; far, last read 3 days ago; new, not known when it was last read",
        )
        self.assertEqual((age_of_read([], stamp, ["code"], self.NOW, ["code"]), age_of_unread([], stamp, self.NOW)), ("", ""))


class MovedAwayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.top = Path(tmp.name).resolve()
        cls.kb = cls.top / "kb"
        (cls.kb / "dumps").mkdir(parents=True)
        (cls.kb / "kb.toml").write_text(f'pack = "{(ROOT / "packs" / "code-repo").as_posix()}"\nstore = "sqlite"\ncodec = "sqldump-4"\ncache = "null"\n', encoding="utf-8")
        for name, file, text in (("code", "app.py", "def apply_refund(amount):\n    return amount\n"), ("notes", "refund.md", "# Refund\n\nA refund is possible for thirty days.\n")):
            (cls.top / name).mkdir()
            (cls.top / name / file).write_text(text, encoding="utf-8", newline="\n")
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "v1"]):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args], cwd=cls.top / "code", check=True, capture_output=True)
        cls.run_script("add_source", "code", str(cls.top / "code"), "--kind", "code", "--branch", "main")
        cls.run_script("add_source", "notes", str(cls.top / "notes"), "--kind", "doc")
        for script in ("fetch", "ingest", "extract", "build"):
            cls.run_script(script)

    @classmethod
    def run_script(cls, script: str, *args: str) -> str:
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / f"{script}.py"), *args, "--kb", str(cls.kb)], capture_output=True, text=True, encoding="utf-8", env=dict(os.environ), timeout=60)
        if done.returncode:
            raise AssertionError(f"{script}: {done.stdout}{done.stderr}")
        return done.stdout

    def said(self) -> tuple[list[str], list[str], list[str]]:
        """The lines about the originals in query.py, answer.py and its JSON."""
        about = json.loads(self.run_script("answer", "refund", "--format", "json"))["about"]
        return (
            [line for line in self.run_script("query", "refund").splitlines() if line.startswith(("read: ", "not read: "))],
            [line[2:] for line in self.run_script("answer", "refund").splitlines() if line.startswith(("- 읽은 원본", "- 읽지 못한 원본"))],
            [line for line in about if "원본" in line],
        )

    def test_only_what_was_read_is_called_checked(self) -> None:
        stamp = self.kb / ".state" / "fetch-stamp.json"
        at = (datetime.now(timezone.utc) - timedelta(minutes=5, seconds=5)).isoformat()
        stamp.write_text(json.dumps({"code": at, "notes": at}), encoding="utf-8")
        both = "code from this machine, last checked 5 minutes ago; notes from this machine, last checked 5 minutes ago"
        self.assertEqual(self.said(), ([f"read: {both}"], *[[f"읽은 원본: {both}"]] * 2))

        (self.top / "code").rename(self.top / "code is away")
        self.addCleanup((self.top / "code is away").rename, self.top / "code")
        there, away = "notes from this machine, last checked 5 minutes ago", "code, last read 5 minutes ago"
        self.assertEqual(self.said(), ([f"read: {there}", f"not read: {away}"], *[[f"읽은 원본: {there}", f"읽지 못한 원본: {away}"]] * 2))

        (self.top / "notes").rename(self.top / "notes are away")
        self.addCleanup((self.top / "notes are away").rename, self.top / "notes")
        away += "; notes, last read 5 minutes ago"
        self.assertEqual(self.said(), ([f"not read: {away}"], *[[f"읽지 못한 원본: {away}"]] * 2))

    def test_check_names_code_that_is_away(self) -> None:
        away = self.top / "code-away"
        (self.top / "code").rename(away)
        self.addCleanup(away.rename, self.top / "code")
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "check.py"), "--kb", str(self.kb)], capture_output=True, text=True, encoding="utf-8")
        said = done.stdout + done.stderr
        self.assertEqual(done.returncode, 1, said)
        self.assertNotIn("Traceback", said)
        self.assertRegex(said, r"FAIL C7_evidence_current source 'code' was not checked \(3 piece")
        self.assertRegex(said, r"WARN source 'code' was not checked: .* 3 piece\(s\) of evidence, 1 passage")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes here")
    def test_a_pipe_in_the_place_of_the_folder_keeps_nobody_waiting(self) -> None:
        """Whoever opens a pipe waits until someone writes into it."""
        (self.top / "notes").rename(self.top / "notes are away")
        self.addCleanup((self.top / "notes are away").rename, self.top / "notes")
        os.mkfifo(self.top / "notes")
        self.addCleanup((self.top / "notes").unlink)
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "query.py"), "refund", "--kb", str(self.kb)], capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("\nnot read: notes, last read ", done.stdout)

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid(), "the rights of a folder keep nobody out here")
    def test_a_folder_that_may_not_be_opened_is_named_with_its_source(self) -> None:
        """Questions are answered from the others; what looks at the sources themselves never says that all is well."""
        (self.top / "notes").chmod(0)
        self.addCleanup((self.top / "notes").chmod, 0o700)
        for script, code, *args in (
            ("query", 0, "refund"), ("answer", 0, "refund"), ("fetch", 1), ("sync", 4, "plan"), ("check", 1), ("update", 4), ("answer", 0, "refund"),
        ):
            with self.subTest(script=script):
                done = subprocess.run([sys.executable, str(ROOT / "scripts" / f"{script}.py"), *args, "--kb", str(self.kb)], capture_output=True, text=True, encoding="utf-8")
                said = done.stdout + done.stderr
                self.assertNotIn("Errno", said)
                self.assertNotIn("Traceback", said)
                self.assertRegex(said, r"notes\b.*this computer does not allow opening its folder")
                self.assertEqual(done.returncode, code, said)

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid(), "the rights of a folder keep nobody out here")
    def test_check_is_red_about_a_closed_folder_without_any_recorded_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            (top / "memo").mkdir()
            (top / "memo" / "a.md").write_text("# Harbour\n\nThe harbour opens at six.\n", encoding="utf-8")

            def run(script: str, *args: str) -> tuple[int, str]:
                done = subprocess.run([sys.executable, str(ROOT / "scripts" / f"{script}.py"), *args, "--kb", str(top / "kb")], capture_output=True, text=True, encoding="utf-8")
                return done.returncode, done.stdout + done.stderr

            for script, *args in (("init", "--pack", "packs/policy-docs", "--name", "memo", "--visibility", "private"), ("add_source", "memo", "../memo", "--kind", "doc"), ("update",)):
                code, said = run(script, *args)
                self.assertEqual(code, 0, said)
            (top / "memo").chmod(0)
            try:
                code, said = run("check")
            finally:
                (top / "memo").chmod(0o700)
            self.assertEqual(code, 1, said)
            self.assertRegex(said, "FAIL C7_evidence_current.*'memo' was not checked: this computer does not allow opening its folder")


if __name__ == "__main__":
    unittest.main()

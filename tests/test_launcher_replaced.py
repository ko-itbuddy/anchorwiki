"""An update replaces gye.cmd while cmd.exe runs it; cmd.exe then reads on at the same byte of the new file."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401
from scripts import gye  # noqa: E402

_ENDS = " & call exit /b %%errorlevel%%"
_CALL = '"%python%" %version% -I -X utf8 "%~dp0gye.py"'
_FALLBACK = "exit /b %errorlevel%"
_BEFORE_CALL_IN_0_10_3 = (1572, 38)  # bytes and lines; published, so it never changes

# Stands for gye.py: replaces the launcher as an update does, then ends with the code asked for.
_PROBE = """import os, shutil, sys
new = os.environ.get("PROBE_NEW")
if new:
    shutil.copyfile(new, os.environ["PROBE_NEW"] + ".copy")
    os.replace(os.environ["PROBE_NEW"] + ".copy", os.environ["PROBE_LAUNCHER"])
print(ascii(sys.argv[2:]))
sys.exit(int(os.environ["PROBE_CODE"]))
"""


def _source() -> str:
    return (ROOT / "scripts" / "gye.cmd").read_text(encoding="utf-8")


class LauncherTextTest(unittest.TestCase):
    def test_no_later_line_is_needed_after_python(self) -> None:
        for text in (_source(), gye._shim_text(True).replace("\r\n", "\n")):
            calls = [line for line in text.splitlines() if line.startswith('"%python%"')]
            self.assertEqual(len(calls), 2)
            for line in calls:
                self.assertTrue(line.endswith(_ENDS), line)

    def test_an_update_from_0_10_3_reads_on_inside_the_new_call_line(self) -> None:
        before = _source().split(_CALL)[0].encode()
        self.assertEqual((len(before), before.count(b"\n")), _BEFORE_CALL_IN_0_10_3,
                         "bytes above the call line moved: a running 0.10.3 launcher would read on in the wrong place")

    def test_the_rest_of_the_line_is_taken_off_only_at_the_end_and_once(self) -> None:
        tail = ["&", "call", "exit", "/b", "%errorlevel%"]
        joined = " " + " ".join(tail)
        for mark in ("--gye-cmd", "--gye-windows-shim"):
            self.assertEqual(gye._from_launcher([mark, "log", 'say "hi', *tail]), (mark, ["log", 'say "hi']))
            self.assertEqual(gye._from_launcher([mark, "log", "abc" + joined]), (mark, ["log", "abc"]))
            self.assertEqual(gye._from_launcher([mark, *tail, *tail]), (mark, tail))
            for own in (["a" + joined + " z"], ["run & call exit now"], ["&", "call"], [*tail, "z"]):
                self.assertEqual(gye._from_launcher([mark, *own]), (mark, own))
        self.assertEqual(gye._from_launcher(["log", *tail]), ("", ["log", *tail]))  # not called by gye.cmd


@unittest.skipUnless(os.name == "nt", "cmd.exe")
class LauncherReplacedWhileRunningTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.top = Path(temporary.name)
        probe = self.top / "probe.py"
        probe.write_text(_PROBE, encoding="utf-8")
        self.launcher = self.top / "gye.cmd"
        own = str(ROOT / "scripts" / "gye.py").replace("%", "%%")
        self.new = gye._shim_text(True).replace(own, str(probe).replace("%", "%%"))
        self.assertIn(str(probe), self.new)

    def launch(self, running: str, replacement: str | None, code: int, *args: str) -> subprocess.CompletedProcess[str]:
        self.launcher.write_bytes(running.encode())
        env = {**os.environ, "PROBE_CODE": str(code), "PROBE_LAUNCHER": str(self.launcher)}
        env.pop("GUNGYE_WIKI_SAY_PYTHON", None)
        env.pop("PROBE_NEW", None)
        if replacement is not None:
            (self.top / "new.cmd").write_bytes(replacement.encode())
            env["PROBE_NEW"] = str(self.top / "new.cmd")
        command = ["cmd", "/d", "/c", str(self.launcher), *args]
        return subprocess.run(command, env=env, cwd=self.top, capture_output=True, text=True)

    def arguments(self, done: subprocess.CompletedProcess[str]) -> list[str]:
        """What the probe got, less the rest of the line, as gye.py takes it off."""
        said = ast.literal_eval(done.stdout.splitlines()[0])
        return gye._from_launcher(["--gye-cmd", *said])[1]

    def old_launcher(self) -> str:
        """The launcher published before: the same bytes up to the call, then two lines."""
        head = self.new[: self.new.index(_ENDS + "\r\n", self.new.index("--gye-windows-shim"))]
        rest = self.new[self.new.index("\r\n\r\n:say_python") :]  # the labels the script calls
        return head + "\r\n" + _FALLBACK + rest

    def test_replaced_by_a_shorter_and_by_a_longer_file(self) -> None:
        # Nothing but "exit /b 5", so that whatever byte is read on at shows.
        line = "exit /b 5\r\n"
        shorter, longer = line * ((len(self.new) - 100) // len(line)), line * 2000
        self.assertLess(len(shorter), len(self.new))
        for replacement in (shorter, longer):
            for code in (0, 7):
                with self.subTest(length=len(replacement), code=code):
                    done = self.launch(self.new, replacement, code, "self", "update")
                    self.assertEqual((done.returncode, done.stderr), (code, ""))
                    self.assertEqual(self.arguments(done), ["self", "update"])
                    self.assertEqual(self.launcher.read_bytes(), replacement.encode())

    def test_the_launcher_of_0_10_3_replaced_by_this_one(self) -> None:
        for code in (0, 7):
            with self.subTest(code=code):
                done = self.launch(self.old_launcher(), self.new, code, "self", "update")
                self.assertEqual((done.returncode, done.stderr), (code, ""))
                self.assertEqual(self.launcher.read_bytes(), self.new.encode())

    def test_quotes_and_special_characters_do_as_0_10_3_did_or_better(self) -> None:
        marker = self.top / "ran"
        cases = [
            ['say "hi'], ['5" screen', "y"], ["a & b"], ["a&b"], ["a|b"], ["a^b"], ["a^"], ["100%"], ["%PATH%"], ["hi!"],
            ['5" & | ^ % !'], ['x "y" & z'], ["a&echo.>ran"], ['q" & echo.>ran & "'], ['q" & echo.>ran'], ['"&echo.>ran'],
            ['one"', "& echo.>ran"], ['two""', "& echo.>ran"],
        ]
        for args in cases:
            for code in (0, 7):
                with self.subTest(args=args, code=code):
                    seen = []
                    for running in (self.old_launcher(), self.new):
                        marker.unlink(missing_ok=True)
                        done = self.launch(running, None, code, *args)
                        said = self.arguments(done) if done.stdout.startswith("[") else None
                        seen.append((done.returncode, said, marker.exists()))
                    (old_code, old_said, old_ran), (new_code, new_said, new_ran) = seen
                    self.assertTrue(old_ran or not new_ran, f"an argument now runs as a command: {seen}")
                    if old_said == args:
                        self.assertEqual((new_code, new_said), (code, args), seen)
                    elif old_code == code:
                        self.assertEqual(new_code, code, seen)


if __name__ == "__main__":
    unittest.main()

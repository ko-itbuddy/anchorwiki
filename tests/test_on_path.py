"""No program is started from the folder that the user has open: it may be a stranger's.

The programs planted here only write a marker file. A control shows that the trap works: a plain shell falls into it.
"""

from __future__ import annotations

import ast
import ntpath
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.system import on_path as module  # noqa: E402
from kagkit.adapters.system.on_path import FULL_FOLDERS, leave_out_the_open_folder, on_path  # noqa: E402
from kagkit.adapters.program import shim_is_safe  # noqa: E402
from scripts import anc  # noqa: E402

WINDOWS = os.name == "nt"
PLANTED = ("uv.bat", "py.bat", "python.bat", "git.bat", "npm.cmd") if WINDOWS else ("uv", "python3", "python", "git", "npm")
_STARTS = ("run", "Popen", "call", "check_call", "check_output", "getoutput", "getstatusoutput")


class OpenFolderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.trap, self.marker = self.top / "a stranger's", self.top / "marker"
        for folder in (self.trap, self.trap / "bin"):
            folder.mkdir()
            for name in PLANTED:
                self.program(folder / name, f'@echo x> "{self.marker}"\r\n' if WINDOWS else f"#!/bin/sh\ntouch '{self.marker}'\n")
        # Entries that lead into the open folder, before the real ones.
        self.path = os.pathsep.join(["", ".", "bin", os.environ["PATH"]])

    @staticmethod
    def program(file: Path, text: str) -> None:
        file.write_text(text, encoding="utf-8", newline="")
        file.chmod(0o755)

    def start(self, line: list[str]) -> subprocess.CompletedProcess[bytes]:
        env = {k: v for k, v in os.environ.items() if k.lower() not in ("path", "nodefaultcurrentdirectoryinexepath")}
        return subprocess.run(line, cwd=self.trap, env={**env, "PATH": self.path}, stdin=subprocess.DEVNULL, capture_output=True)

    def test_the_command_in_a_folder_with_planted_programs(self) -> None:
        shell = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c"] if WINDOWS else ["/bin/sh", "-c"]
        self.start([*shell, "uv"])
        self.assertTrue(self.marker.exists(), "the trap does not work, so the rest would show nothing")
        shim = self.top / ("anc.cmd" if WINDOWS else "anc")
        self.program(shim, anc._shim_text(WINDOWS))
        self.assertTrue(shim_is_safe(shim))
        starter = [str(ROOT / "scripts" / "anc.cmd")] if WINDOWS else ["/bin/sh", str(ROOT / "scripts" / "anc")]
        for name, line in (("starter", starter), ("shim", [str(shim)])):
            with self.subTest(name):
                self.marker.unlink(missing_ok=True)
                done = self.start([*line, "--version"])
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn(b"AnchorWiki ", done.stdout)
                self.assertFalse(self.marker.exists())

    def test_only_full_folders_of_path_are_looked_at(self) -> None:
        real = self.top / "real"
        real.mkdir()
        file = real / ("npm.cmd" if WINDOWS else "npm")
        self.program(file, "")
        if WINDOWS:
            (real / "npm").write_text("for a POSIX shell", encoding="utf-8")  # as npm itself lays it there
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.trap)
        relative = os.pathsep.join(["", ".", "bin"])
        with mock.patch.dict(os.environ, PATH=relative):
            self.assertEqual([on_path(name.partition(".")[0]) for name in PLANTED], [None] * len(PLANTED))
        with mock.patch.dict(os.environ, PATH=f"{relative}{os.pathsep}{real}"):
            found = on_path("npm")
            assert found is not None
            self.assertTrue(os.path.samefile(found, file), found)
            self.assertEqual(on_path(found), found)
            for name in (os.path.join("bin", "npm"), os.path.join(".", "npm"), str(real / "gone")):
                self.assertIsNone(on_path(name), name)
            leave_out_the_open_folder()  # what a program that we start gets
            self.assertEqual(os.environ["PATH"], str(real))
        os.chdir(self.top)  # Windows removes no folder that is open

    def test_the_path_that_programs_on_windows_get(self) -> None:
        """Read with the rules of Windows on every system."""
        for given, left in ((r'"C:\Program Files\nodejs";;.;bin;\tools;D:here;C:\real', r"C:\Program Files\nodejs;C:\real"), (".;bin", r"C:\Windows\System32"), ("", r"C:\Windows\System32")):
            with self.subTest(given=given):
                windows = SimpleNamespace(name="nt", path=ntpath, pathsep=";", defpath=ntpath.defpath, environ={"PATH": given, "SystemRoot": r"C:\Windows"})
                with mock.patch.object(module, "os", windows):
                    leave_out_the_open_folder()
                self.assertEqual(windows.environ["PATH"], left)

    @unittest.skipIf(WINDOWS, "Windows has its own starter")
    def test_every_shell_leaves_the_same_folders(self) -> None:
        for shell in filter(None, map(on_path, ("sh", "bash", "dash", "zsh", "ksh"))):
            for given, left in ((":.:bin:..:*:/a b:/usr/bin:", "/a b:/usr/bin"), (".", "/usr/bin:/bin"), ("", "/usr/bin:/bin"), ("/usr/bin", "/usr/bin"), ("/*:./x", "/*")):
                with self.subTest(shell=shell, given=given):
                    done = subprocess.run([shell, *(["-f"] if shell.endswith("zsh") else []), "-c", f'{FULL_FOLDERS}echo "$PATH"'], cwd=self.trap, env={"PATH": given}, capture_output=True, text=True)
                    self.assertEqual((done.stdout, done.stderr), (left + "\n", ""))

    @unittest.skipIf(WINDOWS, "Windows knows no such mark")
    def test_a_file_that_cannot_be_started_is_no_program(self) -> None:
        (self.top / "npm").write_text("", encoding="utf-8")
        with mock.patch.dict(os.environ, PATH=str(self.top)):
            self.assertIsNone(on_path("npm"))

    def test_annex_filter_is_disabled_in_git_commands(self) -> None:
        from kagkit.adapters.vcs import git_env, trust

        repo, wt, ran = self.top / "annex-repo", self.top / "annex-wt", self.top / "annex-ran"
        repo.mkdir()
        git = on_path("git")
        assert git is not None
        for args in (
            ("init", "-q", "-b", "main"),
            ("config", "user.name", "t"),
            ("config", "user.email", "t@example.invalid"),
            ("config", "filter.annex.process", f"touch '{ran}'"),
            ("config", "filter.annex.smudge", f"touch '{ran}'"),
            ("config", "filter.annex.clean", f"touch '{ran}'"),
            ("config", "filter.annex.required", "true"),
        ):
            subprocess.run([git, "-C", str(repo), *args], check=True)
        (repo / ".gitattributes").write_text("* filter=annex\n", encoding="utf-8")
        (repo / "a.bin").write_text("ptr\n", encoding="utf-8")
        quiet = ("-c", "filter.annex.process=", "-c", "filter.annex.clean=", "-c", "filter.annex.smudge=", "-c", "filter.annex.required=false")
        subprocess.run([git, "-C", str(repo), *quiet, "add", "."], check=True)
        subprocess.run([git, "-C", str(repo), *quiet, "commit", "-qm", "init"], check=True)
        with mock.patch.dict(os.environ, {"KAG_CONFIG_DIR": str(self.top / "cfg")}):
            q = git_env.question_about(repo)
            assert q is not None
            trust.remember(q.folder, q.facts)
            done = git_env.run_git(repo, ["worktree", "add", "--quiet", "--detach", str(wt), "HEAD"], text=True, encoding="utf-8")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertFalse(ran.exists())
            self.assertTrue((wt / ".git").is_file() and not (wt / ".git").is_symlink())

    @unittest.skipIf(WINDOWS, "POSIX PATH separator test")
    def test_colon_in_home_or_shim_dir_is_never_added_to_path(self) -> None:
        evil_home = self.top / "a:.:b"
        (evil_home / ".local" / "bin").mkdir(parents=True)
        evil_shim = evil_home / ".local" / "bin" / "anc"
        self.program(evil_shim, anc._shim_text(False))
        for name, line in (("starter", ["/bin/sh", str(ROOT / "scripts" / "anc")]), ("shim", [str(evil_shim)])):
            with self.subTest(name):
                self.marker.unlink(missing_ok=True)
                env = {k: v for k, v in os.environ.items() if k not in ("HOME", "PATH")}
                env.update(HOME=str(evil_home), PATH=self.path)
                done = subprocess.run([*line, "--version"], cwd=self.trap, env=env, stdin=subprocess.DEVNULL, capture_output=True)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertFalse(self.marker.exists())
        check = subprocess.run(
            ["/bin/sh", "-c", f'{anc._USER_BINS}echo "$PATH"', str(evil_shim)],
            cwd=self.trap, env={"HOME": str(evil_home), "PATH": "/usr/bin:/bin"}, stdin=subprocess.DEVNULL, capture_output=True, text=True,
        )
        self.assertEqual((check.returncode, check.stdout), (0, "/usr/bin:/bin\n"))


class RuleTest(unittest.TestCase):
    """What the program starts is this Python or was found by `on_path`."""

    def broken(self, text: str) -> list[int]:
        """The lines that find or start a program in another way."""
        lines = []
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Attribute) and ast.unparse(node) == "shutil.which":
                lines.append(node.lineno)
            if isinstance(node, ast.ImportFrom) and node.module == "shutil" and any(a.name in ("which", "*") for a in node.names):
                lines.append(node.lineno)
            if isinstance(node, ast.Import) and any(a.name == "shutil" and a.asname for a in node.names):
                lines.append(node.lineno)
            if isinstance(node, ast.Call) and ast.unparse(node.func) in [f"subprocess.{name}" for name in _STARTS]:
                given = [*node.args[:1], *(k.value for k in node.keywords if k.arg == "args")]
                first = given[0].elts[0] if given and isinstance(given[0], (ast.List, ast.Tuple)) and given[0].elts else given[0] if given else None
                if first is None or any(isinstance(part, ast.Constant) and isinstance(part.value, str) for part in ast.walk(first)):
                    lines.append(node.lineno)
                if any(k.arg == "shell" for k in node.keywords):
                    lines.append(node.lineno)
        return lines

    def test_nothing_is_found_or_started_in_another_way(self) -> None:
        for path in [p for top in ("kagkit", "scripts") for p in (ROOT / top).rglob("*.py")]:
            self.assertEqual(self.broken(path.read_text(encoding="utf-8")), [], path.relative_to(ROOT).as_posix())

    def test_the_rule_sees_what_it_is_for(self) -> None:
        for text in ("shutil.which('uv')", "from shutil import which", "import shutil as s", "subprocess.run(['uv', 'run'])", "subprocess.Popen('uv')",
                     "subprocess.run(args=['uv'])", "subprocess.run([found or 'uv'])", "subprocess.run(command, shell=True)"):
            self.assertTrue(self.broken(text), text)
        for text in ("subprocess.run([sys.executable, 'x.py'])", "subprocess.run([uv, 'run'])", "subprocess.run(command, cwd='x')", "shutil.rmtree('x')"):
            self.assertEqual(self.broken(text), [], text)

    def test_both_starters_for_sh_take_the_same_folders(self) -> None:
        self.assertIn(FULL_FOLDERS, (ROOT / "scripts" / "anc").read_text(encoding="utf-8"))


class HelpInAnyCodePageTest(unittest.TestCase):
    def test_a_pipe_with_the_korean_code_page_gets_the_whole_help(self) -> None:
        import io

        raw = io.BytesIO()
        with mock.patch.object(sys, "stdout", io.TextIOWrapper(raw, encoding="cp949")):
            self.assertEqual(anc.main(["--help"]), 0)
            sys.stdout.flush()
            said = raw.getvalue().decode("utf-8")
        self.assertIn("scripts: ", said)


if __name__ == "__main__":
    unittest.main()

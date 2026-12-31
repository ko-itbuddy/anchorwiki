"""A Java or Node that is too old for a server is named, with the version that is needed, before anything is downloaded."""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.lsp import catalog, runtimes  # noqa: E402
from gungye_wiki.adapters.lsp.catalog import Ready, load_catalog  # noqa: E402
from gungye_wiki.adapters.lsp.installer import Installer  # noqa: E402
from gungye_wiki.adapters.lsp.pool import LocalServers  # noqa: E402
from gungye_wiki.ports.lsp import ServerFailed  # noqa: E402
from gungye_wiki.adapters.lsp.runtimes import lowest, unmet  # noqa: E402
from scripts import doctor, lsp  # noqa: E402

JAVA_17 = 'openjdk version "17.0.2" 2022-01-18'


class OldRuntimesTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        env = mock.patch.dict(os.environ, {"PATH": str(self.home), "GUNGYE_WIKI_HOME": str(self.home / "share")})
        env.start()
        self.addCleanup(env.stop)

    def program(self, name: str, says: str, code: int = 0) -> None:
        """A program that names its version on the error channel, as `java -version` does."""
        if os.name == "nt":
            (self.home / f"{name}.cmd").write_text(f"@echo {says} 1>&2\n@exit /b {code}\n")
            return
        (self.home / name).write_text(f"#!/bin/sh\necho '{says}' >&2\nexit {code}\n")
        (self.home / name).chmod(0o755)

    def run_lsp(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return lsp.main(list(args)), out.getvalue()

    def test_install_and_doctor_say_found_needed_and_what_to_do(self) -> None:
        self.program("java", JAVA_17)
        self.program("node", "v12.22.0")
        self.program("php", "PHP 8.1.7 (cli)")
        for name, needed, found in (("java", "Java 21", "17.0.2"), ("spring", "Java 25", "17.0.2"), ("python", "Node 14.0.0", "12.22.0"), ("php", "PHP 8.2", "8.1.7")):
            with self.subTest(name), mock.patch.object(Installer, "home", return_value=None):
                for args, code in ((("install", name), 3), (("install", name, "--yes"), 1)):
                    with mock.patch.object(Installer, "_fetch") as fetched:
                        done, shown = self.run_lsp(*args)
                    self.assertEqual(done, code)
                    self.said(shown, needed, found)
                    fetched.assert_not_called()
            with self.subTest(name), mock.patch.object(Installer, "home", return_value=self.home):
                done, shown = self.run_lsp("doctor", name)
                self.assertEqual(done, 1)
                self.said(shown, needed, found)

    def test_the_doctor_of_all_says_what_helps(self) -> None:
        java = load_catalog()["java"]
        failed = mock.patch.object(lsp, "_examine", return_value=(False, "FAIL java: said"))
        there = mock.patch.object(lsp, "_servers", return_value=[{"name": "java", "installed": "1"}])
        for says, do in ((None, "install java and put it on PATH"), (JAVA_17, "install a newer Java, put it first on PATH and try again"),
                         (f'openjdk version "{java.java}.0.1"', "install NAME --yes")):
            if says:
                self.program("java", says)
            with self.subTest(says=says), failed, there:
                found = [one for one in doctor.Doctor().servers() if one.state == doctor.WRONG]
                self.assertEqual([one.do[-len(do):] for one in found], [do])

    def said(self, shown: str, needed: str, found: str) -> None:
        self.assertIn(f"needs {needed} or newer, but {self.home}", shown)
        self.assertIn(f"is {found}: install a newer {needed.split()[0]}, put it first on PATH", shown)

    def test_a_missing_extension_of_php_is_named(self) -> None:
        php = load_catalog()["php"]
        said = {"--version": "PHP 8.4.1 (cli)", "-m": "[PHP Modules]\nCore\nmbstring\ntokenizer\n"}
        with mock.patch.object(runtimes, "on_path", lambda name: f"/bin/{name}"), mock.patch.object(catalog, "on_path", lambda name: name), \
             mock.patch.object(runtimes.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, said[command[1]], "")):
            self.assertIn("needs the PHP extension posix, which /bin/php does not have", unmet(php))
            said["-m"] += "posix\n"
            self.assertEqual(unmet(php), "")

    def test_what_is_new_enough_or_names_no_version_is_no_problem(self) -> None:
        java = load_catalog()["java"]
        for says, code, wrong in (
            ('openjdk version "21" 2023-09-19', 0, ""), ('openjdk version "21-ea" 2023-09-19', 0, ""), ("some Java", 0, ""),
            ('java version "1.8.0_392"', 0, "is 8.0.392"), ("Unable to locate a Java Runtime.", 1, "does not start"),
        ):
            with self.subTest(says):
                self.program("java", says, code)
                self.assertIn(wrong, unmet(java))
                self.assertEqual(bool(wrong), bool(unmet(java)))

    def test_a_server_that_stops_at_once_is_told_with_what_it_needs(self) -> None:
        self.program("java", JAVA_17)
        servers = LocalServers()
        self.addCleanup(servers.close)
        with mock.patch("gungye_wiki.adapters.lsp.pool.find", side_effect=ServerFailed("stopped by itself")):
            servers.open("s", "java", {"A.java": "class A {}\n"})
        self.assertEqual(servers.uses()[0].reason, "stopped by itself")  # it never came as far as being started
        found = Ready(load_catalog()["java"], ("java",), "1", str(self.home))
        with mock.patch("gungye_wiki.adapters.lsp.pool.find", return_value=found), \
                mock.patch.object(LocalServers, "_start", side_effect=ServerFailed("stopped by itself")):
            servers.open("t", "java", {"A.java": "class A {}\n"})
        self.assertIn("needs Java 21 or newer", servers.uses()[-1].reason)

    def test_the_oldest_version_of_a_range(self) -> None:
        for wanted, oldest in (
            ("^22.22.3 || ^24.15.0 || >=26.0.0", (22, 22, 3)), ("20 || >=22", (20,)), (">= 12", (12,)), ("*", ()),
            (">=9.3.0 || >=8.10.0 <9.0.0", (8, 10, 0)), ("<=0.11.8 || >0.11.10", ()),
        ):
            with self.subTest(wanted):
                self.assertEqual(lowest(wanted), oldest)


if __name__ == "__main__":
    unittest.main()

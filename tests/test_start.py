"""The program starts from any folder, with uv or without, and writes nothing into its own folder."""

from __future__ import annotations

import os
import shutil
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
from gungye_wiki.adapters import parser_packages  # noqa: E402

BROKEN = "#!/bin/sh\necho 'failed to open the cache' >&2\nexit 2\n"
OLD = """#!/bin/sh
case "$*" in (*print*) echo "Python 3.9.6";; (*version_info*) exit 1;; (*) echo Traceback >&2; exit 1;; esac
"""
SAID = "Gungye Wiki needs Python 3.11 or newer, or uv (https://docs.astral.sh/uv/). Found: "
THIS = "#!/bin/sh\nexec '{}' \"$@\"\n".format(sys.executable)


class ConsoleScriptTest(unittest.TestCase):
    def test_console_script_passes_arguments_and_exit_code_to_the_launcher(self) -> None:
        from gungye_wiki import cli

        with mock.patch.object(sys, "argv", ["gye", "check", "--offline", "--kb", "wiki with spaces"]):
            with mock.patch.object(cli, "_start", return_value=4) as start:
                self.assertEqual(cli.main(), 4)
        start.assert_called_once_with(["check", "--offline", "--kb", "wiki with spaces"])


@unittest.skipIf(os.name == "nt", "the starter for sh")
class StartTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.copy = cls.top / "a plugin"  # with a space in its path
        for name in ("scripts", "gungye_wiki", "packs", "examples", "agent-src"):
            shutil.copytree(ROOT / name, cls.copy / name, ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("pyproject.toml", "uv.lock"):
            shutil.copy(ROOT / name, cls.copy / name)
        cls.before = cls.files()
        folders = [cls.copy, *(p for p in cls.copy.rglob("*") if p.is_dir())]
        for folder in folders:
            folder.chmod(0o555)
        cls.addClassCleanup(lambda: [folder.chmod(0o755) for folder in folders])
        (cls.top / "empty").mkdir()

    @classmethod
    def files(cls) -> list[str]:
        return sorted(str(p) for p in cls.copy.rglob("*"))

    def programs(self, **texts: str) -> str:
        """A PATH with these programs only."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=self.top)))
        for name, text in texts.items():
            (folder / name).write_text(text, encoding="utf-8")
            (folder / name).chmod(0o755)
        (folder / "git").symlink_to(shutil.which("git") or "/usr/bin/git")
        return str(folder)

    def gye(self, *args: str, path: str) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": path,
            "HOME": str(self.top / "home"),
            "GUNGYE_WIKI_HOME": str(self.top / "gungye-wiki"),
            "GUNGYE_WIKI_CACHE_DIR": str(self.top / "cache"),
            "GUNGYE_WIKI_CONFIG_DIR": str(self.top / "settings"),
        }
        return subprocess.run(["/bin/sh", str(self.copy / "scripts" / "gye"), *args], cwd=self.top / "empty", env=env, capture_output=True, text=True)

    def test_without_uv_and_with_one_that_cannot_run(self) -> None:
        for name, path in (("no uv", self.programs(python3=THIS)), ("closed cache", self.programs(uv=BROKEN, python3=THIS)),
                           ("a newer one beside", self.programs(python3=OLD, **{"python3.12": THIS}))):
            with self.subTest(name):
                done = self.gye("--version", path=path)
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                self.assertIn("Gungye Wiki ", done.stdout)

    def test_the_python_of_uv_is_taken_first(self) -> None:
        uv = f"#!/bin/sh\n[ \"$1 $2\" = 'python find' ] && echo '{sys.executable}'\n"
        self.assertEqual(self.gye("--version", path=self.programs(uv=uv, python3=OLD)).returncode, 0)

    def test_an_older_python_gets_one_sentence(self) -> None:
        for name, path, found in (("old", self.programs(python3=OLD), "Python 3.9.6."), ("old, closed cache", self.programs(uv=BROKEN, python3=OLD), "Python 3.9.6."),
                                  ("none", self.programs(), "no Python.")):
            with self.subTest(name):
                done = self.gye("ask", "a", path=path)
                self.assertEqual((done.returncode, done.stdout, done.stderr), (1, "", SAID + found + "\n"))

    def test_the_same_when_it_starts_the_program_itself(self) -> None:
        system = "/usr/bin/python3"
        if not Path(system).exists() or subprocess.run([system, "-c", "import sys; sys.exit(sys.version_info >= (3, 11))"], check=False).returncode:
            self.skipTest("no older Python here")
        for args in (["ask", "a"], ["map"], ["install", "java"], ["doctor", "java"], ["query", "a"]):
            with self.subTest(args):
                done = subprocess.run([system, "-I", str(self.copy / "scripts" / "gye.py"), *args], env={"GUNGYE_WIKI_CACHE_DIR": str(self.top / "cache")}, capture_output=True, text=True)
                self.assertEqual((done.returncode, done.stdout, len(done.stderr.splitlines())), (1, "", 1))
                self.assertTrue(done.stderr.startswith(SAID))

    def test_a_copy_that_cannot_be_written_answers_and_stays_as_it_is(self) -> None:
        path = self.programs(python3=THIS)
        library = shutil.copytree(ROOT / "examples" / "town-library", self.top / "library", ignore=shutil.ignore_patterns(".state", "kb.db*"))  # the KB of a user
        done = self.gye("ask", "opening hours", "--kb", str(library / "kb"), path=path)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout)
        for verb in ("query", "check", "peers", "record", "review", "update", "delete", "connect"):
            with self.subTest(verb):
                self.assertEqual(self.gye(verb, "--help", path=path).returncode, 0)
        self.assertEqual(self.files(), self.before)
        self.assertEqual(list((self.top / "empty").iterdir()), [])
        self.assertTrue((self.top / "cache" / "pycache").is_dir())

    def test_only_the_commands_that_need_the_parsers_ask_for_them(self) -> None:
        path = self.programs(python3=THIS)
        for verb in ("map", "ddl"):
            done = self.gye(verb, "--kb", "x", path=path)
            self.assertEqual((done.returncode, done.stderr), (3, f"{verb} needs the parser packages (5.0 MB from pypi.org, pinned in uv.lock). Run: sh '{self.copy}/scripts/gye' install parsers --yes\n"))
            self.assertEqual(self.gye(verb, "--help", path=path).returncode, 0)
        self.assertEqual(self.gye("install", "parsers", path=path).returncode, 1)  # it is uv that fetches them
        done = self.gye("install", "parsers", path=self.programs(python3=THIS, uv=BROKEN))
        self.assertEqual(done.returncode, 3)
        self.assertIn(str(self.top / "cache"), done.stdout)
        self.assertEqual(self.files(), self.before)


class ParserPackagesTest(unittest.TestCase):
    def test_only_a_wheel_can_use_installed_extras(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            site = base / "target"
            metadata = site / "gungye_wiki-0.10.0.dist-info"
            metadata.mkdir(parents=True)
            (metadata / "WHEEL").touch()
            (metadata / "METADATA").touch()
            names = parser_packages.PLAIN + parser_packages._FOR_CODE
            with (
                mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(base / "cache"), GUNGYE_WIKI_HOME=str(base / "home")),
                mock.patch("importlib.util.find_spec", return_value=object()) as find_spec,
            ):
                for root in (site, base / "copy", site / "plugin"):
                    with self.subTest(root=root):
                        root.mkdir(exist_ok=True)
                        (root / "uv.lock").write_text("one", encoding="utf-8")
                        expected = root == site
                        self.assertEqual(parser_packages.missing(root, "the map") == "", expected)
                        self.assertEqual(parser_packages._are_there(root, names), expected)
                        command, env = parser_packages.start(root, "", "x.py")
                        if expected:
                            self.assertEqual(command, [
                                sys.executable, *(["-I"] if sys.flags.isolated else []),
                                *(["-X", "utf8"] if sys.flags.utf8_mode else []),
                                "-X", f"pycache_prefix={base / 'cache' / 'pycache'}", "x.py",
                            ])
                            self.assertEqual(env, dict(os.environ))
                        else:
                            place = parser_packages.environment(root)
                            assert place is not None
                            self.assertTrue(Path(command[0]).is_relative_to(place))
                find_spec.side_effect = lambda name: None if name == "tree_sitter_php" else object()
                self.assertIn("needs the parser packages", parser_packages.missing(site, "the map"))
                self.assertFalse(parser_packages._are_there(site, names))

    def test_a_wheel_uses_only_the_extra_needed_by_the_command(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / ".local/lib/python3.12/site-packages"
            metadata = root / "gungye_wiki-0.10.0.dist-info"
            metadata.mkdir(parents=True)
            (metadata / "WHEEL").touch()
            (metadata / "METADATA").touch()
            (root / "uv.lock").write_text("one", encoding="utf-8")
            with mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(base / "cache"), GUNGYE_WIKI_HOME=str(base / "home")):
                place = parser_packages.environment(root)
                assert place is not None
                for extra, packages in (("map", parser_packages._FOR_MAP), ("ddl", ("sqlglot",))):
                    installed = set(parser_packages.PLAIN + packages)
                    with mock.patch("importlib.util.find_spec", side_effect=lambda name: object() if name in installed else None):
                        for command in ("map", "ddl", "update", "the map"):
                            with self.subTest(extra=extra, command=command):
                                note = parser_packages.missing(root, command)
                                args, _ = parser_packages.start(root, "", f"{command}.py")
                                if command == extra:
                                    self.assertEqual(note, "")
                                    self.assertEqual(args[0], sys.executable)
                                else:
                                    self.assertIn("needs the parser packages", note)
                                    self.assertTrue(Path(args[0]).is_relative_to(place))

    def test_a_clone_keeps_its_own_and_another_copy_has_them_in_the_cache(self) -> None:
        with tempfile.TemporaryDirectory() as name, mock.patch.dict(
            os.environ, GUNGYE_WIKI_CACHE_DIR=str(Path(name) / "cache"), GUNGYE_WIKI_HOME=str(Path(name) / "gungye-wiki")
        ):
            root = Path(name) / "program"
            root.mkdir()
            (root / "uv.lock").write_text("one", encoding="utf-8")
            place = parser_packages.environment(root)
            assert place is not None
            self.assertTrue(place.is_relative_to(Path(name) / "cache"))
            command, env = parser_packages.fetch(root, "uv")
            self.assertEqual((command[:4], env["UV_PROJECT_ENVIRONMENT"]), (["uv", "sync", "--project", str(root)], str(place)))
            self.assertIn("--frozen", command)
            self.assertIn("install parsers --yes", parser_packages.missing(root, "map"))
            place.mkdir(parents=True)
            self.assertTrue(parser_packages.missing(root, "map"))  # half fetched
            parser_packages.fetched(root)
            self.assertEqual(parser_packages.missing(root, "map"), "")
            (root / "uv.lock").write_text("two", encoding="utf-8")
            self.assertNotEqual(parser_packages.environment(root), place)
            (root / ".git").mkdir()
            self.assertIsNone(parser_packages.environment(root))
            command, env = parser_packages.start(root, "uv", "x.py")
            self.assertEqual(command, ["uv", "run", "--project", str(root), "--extra", "map", "--extra", "ddl", "x.py"])
            self.assertEqual(env, dict(os.environ))

    def test_a_python_without_a_package_of_every_command_uses_the_fetched_ones(self) -> None:
        with tempfile.TemporaryDirectory() as name, mock.patch.dict(
            os.environ, GUNGYE_WIKI_CACHE_DIR=str(Path(name) / "cache"), GUNGYE_WIKI_HOME=str(Path(name) / "gungye-wiki")
        ):
            root = Path(name)
            (root / "uv.lock").write_text("one", encoding="utf-8")
            with mock.patch("importlib.util.find_spec", return_value=None):
                self.assertIsNone(parser_packages.start_plain(root, "uv", "x.py"))  # nothing is fetched in passing
                place = parser_packages.environment(root)
                assert place is not None
                place.mkdir(parents=True)
                parser_packages.fetched(root)
                command, _ = parser_packages.start_plain(root, "", "x.py") or ([""], {})
                self.assertTrue(Path(command[0]).is_relative_to(place))
                (root / ".git").mkdir()
                self.assertEqual((parser_packages.start_plain(root, "uv", "x.py") or [()])[0], ["uv", "run", "--project", str(root), "x.py"])
                for name_of in parser_packages.PLAIN:  # one that is there does not stand for the other
                    with self.subTest(only=name_of), mock.patch("importlib.util.find_spec", side_effect=lambda asked, only=name_of: asked == only or None):
                        self.assertIsNotNone(parser_packages.start_plain(root, "uv", "x.py"))
            self.assertIsNone(parser_packages.start_plain(root, "uv", "x.py"))

    def test_runtime_vs_parser_wording_and_sibling_venv_reuse(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            base = Path(name)
            cache = base / "cache"
            home = base / "home"
            plugin = base / "plugin"
            plugin.mkdir()
            (plugin / "uv.lock").write_text("lock-a", encoding="utf-8")
            env = {"GUNGYE_WIKI_CACHE_DIR": str(cache), "GUNGYE_WIKI_HOME": str(home)}
            with mock.patch.dict(os.environ, env):
                self.assertIn("runtime packages (peewee, pydantic, pyyaml)", parser_packages.missing(plugin, "log"))
                self.assertIn("parser packages", parser_packages.missing(plugin, "map"))

                # Matching standalone installation .venv is reused without cache marker.
                sibling = home / "program" / "versions" / "1.0.0"
                site = sibling / ".venv" / ("Lib" if os.name == "nt" else "lib/python3.11") / "site-packages"
                exe = sibling / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
                site.mkdir(parents=True)
                exe.parent.mkdir(parents=True, exist_ok=True)
                exe.write_text("", encoding="utf-8")
                (sibling / "uv.lock").write_text("lock-a", encoding="utf-8")
                for pkg in parser_packages.PLAIN:
                    (site / pkg).mkdir()
                self.assertEqual(parser_packages.missing(plugin, "log"), "")
                self.assertIn("parser packages", parser_packages.missing(plugin, "map"))
                with mock.patch("importlib.util.find_spec", return_value=None):
                    cmd, _ = parser_packages.start_plain(plugin, "", "x.py") or ([""], {})
                    self.assertEqual(Path(cmd[0]), exe)

                # Mismatched uv.lock is ignored.
                (sibling / "uv.lock").write_text("lock-b", encoding="utf-8")
                self.assertIn("runtime packages", parser_packages.missing(plugin, "log"))

    def test_help_works_without_packages_and_missing_packages_exit_three(self) -> None:
        from scripts._python import stop_if_too_old

        with mock.patch("scripts._python.find_spec", return_value=None):
            with mock.patch.object(sys, "argv", ["sample.py", "--help"]):
                with self.assertRaises(SystemExit) as cm:
                    stop_if_too_old("sample", packages=True)
                self.assertEqual(cm.exception.code, 0)
            with mock.patch.object(sys, "argv", ["sample.py", "run"]), \
                 mock.patch("scripts._python.packages_missing", return_value="missing runtime packages"):
                with self.assertRaises(SystemExit) as cm:
                    stop_if_too_old("sample", packages=True)
                self.assertEqual(cm.exception.code, 3)

    def test_windows_installer_script_present_and_verifies_checksum(self) -> None:
        script = (ROOT / "install.ps1").read_text(encoding="utf-8")
        for marker in ("SHA256SUMS", 'hashlib.file_digest(stream, "sha256")', "tarfile.open", "gye.cmd"):
            self.assertIn(marker, script)

    def test_environment_ignores_only_gungye_wiki_version_in_uv_lock(self) -> None:
        def make_lock(app_version: str, peewee_version: str, peewee_hash: str) -> str:
            return (
                "version = 1\n"
                "revision = 1\n"
                'requires-python = ">=3.11"\n\n'
                "[[package]]\n"
                'name = "gungye-wiki"\n'
                f'version = "{app_version}"\n'
                'source = { virtual = "." }\n'
                'dependencies = [{ name = "peewee" }]\n\n'
                "[[package]]\n"
                'name = "peewee"\n'
                f'version = "{peewee_version}"\n'
                'source = { registry = "https://pypi.org/simple" }\n'
                f'sdist = {{ hash = "sha256:{peewee_hash}" }}\n'
            )

        with tempfile.TemporaryDirectory() as name:
            base = Path(name)
            env = {"GUNGYE_WIKI_CACHE_DIR": str(base / "cache"), "GUNGYE_WIKI_HOME": str(base / "home")}
            prog = base / "plugin"
            prog.mkdir()
            with mock.patch.dict(os.environ, env):
                (prog / "uv.lock").write_text(make_lock("0.8.3", "4.5.4", "aaa"), encoding="utf-8")
                first = parser_packages.environment(prog)
                sibling = base / "home" / "program" / "versions" / "0.8.3"
                site = sibling / ".venv" / ("Lib" if os.name == "nt" else "lib/python3.11") / "site-packages"
                exe = sibling / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
                site.mkdir(parents=True)
                exe.parent.mkdir(parents=True, exist_ok=True)
                exe.write_text("", encoding="utf-8")
                (sibling / "uv.lock").write_text(make_lock("0.8.3", "4.5.4", "aaa"), encoding="utf-8")
                for pkg in parser_packages.PLAIN:
                    (site / pkg).mkdir()

                # Gungye Wiki version bump alone keeps the same cache folder and reuses standalone .venv.
                (prog / "uv.lock").write_text(make_lock("0.9.0", "4.5.4", "aaa"), encoding="utf-8")
                self.assertEqual(parser_packages.environment(prog), first)
                self.assertEqual(parser_packages.missing(prog, "log"), "")

                # Dependency version or hash change picks a new cache folder and rejects old .venv.
                (prog / "uv.lock").write_text(make_lock("0.9.0", "4.5.5", "aaa"), encoding="utf-8")
                self.assertNotEqual(parser_packages.environment(prog), first)
                self.assertIn("runtime packages", parser_packages.missing(prog, "log"))

                (prog / "uv.lock").write_text(make_lock("0.9.0", "4.5.4", "bbb"), encoding="utf-8")
                self.assertNotEqual(parser_packages.environment(prog), first)
                self.assertIn("runtime packages", parser_packages.missing(prog, "log"))


if __name__ == "__main__":
    unittest.main()

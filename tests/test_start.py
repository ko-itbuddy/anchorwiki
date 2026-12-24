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
from kagkit.adapters import parser_packages  # noqa: E402

BROKEN = "#!/bin/sh\necho 'failed to open the cache' >&2\nexit 2\n"
OLD = """#!/bin/sh
case "$*" in (*print*) echo "Python 3.9.6";; (*version_info*) exit 1;; (*) echo Traceback >&2; exit 1;; esac
"""
SAID = "AnchorWiki needs Python 3.11 or newer, or uv (https://docs.astral.sh/uv/). Found: "
THIS = "#!/bin/sh\nexec '{}' \"$@\"\n".format(sys.executable)


@unittest.skipIf(os.name == "nt", "the starter for sh")
class StartTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.copy = cls.top / "a plugin"  # with a space in its path
        for name in ("scripts", "kagkit", "packs", "examples", "agent-src"):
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

    def anc(self, *args: str, path: str) -> subprocess.CompletedProcess[str]:
        env = {"PATH": path, "HOME": str(self.top / "home"), "KAG_CACHE_DIR": str(self.top / "cache"), "KAG_CONFIG_DIR": str(self.top / "settings")}
        return subprocess.run(["/bin/sh", str(self.copy / "scripts" / "anc"), *args], cwd=self.top / "empty", env=env, capture_output=True, text=True, timeout=120)

    def test_without_uv_and_with_one_that_cannot_run(self) -> None:
        for name, path in (("no uv", self.programs(python3=THIS)), ("closed cache", self.programs(uv=BROKEN, python3=THIS)),
                           ("a newer one beside", self.programs(python3=OLD, **{"python3.12": THIS}))):
            with self.subTest(name):
                done = self.anc("--version", path=path)
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                self.assertIn("AnchorWiki ", done.stdout)

    def test_the_python_of_uv_is_taken_first(self) -> None:
        uv = f"#!/bin/sh\n[ \"$1 $2\" = 'python find' ] && echo '{sys.executable}'\n"
        self.assertEqual(self.anc("--version", path=self.programs(uv=uv, python3=OLD)).returncode, 0)

    def test_an_older_python_gets_one_sentence(self) -> None:
        for name, path, found in (("old", self.programs(python3=OLD), "Python 3.9.6."), ("old, closed cache", self.programs(uv=BROKEN, python3=OLD), "Python 3.9.6."),
                                  ("none", self.programs(), "no Python.")):
            with self.subTest(name):
                done = self.anc("ask", "a", path=path)
                self.assertEqual((done.returncode, done.stdout, done.stderr), (1, "", SAID + found + "\n"))

    def test_the_same_when_it_starts_the_program_itself(self) -> None:
        system = "/usr/bin/python3"
        if not Path(system).exists() or subprocess.run([system, "-c", "import sys; sys.exit(sys.version_info >= (3, 11))"], check=False).returncode:
            self.skipTest("no older Python here")
        for args in (["ask", "a"], ["map"], ["install", "java"], ["doctor", "java"], ["query", "a"]):
            with self.subTest(args):
                done = subprocess.run([system, "-I", str(self.copy / "scripts" / "anc.py"), *args], env={"KAG_CACHE_DIR": str(self.top / "cache")}, capture_output=True, text=True, timeout=120)
                self.assertEqual((done.returncode, done.stdout, len(done.stderr.splitlines())), (1, "", 1))
                self.assertTrue(done.stderr.startswith(SAID))

    def test_a_copy_that_cannot_be_written_answers_and_stays_as_it_is(self) -> None:
        path = self.programs(python3=THIS)
        library = shutil.copytree(ROOT / "examples" / "town-library", self.top / "library", ignore=shutil.ignore_patterns(".state", "kb.db*"))  # the KB of a user
        done = self.anc("ask", "opening hours", "--kb", str(library / "kb"), path=path)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout)
        for verb in ("query", "check", "peers", "record", "review", "update", "delete", "connect"):
            with self.subTest(verb):
                self.assertEqual(self.anc(verb, "--help", path=path).returncode, 0)
        self.assertEqual(self.files(), self.before)
        self.assertEqual(list((self.top / "empty").iterdir()), [])
        self.assertTrue((self.top / "cache" / "pycache").is_dir())

    def test_only_the_commands_that_need_the_parsers_ask_for_them(self) -> None:
        path = self.programs(python3=THIS)
        for verb in ("map", "ddl"):
            done = self.anc(verb, "--kb", "x", path=path)
            self.assertEqual((done.returncode, done.stderr), (4, f"{verb} needs the parser packages (4.9 MB from pypi.org, pinned in uv.lock). Run: sh '{self.copy}/scripts/anc' install parsers --yes\n"))
            self.assertEqual(self.anc(verb, "--help", path=path).returncode, 0)
        self.assertEqual(self.anc("install", "parsers", path=path).returncode, 1)  # it is uv that fetches them
        done = self.anc("install", "parsers", path=self.programs(python3=THIS, uv=BROKEN))
        self.assertEqual(done.returncode, 3)
        self.assertIn(str(self.top / "cache"), done.stdout)
        self.assertEqual(self.files(), self.before)


class ParserPackagesTest(unittest.TestCase):
    def test_a_clone_keeps_its_own_and_another_copy_has_them_in_the_cache(self) -> None:
        with tempfile.TemporaryDirectory() as name, mock.patch.dict(os.environ, KAG_CACHE_DIR=str(Path(name) / "cache")):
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
        with tempfile.TemporaryDirectory() as name, mock.patch.dict(os.environ, KAG_CACHE_DIR=str(Path(name) / "cache")):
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


if __name__ == "__main__":
    unittest.main()

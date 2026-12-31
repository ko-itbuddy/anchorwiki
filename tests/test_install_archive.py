"""What a release archive holds, and that the unpacked program works without what it leaves out."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
LEFT_OUT = ("examples/", "tests/", ".github/", "docs/maintainers/", "docs/releasing.md", "npm/")


def run(command: list[str], cwd: Path, env: dict[str, str] | None = None, ok: bool = True) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if ok and done.returncode:
        raise AssertionError(f"{' '.join(command)}: exit {done.returncode}\n{done.stdout}{done.stderr}")
    return done


class TestInstallArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """The archive of the files as they are now: copied into a repository of their own, committed, `git archive`."""
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        cls.top, copy, cls.program = top, top / "copy", top / "program"
        listed = run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], ROOT).stdout
        for path in filter(None, listed.split("\0")):
            if (ROOT / path).is_file():
                (copy / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / path, copy / path)
        for command in (["init", "-q"], ["add", "-A", "-f"], ["-c", "user.name=a", "-c", "user.email=a@users.noreply.github.com", "commit", "-q", "-m", "as it is"]):
            run(["git", *command], copy)
        packed = subprocess.run(["git", "archive", "HEAD"], cwd=copy, capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(packed)) as archive:
            cls.files = [one.name for one in archive.getmembers() if one.isfile()]
            archive.extractall(cls.program, filter="data")  # our own files, packed a line above

        home = top / "home"
        home.mkdir()
        kept = {name: value for name, value in os.environ.items() if not name.startswith(("GUNGYE_WIKI_", "GIT_")) and name != "CLAUDE_PROJECT_DIR"}
        cls.env = {**kept, "HOME": str(home), "USERPROFILE": str(home), "GUNGYE_WIKI_CONFIG_DIR": str(top / "settings"), "GUNGYE_WIKI_CACHE_DIR": str(top / "cache"), "PYTHONUTF8": "1"}

    def script(self, name: str, *args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        return run([sys.executable, str(self.program / "scripts" / name), *args], self.program, self.env, ok)

    def test_release_archive_size(self) -> None:
        packed = subprocess.run(
            ["git", "archive", "--worktree-attributes", "--format=tar.gz", "HEAD"],
            cwd=ROOT, capture_output=True, check=True,
        ).stdout
        self.assertLess(len(packed), 2_800_000)

    def test_no_examples_no_tests_and_nothing_only_maintainers_need(self) -> None:
        self.assertEqual([path for path in self.files if path.startswith(LEFT_OUT)], [])
        for path in ("scripts/install.py", "gungye_wiki/__init__.py", "packs/code-repo/pack.toml", "agent-src/instructions.md", "README.md"):
            self.assertIn(path, self.files)

    def test_every_command_starts(self) -> None:
        names = sorted(path.name for path in (self.program / "scripts").glob("*.py") if not path.name.startswith("_"))
        self.assertGreater(len(names), 40)
        for name in names:
            with self.subTest(name):
                self.script(name, "--help")

    def test_verify_needs_no_example_and_leaves_nothing_behind(self) -> None:
        before = sorted(path.relative_to(self.program).as_posix() for path in self.program.rglob("*") if "__pycache__" not in path.parts)
        done = self.script("install.py", "--verify")
        self.assertIn('"sample_wiki_answer": 0', done.stdout)
        self.assertNotIn("example", done.stdout)
        after = sorted(path.relative_to(self.program).as_posix() for path in self.program.rglob("*") if "__pycache__" not in path.parts)
        self.assertEqual(after, before)

    def test_a_first_wiki_answers_with_its_source(self) -> None:
        project = self.top / "project"
        (project / "notes").mkdir(parents=True)
        (project / "notes" / "kettle.md").write_text("# Kettle\n\n## Descaling\n\nThe kettle is descaled every Friday.\n", encoding="utf-8", newline="\n")
        run(["git", "init", "-q"], project)
        run(["git", "add", "-A"], project)
        run(["git", "-c", "user.name=a", "-c", "user.email=a@users.noreply.github.com", "commit", "-q", "-m", "notes"], project)
        kb = str(project / "kb")
        self.script("init.py", "--pack", "code-repo", "--kb", kb)
        self.script("add_source.py", "notes", "../notes", "--kind", "doc", "--kb", kb)
        self.script("update.py", "--kb", kb)
        self.assertIn("kettle.md", self.script("answer.py", "--kb", kb, "When is the kettle descaled?").stdout)


if __name__ == "__main__":
    unittest.main()

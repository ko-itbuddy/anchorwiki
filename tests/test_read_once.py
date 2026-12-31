"""One thing stands in a wiki once: a second source that reads the same files is refused, a double that is there is named."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain.read_once import Reading, doubles, shared  # noqa: E402
from scripts import add_source, check, init  # noqa: E402
from tests.test_peers import run  # noqa: E402


def reads(name: str, folder: str, globs: tuple[str, ...], *files: str, one_file: bool = False) -> Reading:
    return Reading(name, "doc", folder, (("", tuple(folder.split("/"))),), globs, files, one_file)


class SharedTest(unittest.TestCase):
    def test_what_is_read_twice_and_what_is_not(self) -> None:
        docs = reads("docs", "/a/docs", ("*.md",), "x.md", "sub/y.md")
        for name, other, files in (
            ("inside", reads("b", "/a/docs/sub", ("*.md",), "y.md"), 1),
            ("outside", reads("b", "/a", ("*.md",), "docs/x.md", "z.md"), 1),
            ("one file of it", reads("b", "/a/docs/x.md", ("*.md",), "x.md", one_file=True), 1),
            ("the same folder, empty", reads("b", "/a/docs", ("*.md",)), 0),
            ("another kind of files", reads("b", "/a/docs", ("*.py",), "p.py"), None),
            ("beside it", reads("b", "/a/other", ("*.md",), "x.md"), None),
        ):
            with self.subTest(name):
                found = shared(docs, other)
                self.assertEqual(found and found.files, files)
        self.assertEqual([(one.older, one.newer) for one in doubles([reads("b", "/a/docs", ("*.md",), "x.md"), docs])], [("b", "docs")])


class AddSourceTest(unittest.TestCase):
    def test_a_second_name_is_refused_and_a_double_can_be_taken_out(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder).resolve()
            docs, kb = tmp / "app" / "docs", str(tmp / "kb")
            docs.mkdir(parents=True)
            (docs / "a.md").write_text("# Refund\n\nWithin seven days.\n", encoding="utf-8")
            for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-qm", "one")):
                subprocess.run(("git", "-C", str(tmp / "app"), "-c", "user.name=n", "-c", "user.email=n@example.com", "-c", "commit.gpgsign=false", *args),
                               check=True, capture_output=True)
            run(init, "--pack", str(ROOT / "packs" / "code-repo"), "--kb", kb)
            self.assertEqual(run(add_source, "docs", str(docs), "--kind", "doc", "--kb", kb)[0], 0)
            for name, place in (("again", str(docs)), ("dots", f"{tmp / 'app'}/./docs/"), ("outer", str(tmp / "app"))):
                with self.subTest(name):
                    code, out = run(add_source, name, place, "--kind", "doc", "--kb", kb)[:2]
                    self.assertEqual(code, 1, out)
            self.assertEqual(run(add_source, "docs", "--remove", "--kb", kb)[0], 0)
            self.assertEqual(run(add_source, "docs", "--remove", "--apply", "--kb", kb)[0], 0)
            self.assertEqual(run(add_source, "again", str(docs), "--kind", "doc", "--kb", kb)[0], 0)
            self.assertNotIn("C24_", run(check, "--kb", kb)[1])


if __name__ == "__main__":
    unittest.main()

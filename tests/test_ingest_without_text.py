"""A folder without any text is no error when it is new, and one when it lost what was read from it."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402

NOTHING = "source 'empty': no text was found in it"
LOST = "source 'docs' gave 1 piece(s) before and gives none now"


class IngestWithoutTextTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.kb = self.top / "wiki" / "kb"
        self.run_script("init", "--pack", "packs/policy-docs")

    def run_script(self, script: str, *args: str, code: int = 0, **env: str) -> str:
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / f"{script}.py"), *args, "--kb", str(self.kb)],
                              capture_output=True, text=True, encoding="utf-8", env={**os.environ, **env}, timeout=60)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def source(self, name: str, *texts: str) -> Path:
        folder = self.top / name
        folder.mkdir()
        for n, text in enumerate(texts):
            (folder / f"{n}.md").write_text(text, encoding="utf-8", newline="\n")
        self.run_script("add_source", name, str(folder), "--kind", "doc")
        return folder

    def pieces(self) -> dict[str, int]:
        found: dict[str, int] = {}
        for chunk in SqlDumpCodec("sqldump-3").read(str(self.kb / "dumps")).table("chunk"):
            found[str(chunk["source"])] = found.get(str(chunk["source"]), 0) + 1
        return found

    def test_a_new_folder_without_text_is_named_and_no_error(self) -> None:
        self.source("empty")
        self.run_script("fetch")
        alone = self.run_script("ingest")
        self.assertIn(NOTHING, alone)
        self.assertIn("ok ingest chunks=0", alone)
        self.source("docs", "# Leave\n\nTwenty five days a year.\n")
        self.run_script("fetch")
        beside = self.run_script("ingest")
        self.assertIn(NOTHING, beside)
        self.assertIn("ok ingest chunks=1", beside)

    def test_a_folder_that_lost_its_text_is_a_failure_alone_and_beside_others(self) -> None:
        docs = self.source("docs", "# Leave\n\nTwenty five days a year.\n")
        self.run_script("fetch")
        self.run_script("ingest")
        (docs / "0.md").unlink()
        (docs / "picture.png").write_bytes(b"\x89PNG")  # with nothing left at all the folder would count as away
        self.run_script("fetch")
        self.assertIn(f"FAIL ingest {LOST}", self.run_script("ingest", code=1))
        self.source("more", "# Travel\n\nBy train.\n")
        self.run_script("fetch")
        said = self.run_script("ingest", code=1)
        self.assertIn(f"FAIL ingest {LOST}", said)
        self.assertNotIn("\nok ", f"\n{said}")
        self.assertEqual(self.pieces(), {"docs": 1, "more": 1})  # the old piece stays, and the other source is read

    def test_a_history_that_cannot_be_read_never_says_not_yet(self) -> None:
        self.source("docs", "# Leave\n\nTwenty five days a year.\n")
        for script in ("fetch", "ingest", "build"):
            self.run_script(script)
        no_git = str(self.top)
        self.assertIn("NOT YET: C9", self.run_script("check", PATH=no_git))  # no repository: nobody has to ask git
        subprocess.run(["git", "init", "-q", str(self.kb)], check=True)
        self.assertIn("NOT YET: C9", self.run_script("check"))  # a repository without a commit
        self.assertNotIn("NOT YET", self.run_script("check", code=1, PATH=no_git))
        git = ["git", "-C", str(self.kb), "-c", "user.name=Kim", "-c", "user.email=kim@example.org"]
        subprocess.run([*git, "add", "dumps"], check=True)
        subprocess.run([*git, "commit", "-qm", "x"], check=True)
        self.assertIn("NOT YET: C9", self.run_script("check"))
        commit = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        (self.kb / ".git" / "objects" / commit[:2] / commit[2:]).rename(self.top / "taken-away")
        said = self.run_script("check", code=1)
        self.assertNotIn("NOT YET", said)
        self.assertIn("FAIL C9_confirmed_reviewed empty input", said)
        self.assertIn("WARN the history of this knowledge base could not be read", said)
        self.assertIn("C13", said)  # the other checks are printed
        self.assertNotIn("Traceback", said)


if __name__ == "__main__":
    unittest.main()

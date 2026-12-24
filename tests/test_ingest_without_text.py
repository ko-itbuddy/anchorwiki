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
        for chunk in SqlDumpCodec("sqldump-4").read(str(self.kb / "dumps")).table("chunk"):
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
        self.assertIn(f"FAIL ingest {LOST}", self.run_script("ingest", code=5))
        self.source("more", "# Travel\n\nBy train.\n")
        self.run_script("fetch")
        said = self.run_script("ingest", code=5)
        self.assertIn(f"FAIL ingest {LOST}", said)
        self.assertNotIn("\nok ", f"\n{said}")
        self.assertEqual(self.pieces(), {"docs": 1, "more": 1})  # the old piece stays, and the other source is read

    def test_a_text_that_was_not_taken_ends_otherwise_than_a_source_that_gives_nothing_any_more(self) -> None:
        """A script that calls ingest.py or update.py goes on after the first and has to stop at the second."""
        def key(n: int) -> str:
            return f"# Access\n\npassword = Zk{n}q7Lm2xVw8\n"

        docs = self.source("docs", "# Leave\n\nTwenty five days a year.\n")
        more = self.source("more", "# Travel\n\nBy train.\n")
        self.run_script("update")
        (more / "key.md").write_text(key(1), encoding="utf-8")
        for script in ("ingest", "update"):
            said = self.run_script(script, code=1)
            self.assertIn("refused more:key.md", said)
            self.assertNotIn("gives none now", said)

        (docs / "0.md").write_text("", encoding="utf-8")
        self.run_script("fetch")
        said = self.run_script("ingest", code=5)  # both at once
        self.assertIn("refused more:key.md", said)
        self.assertIn(f"FAIL ingest {LOST}; they stay as they were", said)
        self.assertEqual(self.pieces(), {"docs": 1, "more": 1})

        (more / "key.md").write_text(key(2), encoding="utf-8")
        said = self.run_script("update", code=5)
        self.assertIn("refused more:key.md", said)
        self.assertIn("FAIL ingest source 'docs' gives no text any more, all its files were read: 1 piece(s) were taken out", said)
        self.assertIn("The history of git still holds them", said)
        self.assertNotRegex(said, r"docs \(ingest\)")  # those that are listed there kept their rows
        self.assertEqual(self.pieces(), {"more": 1})
        self.run_script("update", code=1)  # nothing is left that could get lost; the check still names the source

    def test_a_source_without_text_goes_before_one_that_cannot_be_fetched(self) -> None:
        """4 comes again with the next run, 5 is said only when the passages go."""
        docs = self.source("docs", "# Leave\n\nTwenty five days a year.\n")
        more = self.source("more", "# Travel\n\nBy train.\n")
        self.run_script("update")
        (docs / "0.md").write_text("", encoding="utf-8")
        more.rename(self.top / "away")
        self.assertIn("'docs' gives no text any more", self.run_script("update", code=5))
        self.run_script("update", code=4)

    def not_emptied(self, why: str) -> None:
        """The only text was made empty, and another file of the source could not be read: that may be where it is now."""
        for script, code in (("ingest", 1), ("update", 1)):
            with self.subTest(script=script):
                said = self.run_script(script, code=code)
                self.assertIn(why, said)
                self.assertNotRegex(said, "gives (no text|none)")
                self.assertEqual(self.pieces(), {"docs": 1})

    def test_a_file_that_cannot_be_read_is_no_emptied_source(self) -> None:
        if not hasattr(os, "geteuid") or os.geteuid() == 0:
            self.skipTest("the rights of a file keep nobody out here")
        docs = self.source("docs", "# Leave\n\nTwenty five days a year.\n")
        self.run_script("update")
        (docs / "0.md").write_text("", encoding="utf-8")
        (docs / "new.md").write_text("# Leave\n\nThirty days a year.\n", encoding="utf-8")
        (docs / "new.md").chmod(0)
        self.addCleanup((docs / "new.md").chmod, 0o600)
        self.not_emptied("new.md")

    def test_a_pointer_of_git_lfs_is_no_emptied_source(self) -> None:
        docs = self.source("docs", "# Leave\n\nTwenty five days a year.\n")
        self.run_script("update")
        (docs / "0.md").write_text(f"version https://git-lfs.github.com/spec/v1\noid sha256:{'a' * 64}\nsize 40\n", encoding="utf-8")
        self.not_emptied("0.md cannot be read: only a pointer of git LFS is here")
        self.assertIn("Twenty five days", (self.kb / "dumps" / "chunk.sql").read_text(encoding="utf-8"))

    def test_a_file_that_is_still_in_the_cloud_is_no_emptied_source(self) -> None:
        docs = self.source("docs", "# Leave\n\nTwenty five days a year.\n")
        self.run_script("update")
        (docs / "0.md").rename(docs / ".0.md.icloud")
        self.not_emptied("0.md cannot be read: it is still in the cloud")

    def test_all_stays_when_the_file_that_cannot_be_read_had_text_itself(self) -> None:
        """What stays of that file is no text the source gives now: the emptied files beside it keep theirs too."""
        def closed(file: Path) -> None:
            file.chmod(0)
            self.addCleanup(file.chmod, 0o600)

        def pointer(file: Path) -> None:
            file.write_text(f"version https://git-lfs.github.com/spec/v1\noid sha256:{'a' * 64}\nsize 40\n", encoding="utf-8")

        def in_the_cloud(file: Path) -> None:
            file.rename(file.with_name(f".{file.name}.icloud"))

        ways = {"pointer": pointer, "cloud": in_the_cloud}
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            ways["closed"] = closed
        folders = {name: self.source(name, *(f"# Part {n}\n\nThe crane of {name} lifts {n} tons.\n" for n in range(3))) for name in ways}
        self.run_script("update")
        for name, folder in folders.items():
            for n in (0, 1):
                (folder / f"{n}.md").write_text("", encoding="utf-8")
            ways[name](folder / "2.md")
        for script in ("ingest", "update"):
            with self.subTest(script=script):
                said = self.run_script(script, code=1)
                self.assertNotRegex(said, "gives (no text|none)")
                self.assertEqual(self.pieces(), dict.fromkeys(ways, 3))

    def test_an_emptied_file_goes_while_another_one_still_gives_text(self) -> None:
        docs = self.source("docs", *(f"# Part {n}\n\nThe crane lifts {n} tons.\n" for n in range(3)))
        self.run_script("update")
        (docs / "0.md").write_text("", encoding="utf-8")
        (docs / "2.md").write_text(f"version https://git-lfs.github.com/spec/v1\noid sha256:{'a' * 64}\nsize 40\n", encoding="utf-8")
        self.run_script("update", code=1)
        self.assertEqual(self.pieces(), {"docs": 2})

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

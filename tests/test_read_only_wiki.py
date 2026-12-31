"""A wiki in a folder that a person may only read is asked like any other; what would change it says why it cannot."""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402,F401
from gungye_wiki.adapters import state_lock as locks  # noqa: E402
from gungye_wiki.domain.faults import ChangedMeanwhile  # noqa: E402
from test_fresh_read import GitKBCase  # noqa: E402

CONCEPT = {"key": "k", "phrase": "p", "confidence": "heuristic"}


@unittest.skipIf(os.name != "nt" and os.geteuid() == 0, "the rights of a folder are not taken away like this here")
class ReadOnlyWiki(GitKBCase):
    def close(self) -> dict[str, bytes]:
        """The folder of the KB can only be read from now on."""
        places = [self.kb, *self.kb.rglob("*")]
        held = {str(place): place.read_bytes() for place in places if place.is_file()}
        if os.name == "nt":  # there the mode of a folder takes no right away
            everyone = "*S-1-1-0"
            self.addCleanup(self.rights, "/remove:d", everyone)
            self.rights("/deny", f"{everyone}:(OI)(CI)(WD,AD,WEA,WA,DE,DC)")
            return held
        self.addCleanup(lambda: [place.chmod(0o700) for place in places if place.exists()])
        for place in places:
            place.chmod(0o500 if place.is_dir() else 0o400)
        return held

    def rights(self, *change: str) -> None:
        done = subprocess.run(["icacls", str(self.kb), *change], capture_output=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def makes_folders(self) -> bool:
        """Whether this user makes a folder there all the same, as an administrator of Windows can."""
        try:
            (self.kb / "made").mkdir()
        except OSError:
            return False
        return True

    def assertAsked(self) -> None:  # noqa: N802 - as those of unittest
        before = self.close()
        for script in ("query", "answer"):
            self.assertIn("apply_refund", self.ok(script, "apply_refund"))
        self.assertIn("ok C2", self.cli("check").stdout)
        done = self.cli("record", "concept", "--json", json.dumps(CONCEPT))
        self.assertEqual(done.returncode, 1)
        self.assertIn("is read-only for you, so nothing was written there", done.stderr)
        self.assertEqual({str(p): p.read_bytes() for p in self.kb.rglob("*") if p.is_file()}, before)

    def test_it_is_asked_with_the_files_of_the_lock(self) -> None:
        self.register()
        self.assertAsked()

    def test_it_is_asked_as_a_copy_of_git_leaves_it(self) -> None:
        """Without the lock, the built database and the times of the last fetch: those go into the cache of the user."""
        self.register()
        for place in sorted((self.kb / ".state").rglob("*"), reverse=True):
            place.rmdir() if place.is_dir() else place.unlink()
        (self.kb / ".state").rmdir()
        self.assertFalse((self.kb / ".state").exists())
        self.assertAsked()
        self.ok("fetch")
        if not self.makes_folders():
            self.assertFalse((self.kb / ".state").exists())


class WithoutALock(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        (self.home / "dumps").mkdir()
        self.file = self.home / "dumps" / "node.sql"
        self.file.write_text("one\n", encoding="utf-8")
        self.enterContext(mock.patch.object(locks, "_opened", side_effect=OSError(errno.EROFS, "read-only file system")))

    def test_a_write_in_the_meantime_is_told(self) -> None:
        with locks.state_lock(self.home, shared=True) as taken, locks.state_lock(self.home, shared=True) as again:
            self.assertEqual((taken, again), (True, False))
        with self.assertRaisesRegex(ChangedMeanwhile, "run this again"), locks.state_lock(self.home, shared=True):
            self.file.write_text("one and two\n", encoding="utf-8")

    def test_a_reader_waits_only_once_for_a_right_that_is_missing(self) -> None:
        """Windows refuses a folder that is just being deleted too, so there the first refusal is looked at again."""
        locks._opened.side_effect = PermissionError(errno.EACCES, "refused")
        with locks.state_lock(self.home, shared=True):
            pass
        locks._opened.reset_mock()
        with locks.state_lock(self.home, shared=True):
            pass
        self.assertEqual(locks._opened.call_count, 1)
        with self.assertRaisesRegex(PermissionError, "is read-only for you"), locks.state_lock(self.home):
            self.fail("nobody holds this lock")

    def test_a_write_needs_the_right(self) -> None:
        with self.assertRaisesRegex(PermissionError, "is read-only for you"), locks.state_lock(self.home):
            self.fail("nobody holds this lock")


if __name__ == "__main__":
    unittest.main()

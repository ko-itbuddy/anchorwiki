"""The folder of a test goes with all that is in it, files that only can be read too, and a real error is not hidden."""

from __future__ import annotations

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import tests  # noqa: E402, F401 - settings of its own
from folders import remove_tree  # noqa: E402


class RemoveTreeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "repo"
        (self.folder / "objects").mkdir(parents=True)
        self.file = self.folder / "objects" / "one"
        self.file.write_text("x", encoding="utf-8")
        self.file.chmod(0o444)

    def test_read_only_files_go_too(self) -> None:
        """Only Windows refuses to delete them, so its refusal is imitated here for the other systems."""
        real, refused = os.unlink, []

        def unlink(path: str, *, dir_fd: int | None = None) -> None:
            more = {} if dir_fd is None else {"dir_fd": dir_fd}
            if not os.stat(path, **more).st_mode & stat.S_IWUSR:
                refused.append(path)
                raise PermissionError(13, "read-only", path)
            real(path, **more)

        with mock.patch.object(os, "unlink", unlink):
            remove_tree(self.folder)
        self.assertEqual((self.folder.exists(), len(refused)), (False, 1))

    def test_another_error_is_not_hidden(self) -> None:
        with mock.patch.object(os, "unlink", side_effect=OSError(5, "broken disk")), self.assertRaisesRegex(OSError, "broken disk"):
            remove_tree(self.folder)
        with self.assertRaises(FileNotFoundError):
            remove_tree(self.folder / "not there")

    def test_transient_missing_lock_file_is_ignored(self) -> None:
        real = os.unlink
        called = 0

        def unlink(path: str, *, dir_fd: int | None = None) -> None:
            nonlocal called
            more = {} if dir_fd is None else {"dir_fd": dir_fd}
            if Path(path).name == "one" and called == 0:
                called += 1
                real(path, **more)
                raise FileNotFoundError(2, "No such file or directory", path)
            real(path, **more)

        with mock.patch.object(os, "unlink", unlink):
            remove_tree(self.folder)
        self.assertEqual((self.folder.exists(), called), (False, 1))


if __name__ == "__main__":
    unittest.main()

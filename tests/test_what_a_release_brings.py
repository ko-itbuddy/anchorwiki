"""What a user downloads stays small: no tests, and examples that are only a few small text files."""

from __future__ import annotations

import io
import subprocess
import sys
import tarfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import tests  # noqa: E402, F401 - settings of its own

EXAMPLES = 400_000  # bytes, unpacked
ARCHIVE = 2_500_000  # bytes, packed


class ReleaseTest(unittest.TestCase):
    def test_the_archive_is_small_and_whole(self) -> None:
        packed = subprocess.run(
            ["git", "archive", "--worktree-attributes", "--format=tar.gz", "HEAD"], cwd=ROOT, capture_output=True, check=True).stdout
        self.assertLess(len(packed), ARCHIVE)
        with tarfile.open(fileobj=io.BytesIO(packed)) as archive:
            files = {m.name: m.size for m in archive.getmembers() if m.isfile()}
            no_text = [name for name in files if name.startswith("examples/") and b"\0" in archive.extractfile(name).read()]
        self.assertFalse([name for name in files if name.startswith("tests/")])
        for needed in ("scripts/anc.py", "kagkit/__init__.py", "uv.lock", "LICENSE", "examples/shop/kb/kb.toml", "examples/town-library/kb/kb.toml"):
            self.assertIn(needed, files)
        examples = {name: size for name, size in files.items() if name.startswith("examples/")}
        self.assertLess(sum(examples.values()), EXAMPLES)
        self.assertFalse(no_text, "an example holds text only: no database, no picture")


if __name__ == "__main__":
    unittest.main()

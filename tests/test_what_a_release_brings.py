"""What a user downloads stays small: no tests and no examples, which have a repository of their own."""

from __future__ import annotations

import io
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import tests  # noqa: E402, F401 - settings of its own

ARCHIVE = 2_800_000  # bytes, packed
LEFT_OUT = (
    "tests/", "examples/", "rust/", "CHANGELOG.md", "CODE_OF_CONDUCT.md",
    "scripts/release_notes.py", "docs/design.md", "docs/releasing.md",
    "docs/maintainers/", "agent-src/contributor/", "agent-src/maintainer/",
)


def dead_links(folder: Path) -> list[str]:
    """`page: place` for each relative link of a Markdown page to what is not in the folder."""
    found = []
    for page in sorted(folder.rglob("*.md")):
        for block in MarkdownIt().parse(page.read_text(encoding="utf-8")):
            for part in [block, *(block.children or [])]:
                to = str(part.attrGet("href") or part.attrGet("src") or "").split("#")[0]
                if to and "://" not in to and not to.startswith("mailto:") and not (page.parent / unquote(to)).exists():
                    found.append(f"{page.relative_to(folder).as_posix()}: {to}")
    return found


class ReleaseTest(unittest.TestCase):
    def test_the_archive_is_small_and_whole(self) -> None:
        packed = subprocess.run(
            ["git", "archive", "--worktree-attributes", "--format=tar.gz", "HEAD"], cwd=ROOT, capture_output=True, check=True).stdout
        self.assertLess(len(packed), ARCHIVE)
        with tarfile.open(fileobj=io.BytesIO(packed)) as archive:
            files = {m.name: m.size for m in archive.getmembers() if m.isfile()}
        self.assertFalse([name for name in files if name.startswith(LEFT_OUT)])
        # macOS lists a Korean name decomposed, and the installer then does not find it again in `.shipped` (#606)
        self.assertFalse([name for name in files if not name.isascii()], "name every shipped file in ASCII")
        maintainers = [path.name for path in (ROOT / "agent-src" / "maintainer").iterdir()]
        self.assertIn("who-does-what", maintainers)
        self.assertFalse([name for name in files if name.startswith((".claude/skills/", ".agents/skills/", ".gemini/skills/"))])
        self.assertEqual(sum(name.endswith("/SKILL.md") for name in files), 21)
        for needed in ("scripts/gye.py", "gungye_wiki/__init__.py", "uv.lock", "LICENSE"):
            self.assertIn(needed, files)

    def test_nothing_in_an_installed_copy_points_to_what_is_left_out(self) -> None:
        packed = subprocess.run(["git", "archive", "--worktree-attributes", "--format=tar", "HEAD"], cwd=ROOT, capture_output=True, check=True).stdout
        with tempfile.TemporaryDirectory() as made, tarfile.open(fileobj=io.BytesIO(packed)) as archive:
            folder = Path(made).resolve()
            archive.extractall(folder, filter="data")
            self.assertEqual(dead_links(folder), [], "write the address on GitHub")
            (folder / "page.md").write_text("[a](docs/design.md) [b](README.md) [c](https://example.invalid/x.md)\n", encoding="utf-8")
            self.assertEqual(dead_links(folder), ["page.md: docs/design.md"])  # it does find one
            done = subprocess.run([sys.executable, "-X", "utf8", str(folder / "scripts" / "project.py"), "--check"], cwd=folder,
                                  capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)  # `install.py` asks this in every installed copy


if __name__ == "__main__":
    unittest.main()

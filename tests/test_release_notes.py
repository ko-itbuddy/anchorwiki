"""The release text is the CHANGELOG section of one version, with links that work outside the repository."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from kagkit import __version__
from scripts.release_notes import MAX_CHARS, REPO_URL, release_notes

ROOT = Path(__file__).resolve().parents[1]
LOG = "# Log\n\n## 1.2.0\n\nNew [page](docs/a.md#b), [below](#more), [site](https://example.com/x).\n\n### More\n\nend\n\n## 1.1.0\n\nold\n"


class TestReleaseNotes(unittest.TestCase):
    def test_one_section_with_full_links(self) -> None:
        base = f"{REPO_URL}/blob/v1.2.0"
        self.assertEqual(
            release_notes(LOG, "1.2.0"),
            f"New [page]({base}/docs/a.md#b), [below]({base}/CHANGELOG.md#more), [site](https://example.com/x).\n\n### More\n\nend\n",
        )
        self.assertEqual(release_notes(LOG, "1.1.0"), "old\n")

    def test_missing_empty_or_too_long_text_is_refused(self) -> None:
        for log, version in ((LOG, "1.2"), (LOG, "2.0.0"), ("## 1.0.0\n\n## 0.9.0\n\nx\n", "1.0.0"),
                             ("## 1.0.0\n\n" + "x" * MAX_CHARS, "1.0.0")):
            with self.subTest(version=version), self.assertRaises(ValueError):
                release_notes(log, version)

    def test_the_present_version_has_a_text_and_its_files_exist(self) -> None:
        text = release_notes((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), __version__)
        targets = re.findall(r"\]\(([^)\s]+)\)", text)
        self.assertTrue(targets)
        for target in targets:
            with self.subTest(target=target):
                self.assertTrue(target.startswith("https://"))
                head = f"{REPO_URL}/blob/v{__version__}/"
                if target.startswith(head):
                    self.assertTrue((ROOT / target[len(head):].split("#")[0]).is_file())


if __name__ == "__main__":
    unittest.main()

"""The release text is the CHANGELOG section of one version, with links that work outside the repository."""

from __future__ import annotations

import contextlib
import io
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki import __version__
from scripts import release_notes as script
from scripts.release_notes import MAX_CHARS, REPO_URL, release_notes

ROOT = Path(__file__).resolve().parents[1]
COMMIT = "0123456789abcdef0123456789abcdef01234567"
LOG = "# Log\n\n## 1.2.0\n\nNew [page](docs/a.md#b), [below](#more), [site](https://example.com/x).\n\n### More\n\nend\n\n## 1.1.0\n\nold\n"


class TestReleaseNotes(unittest.TestCase):
    def test_one_section_with_full_links(self) -> None:
        base = f"{REPO_URL}/blob/v1.2.0"
        text, _, below = release_notes(LOG, "1.2.0", COMMIT).partition("\n## ")
        self.assertEqual(
            text,
            f"New [page]({base}/docs/a.md#b), [below]({base}/CHANGELOG.md#more), [site](https://example.com/x).\n\n### More\n\nend\n",
        )
        self.assertIn(f"`v1.2.0` = `{COMMIT}`", below)
        self.assertNotRegex(below, r"[{}]")
        self.assertTrue(release_notes(LOG, "1.1.0", COMMIT).startswith("old\n"))

    def test_only_a_full_id_will_do(self) -> None:
        for commit in ("", "0123456", "HEAD", COMMIT.upper(), COMMIT + "0"):
            with self.subTest(commit=commit), self.assertRaises(ValueError):
                release_notes(LOG, "1.2.0", commit)

    def test_missing_empty_or_too_long_text_is_refused(self) -> None:
        for log, version in ((LOG, "1.2"), (LOG, "2.0.0"), ("## 1.0.0\n\n## 0.9.0\n\nx\n", "1.0.0"),
                             ("## 1.0.0\n\n" + "x" * MAX_CHARS, "1.0.0")):
            with self.subTest(version=version), self.assertRaises(ValueError):
                release_notes(log, version, COMMIT)

    def test_the_present_version_has_a_text_and_its_files_exist(self) -> None:
        version = __version__.removesuffix(".dev0")
        text = release_notes((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), version, COMMIT)
        targets = re.findall(r"\]\(([^)\s]+)\)", text)
        self.assertTrue(targets)
        for target in targets:
            with self.subTest(target=target):
                self.assertTrue(target.startswith("https://"))
                head = f"{REPO_URL}/blob/v{version}/"
                if target.startswith(head):
                    self.assertTrue((ROOT / target[len(head):].split("#")[0]).is_file())

    def test_no_release_text_while_the_program_has_another_number(self) -> None:
        version = __version__.removesuffix(".dev0")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "text.md"
            for number, code in ((f"{version}.dev0", 1), ("0.0.1", 1), (version, 0)):
                with self.subTest(number=number), mock.patch.object(script, "__version__", number), \
                        contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(script.main([version, "--commit", COMMIT, "--out", str(out)]), code)
                    self.assertEqual(out.exists(), code == 0)


if __name__ == "__main__":
    unittest.main()

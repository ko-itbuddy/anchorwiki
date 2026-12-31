"""Manifest generation and the verification of release checksums."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: E402, F401
from kagkit.domain.packaging_manifests import Asset, manifests
from scripts import packaging

BREW = Asset("https://example.org/anchorwiki-1.2.3.tar.gz", "a" * 64)
WINDOWS = Asset("https://example.org/anchorwiki-windows.zip", "b" * 64)
SUMS = f"{BREW.sha256}  {BREW.name}\n"


class PackagingTest(unittest.TestCase):
    def test_manifests(self) -> None:
        files = manifests("1.2.3", BREW, WINDOWS, SUMS, "arm64", "anc.exe")
        formula = files["Formula/anchorwiki.rb"]
        self.assertIn('license "Elastic-2.0"', formula)
        self.assertIn(BREW.sha256, formula)
        self.assertNotIn("sudo", formula)
        scoop = json.loads(files["bucket/anchorwiki.json"])
        self.assertEqual(scoop["architecture"]["arm64"], {"url": WINDOWS.url, "hash": WINDOWS.sha256})
        winget = next(text for name, text in files.items() if name.endswith(".yaml"))
        self.assertIn("Architecture: arm64", winget)
        self.assertIn("NestedInstallerType: portable", winget)
        self.assertIn(WINDOWS.sha256.upper(), winget)
        for bad_sums in ("", SUMS + SUMS, SUMS.replace(BREW.sha256, WINDOWS.sha256)):
            with self.assertRaisesRegex(ValueError, "SHA256SUMS"):
                manifests("1.2.3", BREW, WINDOWS, bad_sums, "arm64", "anc.exe")

    def test_cli_checks_generated_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            directory = Path(temp)
            sums = directory / "SHA256SUMS"
            sums.write_text(SUMS, encoding="utf-8")
            args = ["--version", "1.2.3", "--brew-url", BREW.url, "--brew-sha256", BREW.sha256,
                    "--windows-url", WINDOWS.url, "--windows-sha256", WINDOWS.sha256,
                    "--sha256sums", str(sums), "--directory", temp]
            self.assertEqual(packaging.main(["generate", *args]), 0)
            self.assertEqual(packaging.main(["validate", *args]), 0)
            (directory / "Formula" / "anchorwiki.rb").write_text("modified", encoding="utf-8")
            self.assertEqual(packaging.main(["validate", *args]), 1)
            self.assertEqual(packaging.main(["generate", *args]), 1)

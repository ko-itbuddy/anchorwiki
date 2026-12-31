"""Keep the launchers' script references in the shipped Git tree."""

import re
import subprocess
import unittest
from pathlib import Path

import tests

ROOT = Path(__file__).resolve().parents[1]


class EntryPointPaths(unittest.TestCase):
    def test_launcher_references_are_tracked(self) -> None:
        tracked = set(subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines())
        launchers = {
            "scripts/gye.cmd": r'%~dp0([\w.-]+\.(?:py|cmd))"',
            "scripts/gye": r'\$here/([\w.-]+\.py)"',
            "install.ps1": r'"(scripts\\[\w.-]+\.(?:py|cmd))"',
        }
        for launcher, pattern in launchers.items():
            references = re.findall(pattern, (ROOT / launcher).read_text(encoding="utf-8"))
            self.assertTrue(references, launcher)
            for reference in sorted(set(references)):
                path = (
                    reference.replace("\\", "/")
                    if launcher == "install.ps1"
                    else f"scripts/{reference}"
                )
                with self.subTest(launcher=launcher, path=path):
                    self.assertTrue(path in tracked, f"{launcher} references missing {path}")

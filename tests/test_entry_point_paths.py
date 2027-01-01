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
        }
        for launcher, pattern in launchers.items():
            references = re.findall(pattern, (ROOT / launcher).read_text(encoding="utf-8"))
            self.assertTrue(references, launcher)
            for reference in sorted(set(references)):
                path = f"scripts/{reference}"
                with self.subTest(launcher=launcher, path=path):
                    self.assertIn(path, tracked)

        installer = (ROOT / "install.ps1").read_text(encoding="utf-8")
        references = set(re.findall(r'/ "scripts" / "([^"]+)"', installer))
        self.assertIn("self.py", references)
        self.assertIn('/ "scripts" / command_name', installer)
        command_names = re.search(r'command_name = "([^"]+)" if WINDOWS else "([^"]+)"', installer)
        self.assertIsNotNone(command_names)
        assert command_names is not None
        for reference in references.union(command_names.groups()):
            with self.subTest(launcher="install.ps1", path=reference):
                self.assertIn(f"scripts/{reference}", tracked)

"""Every product version field and the newest CHANGELOG entry agree."""

from __future__ import annotations

import json
import re
import tomllib
import unittest
from pathlib import Path

import tests  # noqa: E402, F401 - settings of its own
from kagkit import __version__

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


class VersionTest(unittest.TestCase):
    def test_versions_agree(self) -> None:
        lock = tomllib.loads(_read("uv.lock"))["package"]
        found = {
            "pyproject.toml": tomllib.loads(_read("pyproject.toml"))["project"]["version"],
            "uv.lock": next(p["version"] for p in lock if p["name"] == "anchorwiki"),
            "CHANGELOG.md": re.search(r"^## (\d+\.\d+\.\d+)", _read("CHANGELOG.md"), re.M).group(1),
        }
        for rel in (
            ".claude-plugin/plugin.json",
            "plugins/anchorwiki/.claude-plugin/plugin.json",
            "plugins/anchorwiki/plugin.json",
            "gemini-extension.json",
        ):
            found[rel] = json.loads(_read(rel))["version"]
        self.assertRegex(__version__, r"\A\d+\.\d+\.\d+(\.dev0)?\Z")
        self.assertEqual(found.pop("CHANGELOG.md"), __version__.removesuffix(".dev0"))
        self.assertEqual(found, dict.fromkeys(found, __version__))


if __name__ == "__main__":
    unittest.main()

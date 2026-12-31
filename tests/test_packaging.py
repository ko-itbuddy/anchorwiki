"""The Python distributions and npm wrapper expose the same gye command."""

from __future__ import annotations

import json
import tomllib
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own

from gungye_wiki import __version__

ROOT = Path(__file__).resolve().parents[1]
NPM = ROOT / "npm/gungye-wiki"


class TestPackaging(unittest.TestCase):
    def test_python_distributions_share_the_runtime_files(self) -> None:
        config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        project = config["project"]
        self.assertEqual(project["version"], __version__)
        self.assertEqual(project["scripts"], {"gye": "gungye_wiki.cli:main"})
        self.assertEqual(config["build-system"]["build-backend"], "hatchling.build")
        self.assertEqual(project["license"], "Elastic-2.0")
        self.assertEqual(project["authors"], [{"name": "ko-itbuddy", "email": "6616010+ko-itbuddy@users.noreply.github.com"}])
        self.assertEqual(project["urls"]["Documentation"], "https://ko-itbuddy.github.io/gungye-wiki/")
        build = config["tool"]["hatch"]["build"]
        self.assertEqual(set(build["targets"]["wheel"]["only-include"]), {
            "gungye_wiki", "scripts", "packs", "agent-src", "skills", "agents", "claude-agents", "rules",
            "hooks", "hooks.json", "gemini-extension.json", ".claude-plugin", ".antigravity-plugin",
            "kag.yaml", "lsp-servers.toml", "uv.lock", "pyproject.toml",
        })

    def test_npm_version_and_executable(self) -> None:
        package = json.loads((NPM / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(package["name"], "gungye-wiki")
        self.assertEqual(package["version"], __version__)
        self.assertEqual(package["license"], "Elastic-2.0")
        self.assertEqual(package["author"], "ko-itbuddy <6616010+ko-itbuddy@users.noreply.github.com>")
        self.assertEqual(package["repository"], {"type": "git", "url": "git+https://github.com/ko-itbuddy/gungye-wiki.git"})
        self.assertEqual(package["homepage"], "https://ko-itbuddy.github.io/gungye-wiki/")
        self.assertEqual(package["bin"], {"gye": "bin/gye.js"})
        self.assertEqual(package["files"], ["bin", "README.md"])
        wrapper = (NPM / package["bin"]["gye"]).read_text(encoding="utf-8")
        self.assertTrue(wrapper.startswith("#!/usr/bin/env node\n"))
        self.assertIn("shell: false", wrapper)
        self.assertNotRegex(wrapper, r"shell:\s*true|\bexec\s*\(")
        self.assertIn('require("../package.json")', wrapper)

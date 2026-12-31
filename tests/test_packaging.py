"""The Python distributions and npm wrapper expose the same gye command."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own

from gungye_wiki import __version__, cli
from gungye_wiki.adapters.program import LEGACY_SHIM_MARK, legacy_shim

ROOT = Path(__file__).resolve().parents[1]
NPM = ROOT / "npm/gungye-wiki"


class TestPackaging(unittest.TestCase):
    def test_package_setup_retires_the_legacy_shim_and_leaves_foreign_anc(self) -> None:
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(Path, "home", return_value=Path(folder)),
            mock.patch("sysconfig.get_path", side_effect={"purelib": None, "platlib": str(ROOT)}.__getitem__),
            mock.patch.object(sys, "argv", ["gye", "setup"]),
            redirect_stdout(io.StringIO()) as stdout,
        ):
            shim = legacy_shim()
            shim.parent.mkdir(parents=True)
            shim.write_text(f"# {LEGACY_SHIM_MARK}\n", encoding="utf-8")
            (Path.home() / ".config" / "anchorwiki").mkdir(parents=True)
            self.assertEqual(cli.main(), 0)
            self.assertFalse(shim.exists())
            output = stdout.getvalue()
            self.assertIn("ok gye is installed at", output)
            self.assertIn(f"removed legacy anc shim {shim}", output)
            self.assertIn("legacy settings remain in ~/.config/anchorwiki", output)
            shim.write_bytes(b"foreign anc")
            self.assertEqual(cli.main(), 0)
            self.assertEqual(shim.read_bytes(), b"foreign anc")

    def test_package_setup_options(self) -> None:
        with (
            mock.patch("sysconfig.get_path", return_value=str(ROOT)),
            mock.patch.object(cli, "_start") as start,
        ):
            for option, code, message in (
                ("--help", 0, "package-managed gye launcher"),
                ("--remove", 1, "uv tool uninstall gungye-wiki or pipx uninstall gungye-wiki"),
                ("--unknown", 2, "unrecognized arguments: --unknown"),
            ):
                with (
                    self.subTest(option=option),
                    mock.patch.object(sys, "argv", ["gye", "setup", option]),
                    redirect_stdout(io.StringIO()) as stdout,
                    redirect_stderr(io.StringIO()) as stderr,
                ):
                    self.assertEqual(cli.main(), code)
                    self.assertIn(message, (stderr if code else stdout).getvalue())
            start.assert_not_called()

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

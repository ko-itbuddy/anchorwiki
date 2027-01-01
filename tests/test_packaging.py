"""The Python distributions and npm wrapper expose the same gye command."""

from __future__ import annotations

import builtins
import io
import json
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import tests  # noqa: F401 - settings of its own

from gungye_wiki import __version__, cli
from gungye_wiki.adapters import parser_packages
from gungye_wiki.adapters.libraries import registry
from gungye_wiki.adapters.program import LEGACY_SHIM_MARK, legacy_shim
from gungye_wiki.adapters.route_map import copied_values
from scripts import gye

ROOT = Path(__file__).resolve().parents[1]
NPM = ROOT / "npm/gungye-wiki"


class TestPackaging(unittest.TestCase):
    def test_copied_values_skips_sql_only_when_sqlglot_is_missing(self) -> None:
        files = {
            "colors.csv": "value\nred\nblue\n",
            "colors.py": "COLORS = ['red', 'blue']\n",
            "colors.sql": "INSERT INTO colors (value) VALUES ('red'), ('blue');\n",
        }
        import_module = builtins.__import__
        missing = ModuleNotFoundError("No module named 'sqlglot'", name="sqlglot")

        def import_without_sqlglot(name: str, *args: object, **kwargs: object) -> object:
            if name.split(".", 1)[0] == "sqlglot":
                raise missing
            return import_module(name, *args, **kwargs)

        with mock.patch.object(builtins, "__import__", side_effect=import_without_sqlglot):
            [(left, right, same)] = copied_values.compare(files)
            self.assertEqual((left.path, right.path, same), ("colors.csv", "colors.py", True))
            missing = ModuleNotFoundError(name="other_pkg")
            with self.assertRaises(ModuleNotFoundError) as raised:
                copied_values.compare(files)
            self.assertIs(raised.exception, missing)

    def test_library_declarations_skip_only_missing_optional_parsers(self) -> None:
        registry.declared.cache_clear()
        self.addCleanup(registry.declared.cache_clear)
        missing = {
            "sql": "sqlglot.tokens",
            "tree": "tree_sitter",
            "grammar": "tree_sitter_php.binding",
        }

        def load_reader(module: str) -> object:
            if dependency := missing.get(module.rsplit(".", 1)[-1]):
                raise ModuleNotFoundError(f"No module named {dependency!r}", name=dependency)
            return SimpleNamespace(READS={"npm": ("express",)})

        readers = [SimpleNamespace(name=name) for name in (*missing, "available")]
        with (
            mock.patch.object(registry.pkgutil, "iter_modules", return_value=readers),
            mock.patch.object(registry.importlib, "import_module", side_effect=load_reader) as load,
        ):
            self.assertEqual(registry.declared(), {"npm": frozenset({"express"})})
            registry.declared.cache_clear()
            unrelated = ModuleNotFoundError(name="unrelated_dependency")
            load.side_effect = unrelated
            with self.assertRaises(ModuleNotFoundError) as raised:
                registry.declared()
            self.assertIs(raised.exception, unrelated)

    @staticmethod
    def _wheel_metadata(root: Path) -> Path:
        metadata = root / "gungye_wiki-0.10.0.dist-info"
        metadata.mkdir(parents=True)
        (metadata / "WHEEL").touch()
        (metadata / "METADATA").touch()
        return metadata

    def test_wheel_detection_requires_local_wheel_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            root = base / "target"
            root.mkdir()
            self.assertFalse(parser_packages.is_installed_wheel(root))
            metadata = self._wheel_metadata(root)
            self.assertTrue(parser_packages.is_installed_wheel(root))
            (root / ".git").touch()
            self.assertFalse(parser_packages.is_installed_wheel(root))
            (root / ".git").unlink()
            for name in ("WHEEL", "METADATA"):
                with self.subTest(name=name):
                    (metadata / name).unlink()
                    self.assertFalse(parser_packages.is_installed_wheel(root))
                    (metadata / name).touch()

    def test_wheel_detection_ignores_symlinked_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            metadata = self._wheel_metadata(base / "other")
            try:
                (base / metadata.name).symlink_to(metadata, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"cannot create a directory symlink: {exc}")
            self.assertFalse(parser_packages.is_installed_wheel(base))

    def test_package_setup_retires_the_legacy_shim_and_leaves_foreign_anc(self) -> None:
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(Path, "home", return_value=Path(folder).resolve()),
            mock.patch.object(gye, "_account_home", return_value=Path(folder).resolve()),
            mock.patch.object(cli, "ROOT", Path(folder) / ".local/lib/python3.12/site-packages"),
            mock.patch.object(sys, "argv", ["gye", "setup"]),
            redirect_stdout(io.StringIO()) as stdout,
        ):
            self._wheel_metadata(cli.ROOT)
            shim = legacy_shim()
            shim.parent.mkdir(parents=True)
            shim.write_text(f"# {LEGACY_SHIM_MARK}\n", encoding="utf-8")
            (Path.home() / ".config" / "anchorwiki").mkdir(parents=True)
            self.assertEqual(cli.main(), 0)
            self.assertFalse(shim.exists())
            output = stdout.getvalue()
            self.assertIn(f"ok installed launcher {Path('gye').absolute()}", output)
            self.assertIn(f"removed legacy anc shim {shim}", output)
            self.assertIn("legacy settings remain in ~/.config/anchorwiki", output)
            shim.write_bytes(b"foreign anc")
            self.assertEqual(cli.main(), 0)
            self.assertEqual(shim.read_bytes(), b"foreign anc")

    def test_package_setup_options(self) -> None:
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(cli, "ROOT", Path(folder)),
            mock.patch.object(cli, "_start") as start,
        ):
            self._wheel_metadata(Path(folder))
            for option, code, message in (
                ("--help", 0, "package-managed gye launcher"),
                ("--remove", 1, "uv tool uninstall gungye-wiki, pipx uninstall gungye-wiki, or pip uninstall gungye-wiki"),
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
            "hooks", "hooks.json", "gemini-extension.json", ".claude-plugin", ".codex-plugin", ".antigravity-plugin",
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

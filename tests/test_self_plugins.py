"""Tests for staging clean plugin bundles, syncing AI tool plugins, and self-update drift handling."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - isolated test settings
from kagkit.adapters import installation, plugin_sync  # noqa: E402
from scripts import self as self_cli  # noqa: E402


class TestStagePluginBundle(unittest.TestCase):
    def test_excludes_venv_git_caches_and_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "src"
            outside = base / "outside.txt"
            outside.write_text("secret", encoding="utf-8")
            (src / "kagkit").mkdir(parents=True)
            (src / "kagkit" / "__init__.py").write_text('__version__ = "1.0.0"\n', encoding="utf-8")
            (src / "scripts").mkdir()
            (src / "scripts" / "anc.py").write_text("", encoding="utf-8")
            (src / ".venv" / "bin").mkdir(parents=True)
            (src / ".venv" / "bin" / "python").symlink_to(outside)
            (src / ".git").mkdir()
            (src / ".git" / "config").write_text("", encoding="utf-8")
            (src / "__pycache__").mkdir()
            (src / "__pycache__" / "a.pyc").write_bytes(b"x")
            (src / "link.txt").symlink_to(outside)

            bundle = plugin_sync.stage_plugin_bundle(src, base / "stage")
            self.assertTrue((bundle / "kagkit" / "__init__.py").is_file())
            self.assertTrue((bundle / "scripts" / "anc.py").is_file())
            self.assertFalse((bundle / ".venv").exists())
            self.assertFalse((bundle / ".git").exists())
            self.assertFalse((bundle / "__pycache__").exists())
            self.assertFalse((bundle / "link.txt").exists())

    def test_respects_shipped_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "src"
            (src / "kagkit").mkdir(parents=True)
            (src / "kagkit" / "__init__.py").write_text('__version__ = "1.0.0"\n', encoding="utf-8")
            (src / "extra.txt").write_text("not shipped", encoding="utf-8")
            (src / installation.SHIPPED).write_text("kagkit/__init__.py\n../escape.txt\n", encoding="utf-8")

            bundle = plugin_sync.stage_plugin_bundle(src, base / "stage")
            self.assertTrue((bundle / "kagkit" / "__init__.py").is_file())
            self.assertFalse((bundle / "extra.txt").exists())


class TestSyncInstalledPlugins(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.source = self.base / "program" / "versions" / "1.2.0"
        (self.source / "kagkit").mkdir(parents=True)
        (self.source / "kagkit" / "__init__.py").write_text('__version__ = "1.2.0"\n', encoding="utf-8")
        self.plugins = [
            ("Antigravity", self.base / "agy-plugin", "1.1.0"),
            ("Claude Code", self.base / "claude-plugin", "1.1.0"),
            ("Codex", self.base / "codex-plugin", "1.1.0"),
            ("Gemini CLI", self.base / "gemini-plugin", "1.1.0"),
            ("Antigravity", self.source.resolve(), "1.1.0"),  # self must be skipped
        ]

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_dry_run_and_non_interactive_never_execute_commands(self) -> None:
        called: list[list[str]] = []
        with mock.patch.object(plugin_sync, "installed_plugins", return_value=self.plugins):
            for dry_run, interactive in ((True, True), (False, False)):
                results = plugin_sync.sync_installed_plugins(
                    self.source,
                    target_version="1.2.0",
                    dry_run=dry_run,
                    interactive=interactive,
                    resolve=lambda name: f"/bin/{name}",
                    runner=lambda argv: (called.append(argv) or (0, "", "")),
                )
                self.assertEqual(len(results), 4)
                self.assertTrue(all(r.status == "manual" and r.commands for r in results))
        self.assertEqual(called, [])

    def test_interactive_updates_all_four_tools_and_skips_self(self) -> None:
        called: list[list[str]] = []

        def fake_runner(argv: list[str]) -> tuple[int, str, str]:
            called.append(argv)
            return (1, "", "not installed") if argv[1:3] == ["plugin", "uninstall"] else (0, "ok", "")

        with mock.patch.object(plugin_sync, "installed_plugins", return_value=self.plugins):
            results = plugin_sync.sync_installed_plugins(
                self.source,
                target_version="1.2.0",
                interactive=True,
                resolve=lambda name: f"/bin/{name}",
                runner=fake_runner,
            )
        self.assertEqual([r.status for r in results], ["updated"] * 4)
        self.assertEqual([r.tool for r in results], ["Antigravity", "Claude Code", "Codex", "Gemini CLI"])
        self.assertTrue(any(cmd[:3] == ["/bin/agy", "plugin", "install"] for cmd in called))
        self.assertTrue(any(cmd[:4] == ["/bin/claude", "plugin", "update", "anchorwiki@anchorwiki-marketplace"] for cmd in called))
        self.assertTrue(any(cmd[:4] == ["/bin/codex", "plugin", "marketplace", "upgrade", "anchorwiki-marketplace"][:4] for cmd in called))
        self.assertTrue(any(cmd[:4] == ["/bin/gemini", "extensions", "update", "anchorwiki"] for cmd in called))


class TestSelfUpdateBehavior(unittest.TestCase):
    def test_ps_arg_translation_for_windows(self) -> None:
        self.assertEqual(self_cli._ps_args(("--latest",)), ["-Latest"])
        self.assertEqual(self_cli._ps_args(("--unpack-only", "1.2.3")), ["-UnpackOnly", "-Version", "1.2.3"])
        self.assertEqual(self_cli._ps_args(("1.2.3",)), ["-Version", "1.2.3"])

    def test_windows_install_invokes_ps1(self) -> None:
        seen: list[list[str]] = []

        def fake_run(cmd: list[str], **_: object) -> mock.Mock:
            seen.append(cmd)
            return mock.Mock(returncode=0, stdout="1.2.3\n", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "program"
            home.mkdir()
            with (
                mock.patch.object(os, "name", "nt"),
                mock.patch.object(self_cli, "on_path", side_effect=lambda name: "C:/pwsh.exe" if name == "pwsh" else None),
                mock.patch.object(self_cli.subprocess, "run", side_effect=fake_run),
            ):
                out = self_cli._install(home, "--latest")
        self.assertEqual(out, "1.2.3")
        self.assertEqual(seen[0][-2:], [str(self_cli.ROOT / "install.ps1"), "-Latest"])

    def test_automatic_update_reports_drifted_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "program"
            (home / "versions" / "1.0.0").mkdir(parents=True)
            (home / "versions" / "1.1.0").mkdir(parents=True)
            installation.set_auto(home, True)
            with (
                mock.patch.object(self_cli, "ROOT", home / "versions" / "1.0.0"),
                mock.patch.object(self_cli, "_install", side_effect=lambda _h, *a: "1.1.0" if a == ("--latest",) else ""),
                mock.patch.object(self_cli, "_drifted_plugins", return_value=["Antigravity (1.0.0 in ~/.gemini/config/plugins/anchorwiki)"]),
            ):
                said = self_cli._update(home, automatic=True)
            self.assertIn("anc self plugins", said)
            self.assertIn("Antigravity", said)

    def test_manual_update_no_plugins_prints_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "program"
            (home / "versions" / "1.0.0").mkdir(parents=True)
            (home / "versions" / "1.1.0").mkdir(parents=True)
            with (
                mock.patch.object(self_cli, "ROOT", home / "versions" / "1.0.0"),
                mock.patch.object(self_cli, "_install", side_effect=lambda _h, *a: "1.1.0" if a == ("--latest",) else ""),
                mock.patch.object(self_cli, "_drifted_plugins", return_value=["Claude Code (1.0.0 in ~/.claude/plugins/cache/anchorwiki)"]),
                mock.patch.object(self_cli, "sync_installed_plugins") as sync_mock,
            ):
                said = self_cli._update(home, automatic=False, sync_plugins=False)
            sync_mock.assert_not_called()
            self.assertIn("anc self plugins", said)

    def test_installation_lock_acquires_and_releases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with installation.only_one_update(home) as first:
                self.assertTrue(first)
                with installation.only_one_update(home) as second:
                    self.assertFalse(second)
            with installation.only_one_update(home) as third:
                self.assertTrue(third)


if __name__ == "__main__":
    unittest.main()

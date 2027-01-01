"""Tests for staging clean plugin bundles, syncing AI tool plugins, and self-update drift handling."""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - isolated test settings
from gungye_wiki.adapters import installation, plugin_sync  # noqa: E402
from gungye_wiki.adapters.program import LEGACY_SHIM_MARK, SHIM_MARK, installed_plugins, legacy_shim, shim_target  # noqa: E402
from scripts import gye, doctor  # noqa: E402
from scripts import self as self_cli  # noqa: E402


class TestStagePluginBundle(unittest.TestCase):
    def test_excludes_venv_git_caches_and_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "src"
            outside = base / "outside.txt"
            outside.write_text("secret", encoding="utf-8")
            (src / "gungye_wiki").mkdir(parents=True)
            (src / "gungye_wiki" / "__init__.py").write_text('__version__ = "1.0.0"\n', encoding="utf-8")
            (src / "scripts").mkdir()
            (src / "scripts" / "gye.py").write_text("", encoding="utf-8")
            (src / ".venv" / "bin").mkdir(parents=True)
            (src / ".venv" / "bin" / "python").symlink_to(outside)
            (src / "__pycache__").mkdir()
            (src / "__pycache__" / "a.pyc").write_bytes(b"x")
            (src / "link.txt").symlink_to(outside)

            def check(bundle: Path) -> None:
                self.assertTrue((bundle / "gungye_wiki" / "__init__.py").is_file())
                self.assertTrue((bundle / "scripts" / "gye.py").is_file())
                self.assertFalse((bundle / ".venv").exists())
                self.assertFalse((bundle / ".git").exists())
                self.assertFalse((bundle / "__pycache__").exists())
                self.assertFalse((bundle / "link.txt").exists())

            check(plugin_sync.stage_plugin_bundle(src, base / "stage"))

            # A clone gives its tracked files only, whatever lies beside them.
            (src / "notes-of-the-user.txt").write_text("mine", encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(src)], check=True)
            subprocess.run(["git", "-C", str(src), "add", "gungye_wiki", "scripts", "link.txt"], check=True)

            of_a_clone = plugin_sync.stage_plugin_bundle(src, base / "stage-of-a-clone")
            check(of_a_clone)
            self.assertFalse((of_a_clone / "notes-of-the-user.txt").exists())

    def test_respects_shipped_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "src"
            (src / "gungye_wiki").mkdir(parents=True)
            (src / "gungye_wiki" / "__init__.py").write_text('__version__ = "1.0.0"\n', encoding="utf-8")
            (src / "extra.txt").write_text("not shipped", encoding="utf-8")
            (src / installation.SHIPPED).write_text("gungye_wiki/__init__.py\n../escape.txt\n", encoding="utf-8")

            bundle = plugin_sync.stage_plugin_bundle(src, base / "stage")
            self.assertTrue((bundle / "gungye_wiki" / "__init__.py").is_file())
            self.assertFalse((bundle / "extra.txt").exists())


class TestSyncInstalledPlugins(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.source = self.base / "program" / "versions" / "1.2.0"
        (self.source / "gungye_wiki").mkdir(parents=True)
        (self.source / "gungye_wiki" / "__init__.py").write_text('__version__ = "1.2.0"\n', encoding="utf-8")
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
                    home_dir=self.base,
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
                home_dir=self.base,
                resolve=lambda name: f"/bin/{name}",
                runner=fake_runner,
            )
        self.assertEqual([r.status for r in results], ["updated"] * 4)
        self.assertEqual([r.tool for r in results], ["Antigravity", "Claude Code", "Codex", "Gemini CLI"])
        self.assertTrue(any(cmd[:3] == ["/bin/agy", "plugin", "install"] for cmd in called))
        self.assertTrue(any(cmd[:4] == ["/bin/claude", "plugin", "update", "gungye-wiki@gungye-wiki-marketplace"] for cmd in called))
        self.assertTrue(any(cmd[:4] == ["/bin/codex", "plugin", "marketplace", "add"] for cmd in called))
        self.assertTrue(any(cmd[:4] == ["/bin/codex", "plugin", "add", "--enable"] for cmd in called))
        self.assertTrue(any(cmd[:4] == ["/bin/gemini", "extensions", "install", str(self.source)] or cmd[:3] == ["/bin/gemini", "extensions", "install"] for cmd in called))
        self.assertTrue(any("--consent" in cmd and "--skip-settings" in cmd for cmd in called if cmd[0] == "/bin/gemini" and "install" in cmd))


class TestAFailedUpdateOfAPlugin(unittest.TestCase):
    def test_the_old_codex_plugin_and_its_entry_are_put_back(self) -> None:
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / ".codex"
        old = home / "plugins" / "cache" / "gungye-wiki"
        old.mkdir(parents=True)
        (old / "plugin.json").write_text("old", encoding="utf-8")
        (home / "config.toml").write_text("on\n", encoding="utf-8")

        def run(argv: list[str]) -> tuple[int, str, str]:
            if "remove" in argv:
                shutil.rmtree(old)
                (home / "config.toml").write_text("", encoding="utf-8")
            return (1, "", "no network") if "add" in argv else (0, "", "")

        why = plugin_sync._replace("Codex", old, plugin_sync.plugin_commands("Codex", home, resolve=lambda name: name), run)
        self.assertEqual(why, "no network; the old one was put back")
        self.assertEqual((old / "plugin.json").read_text(encoding="utf-8"), "old")
        self.assertEqual((home / "config.toml").read_text(encoding="utf-8"), "on\n")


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

    def test_install_sets_skip_plugins_env(self) -> None:
        seen_env: dict[str, str] = {}

        def fake_run(_cmd: list[str], env: dict[str, str], **_: object) -> mock.Mock:
            seen_env.update(env)
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "program"
            home.mkdir()
            with (
                mock.patch.object(self_cli, "windows_shells", return_value=False),
                mock.patch.object(self_cli, "on_path", side_effect=lambda name: "/bin/sh" if name == "sh" else None),
                mock.patch.object(self_cli.subprocess, "run", side_effect=fake_run),
            ):
                self_cli._install(home, "1.2.3")
        self.assertEqual(seen_env.get("GUNGYE_WIKI_SKIP_PLUGINS"), "1")

    def test_automatic_update_reports_drifted_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "program"
            (home / "versions" / "1.0.0").mkdir(parents=True)
            (home / "versions" / "1.1.0").mkdir(parents=True)
            installation.set_auto(home, True)
            with (
                mock.patch.object(self_cli, "ROOT", home / "versions" / "1.0.0"),
                mock.patch.object(self_cli, "_install", side_effect=lambda _h, *a: "1.1.0" if a == ("--latest",) else ""),
                mock.patch.object(self_cli, "_drifted_plugins", return_value=["Antigravity (1.0.0 in ~/.gemini/config/plugins/gungye-wiki)"]),
            ):
                said = self_cli._update(home, automatic=True)
            self.assertIn("gye self plugins", said)
            self.assertIn("Antigravity", said)

    def test_manual_update_no_plugins_prints_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "program"
            (home / "versions" / "1.0.0").mkdir(parents=True)
            (home / "versions" / "1.1.0").mkdir(parents=True)
            with (
                mock.patch.object(self_cli, "ROOT", home / "versions" / "1.0.0"),
                mock.patch.object(self_cli, "_install", side_effect=lambda _h, *a: "1.1.0" if a == ("--latest",) else ""),
                mock.patch.object(self_cli, "_drifted_plugins", return_value=["Claude Code (1.0.0 in ~/.claude/plugins/cache/gungye-wiki)"]),
                mock.patch.object(self_cli, "sync_installed_plugins") as sync_mock,
            ):
                said = self_cli._update(home, automatic=False, sync_plugins=False)
            sync_mock.assert_not_called()
            self.assertIn("gye self plugins", said)

    def test_installation_lock_acquires_and_releases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with installation.only_one_update(home) as first:
                self.assertTrue(first)
                with installation.only_one_update(home) as second:
                    self.assertFalse(second)
            with installation.only_one_update(home) as third:
                self.assertTrue(third)

    def test_installed_home_and_latest_version_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            custom_home = base / "custom"
            versions = custom_home / "program" / "versions"
            for ver, shipped, has_self in (
                ("0.8.0", True, True),
                ("0.9.1", True, True),
                ("0.10.0", False, True),
                ("0.11.0", True, False),
            ):
                folder = versions / ver
                (folder / "scripts").mkdir(parents=True)
                if shipped:
                    (folder / installation.SHIPPED).write_text("scripts/self.py\n", encoding="utf-8")
                if has_self:
                    (folder / "scripts" / "self.py").write_text("", encoding="utf-8")
            self.assertEqual(installation.latest_version_dir(custom_home / "program"), versions / "0.9.1")
            self.assertEqual(installation.installed_home({"GUNGYE_WIKI_HOME": str(custom_home)}), custom_home / "program")
            self.assertIsNone(installation.installed_home({"GUNGYE_WIKI_HOME": "relative/path"}))
            self.assertIsNone(installation.installed_home({}, home_dir=base / "empty"))

    def test_plugin_gye_start_shows_news_and_triggers_due_update(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            program = base / "program"
            target = program / "versions" / "1.2.0"
            (target / "scripts").mkdir(parents=True)
            (target / installation.SHIPPED).write_text("scripts/self.py\n", encoding="utf-8")
            (target / "scripts" / "self.py").write_text("", encoding="utf-8")
            installation.tell_later(program, "Gungye Wiki updated to 1.2.0")
            installation.set_auto(program, True)

            err = io.StringIO()
            with (
                mock.patch.object(gye, "ROOT", base / "plugin"),
                mock.patch.object(gye, "kind_of", return_value="plugin"),
                mock.patch.object(gye.installation, "home_of", return_value=None),
                mock.patch.object(gye.installation, "installed_home", return_value=program),
                mock.patch.object(gye.installation, "latest_version_dir", return_value=target),
                mock.patch.object(gye, "main", return_value=0),
                mock.patch.object(gye.subprocess, "Popen") as popen_mock,
                redirect_stderr(err),
            ):
                code = gye._start(["ask", "hello"])
            self.assertEqual(code, 0)
            self.assertIn("Gungye Wiki updated to 1.2.0", err.getvalue())
            popen_mock.assert_called_once()
            self.assertEqual(popen_mock.call_args.args[0][-3:], [str(target / "scripts" / "self.py"), "update", "--automatic"])

            with (
                mock.patch.object(gye, "kind_of", return_value="clone"),
                mock.patch.object(gye.installation, "home_of", return_value=None),
                mock.patch.object(gye.installation, "installed_home") as home_mock,
                mock.patch.object(gye, "main", return_value=0),
            ):
                self.assertEqual(gye._start(["ask", "hello"]), 0)
            home_mock.assert_not_called()

    def test_plugin_self_delegates_to_installed_home_and_prefers_newer_for_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            program = base / "program"
            target = program / "versions" / "9.9.9"
            (target / "scripts").mkdir(parents=True)
            (target / installation.SHIPPED).write_text("scripts/self.py\n", encoding="utf-8")
            (target / "scripts" / "self.py").write_text("", encoding="utf-8")

            with (
                mock.patch.object(self_cli, "kind_of", return_value="plugin"),
                mock.patch.object(self_cli.installation, "home_of", return_value=None),
                mock.patch.object(self_cli.installation, "installed_home", return_value=program),
                mock.patch.object(self_cli.installation, "latest_version_dir", return_value=target),
                mock.patch.object(self_cli.subprocess, "run", return_value=mock.Mock(returncode=0)) as run_mock,
            ):
                self.assertEqual(self_cli.main(["update"]), 0)
            self.assertEqual(run_mock.call_args.args[0][-2:], [str(target / "scripts" / "self.py"), "update"])

            with (
                mock.patch.object(self_cli, "kind_of", return_value="plugin"),
                mock.patch.object(self_cli, "__version__", "0.1.0"),
                mock.patch.object(self_cli.installation, "installed_home", return_value=program),
                mock.patch.object(self_cli.installation, "latest_version_dir", return_value=target),
                mock.patch.object(self_cli, "_plugins", return_value=0) as plugins_mock,
            ):
                self.assertEqual(self_cli.main(["plugins", "--dry-run"]), 0)
            plugins_mock.assert_called_once_with(target, "9.9.9", dry_run=True, include_matching=False)

    def test_uninstall_removes_cmd_shim_on_windows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            user_home = base / "home"
            program = base / "program"
            ver_dir = program / "versions" / "1.0.0"
            ver_dir.mkdir(parents=True)
            (ver_dir / installation.SHIPPED).write_text("", encoding="utf-8")
            shim = user_home / ".local" / "bin" / "gye.cmd"
            shim.parent.mkdir(parents=True)
            shim.write_text(f'@rem {SHIM_MARK}\r\n@uv run --project "{ver_dir}" "{ver_dir / "scripts" / "gye.py"}" %*\r\n', encoding="utf-8")
            out = io.StringIO()
            with (
                mock.patch.object(self_cli, "windows_shells", return_value=True),
                mock.patch.object(Path, "home", return_value=user_home),
                redirect_stdout(out),
            ):
                code = self_cli._uninstall(program)
            self.assertEqual(code, 0)
            self.assertFalse(shim.exists())

    def test_doctor_plugins_suggests_self_plugins_and_flags_missing_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            missing_dir = base / "claude-old"
            (missing_dir / "hooks").mkdir(parents=True)
            (missing_dir / "hooks" / "hooks.json").write_text('{"hooks": "guard.py"}\n', encoding="utf-8")

            wired_dir = base / "agy-ok"
            (wired_dir / "agent-src" / "hooks").mkdir(parents=True)
            (wired_dir / "agent-src" / "hooks" / "session_start.py").write_text("", encoding="utf-8")
            (wired_dir / "agent-src" / "hooks" / "skill_hint.py").write_text("", encoding="utf-8")
            (wired_dir / "hooks.json").write_text('{"a": "session_start.py", "b": "skill_hint.py"}\n', encoding="utf-8")

            doc = doctor.Doctor.__new__(doctor.Doctor)
            doc.gye = "gye"
            with mock.patch.object(doctor, "installed_plugins", return_value=[("Claude Code", missing_dir, "0.1.0"), ("Antigravity", wired_dir, doctor.__version__)]):
                found = {one.about: one for one in doc.plugins()}
            self.assertIn("gye self plugins", found["plugins"].do)
            self.assertEqual(found["plugin hooks"].state, doctor.NOTE)
            self.assertIn("Claude Code", found["plugin hooks"].said)
            self.assertNotIn("Antigravity", found["plugin hooks"].said)
            self.assertIn("gye self plugins", found["plugin hooks"].do)

            with mock.patch.object(doctor, "installed_plugins", return_value=[("Antigravity", wired_dir, doctor.__version__)]):
                self.assertEqual(list(doc.plugins()), [])

    def test_install_scripts_mention_gye_self_plugins(self) -> None:
        self.assertIn("gye self plugins", (ROOT / "install.sh").read_text(encoding="utf-8"))
        self.assertIn("gye self plugins", (ROOT / "install.ps1").read_text(encoding="utf-8"))
        self.assertIn("self plugins --yes", (ROOT / "install.sh").read_text(encoding="utf-8"))
        self.assertIn("self plugins --yes", (ROOT / "install.ps1").read_text(encoding="utf-8"))

    def test_install_missing_stages_persistent_bundle_and_installs_codex_and_claude(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "program" / "versions" / "0.9.1"
            (src / "gungye_wiki").mkdir(parents=True)
            (src / "gungye_wiki" / "__init__.py").write_text('__version__ = "0.9.1"\n', encoding="utf-8")
            (src / "scripts").mkdir(parents=True)
            (src / "scripts" / "gye.py").write_text("", encoding="utf-8")
            user_home = base / "home"
            (user_home / ".claude").mkdir(parents=True)
            (user_home / ".codex").mkdir(parents=True)
            empty_home = base / "empty-home"
            empty_home.mkdir()
            cache = base / "cache"
            called: list[list[str]] = []

            def fake_run(argv: list[str]) -> tuple[int, str, str]:
                called.append(argv)
                return (0, "ok", "")

            existing = [("Antigravity", base / "agy-plugin", "0.9.1")]
            with mock.patch.object(plugin_sync, "installed_plugins", return_value=existing):
                # Missing plugin manifests (e.g. synthetic test archive) must install nothing.
                no_manifest = plugin_sync.sync_installed_plugins(
                    src,
                    target_version="0.9.1",
                    interactive=True,
                    install_missing=True,
                    home_dir=user_home,
                    cache_root=cache,
                    resolve=lambda name: f"/bin/{name}" if name in ("claude", "codex") else None,
                    runner=fake_run,
                )
                self.assertEqual(no_manifest, [])
                self.assertEqual(called, [])

                (src / "plugin.json").write_text("{}", encoding="utf-8")
                # Uninitialized tool homes stay untouched unless include_matching (--all) is requested.
                no_home = plugin_sync.sync_installed_plugins(
                    src,
                    target_version="0.9.1",
                    interactive=True,
                    install_missing=True,
                    home_dir=empty_home,
                    cache_root=cache,
                    resolve=lambda name: f"/bin/{name}" if name in ("claude", "codex") else None,
                    runner=fake_run,
                )
                self.assertEqual(no_home, [])
                self.assertEqual(called, [])

                # --only-installed behavior skips missing CLIs.
                skipped = plugin_sync.sync_installed_plugins(
                    src,
                    target_version="0.9.1",
                    interactive=True,
                    install_missing=False,
                    home_dir=user_home,
                    cache_root=cache,
                    resolve=lambda name: f"/bin/{name}",
                    runner=fake_run,
                )
                self.assertEqual(skipped, [])
                self.assertEqual(called, [])

                results = plugin_sync.sync_installed_plugins(
                    src,
                    target_version="0.9.1",
                    interactive=True,
                    install_missing=True,
                    home_dir=user_home,
                    cache_root=cache,
                    resolve=lambda name: f"/bin/{name}" if name in ("claude", "codex") else None,
                    runner=fake_run,
                )
            self.assertEqual([(r.tool, r.status) for r in results], [("Claude Code", "installed"), ("Codex", "installed")])
            bundle = cache / "plugin-bundle" / "gungye-wiki-plugin"
            self.assertTrue((bundle / "gungye_wiki" / "__init__.py").is_file())
            self.assertTrue(any(cmd[:4] == ["/bin/codex", "plugin", "add", "--enable"] and "hooks" in cmd for cmd in called))
            self.assertTrue(any(cmd[:4] == ["/bin/claude", "plugin", "install", "-y"] for cmd in called))

    def test_plugins_yes_flag_and_update_install_missing_even_without_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "program"
            (home / "versions" / "1.0.0").mkdir(parents=True)
            (home / "versions" / "1.1.0").mkdir(parents=True)
            with (
                mock.patch.object(self_cli, "ROOT", home / "versions" / "1.0.0"),
                mock.patch.object(self_cli, "_install", side_effect=lambda _h, *a: "1.1.0" if a == ("--latest",) else ""),
                mock.patch.object(self_cli, "_drifted_plugins", return_value=[]),
                mock.patch.object(self_cli, "somebody_there", return_value=False),
                mock.patch.object(self_cli, "somebody_sees", return_value=False),
                mock.patch.object(self_cli, "sync_installed_plugins", return_value=[]) as sync_mock,
            ):
                self_cli._update(home, automatic=False, sync_plugins=True)
            self.assertTrue(sync_mock.call_args.kwargs.get("install_missing"))
            self.assertTrue(sync_mock.call_args.kwargs.get("interactive"))

            with (
                mock.patch.object(self_cli, "somebody_there", return_value=False),
                mock.patch.object(self_cli, "somebody_sees", return_value=False),
                mock.patch.object(self_cli, "sync_installed_plugins", return_value=[]) as sync_mock,
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(self_cli._plugins(home / "versions" / "1.1.0", "1.1.0", dry_run=False, include_matching=False, only_installed=True, yes=True), 0)
            self.assertTrue(sync_mock.call_args.kwargs.get("interactive"))
            self.assertFalse(sync_mock.call_args.kwargs.get("install_missing"))

    def test_gemini_cli_home_ignores_settings_json_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            h = Path(tmp)
            (h / ".gemini").mkdir()
            (h / ".gemini" / "settings.json").write_text("{}", encoding="utf-8")
            self.assertFalse(plugin_sync._tool_home_exists("Gemini CLI", home=h, env={}))
            (h / ".gemini" / "extensions").mkdir()
            self.assertTrue(plugin_sync._tool_home_exists("Gemini CLI", home=h, env={}))

    def test_gemini_local_update_is_atomic_and_non_tty_install_returns_manual(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bundle = base / "bundle"
            bundle.mkdir()
            (bundle / "gemini-extension.json").write_text('{"version": "0.9.2"}\n', encoding="utf-8")
            ext_dir = base / "extensions" / "gungye-wiki"
            ext_dir.mkdir(parents=True)
            (ext_dir / "gemini-extension.json").write_text('{"version": "0.9.1"}\n', encoding="utf-8")
            # Non-local metadata (e.g. git install) must be refused rather than overwritten.
            (ext_dir / ".gemini-extension-install.json").write_text('{"source": "https://example.com/repo.git", "type": "git"}\n', encoding="utf-8")
            self.assertFalse(plugin_sync._is_local_gemini_install(ext_dir))
            self.assertIn("not a local-path install", plugin_sync._update_gemini_local_dir(ext_dir, bundle))
            # Pre-existing PID-named .old directory must never be deleted.
            stale_old = ext_dir.parent / f".old-gungye-wiki-{os.getpid()}"
            stale_old.mkdir()
            sentinel = stale_old / "keep.txt"
            sentinel.write_text("keep", encoding="utf-8")
            (ext_dir / ".gemini-extension-install.json").write_text('{"source": "old", "type": "local"}\n', encoding="utf-8")
            self.assertTrue(plugin_sync._is_local_gemini_install(ext_dir))
            self.assertEqual(plugin_sync._update_gemini_local_dir(ext_dir, bundle), "")
            self.assertTrue(sentinel.is_file())
            self.assertIn("0.9.2", (ext_dir / "gemini-extension.json").read_text(encoding="utf-8"))
            self.assertEqual(json.loads((ext_dir / ".gemini-extension-install.json").read_text(encoding="utf-8"))["source"], str(bundle))
            res = plugin_sync._sync_one(
                "Gemini CLI",
                Path("(not installed)"),
                "",
                plugin_sync.plugin_install_commands("Gemini CLI", bundle, resolve=lambda n: f"/bin/{n}"),
                dry_run=False,
                interactive=True,
                resolve=lambda n: f"/bin/{n}",
                runner=plugin_sync._default_runner,
                done_status="installed",
                has_tty=False,
            )
            self.assertEqual(res.status, "manual")
            self.assertIn("interactive terminal", res.detail)

    def test_staging_failure_fails_closed_for_marketplace_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "repo"
            src.mkdir()
            called: list[list[str]] = []

            def fake_run(argv: list[str]) -> tuple[int, str, str]:
                called.append(argv)
                return (0, "", "")

            installed = [
                ("Codex", base / "codex-plugin", "0.9.1"),
                ("Claude Code", base / "claude-plugin", "0.9.1"),
            ]
            with (
                mock.patch.object(plugin_sync, "installed_plugins", return_value=installed),
                mock.patch.object(plugin_sync, "persistent_plugin_bundle", side_effect=ValueError("staging rejected")),
            ):
                results = plugin_sync.sync_installed_plugins(
                    src,
                    target_version="0.9.2",
                    interactive=True,
                    home_dir=base,
                    resolve=lambda name: f"/bin/{name}",
                    runner=fake_run,
                )
            self.assertEqual([r.status for r in results], ["failed", "failed"])
            self.assertEqual(called, [])
            self.assertTrue(all("staging rejected" in r.detail for r in results))

    def test_gemini_local_update_keeps_backup_when_install_and_restore_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bundle = base / "bundle"
            bundle.mkdir()
            (bundle / "gemini-extension.json").write_text('{"version": "0.9.2"}\n', encoding="utf-8")
            ext_parent = base / "extensions"
            ext_dir = ext_parent / "gungye-wiki"
            ext_dir.mkdir(parents=True)
            (ext_dir / "gemini-extension.json").write_text('{"version": "0.9.1"}\n', encoding="utf-8")
            (ext_dir / ".gemini-extension-install.json").write_text('{"source": "old", "type": "local"}\n', encoding="utf-8")
            real_replace = os.replace
            calls = 0

            def failing_replace(src: os.PathLike[str] | str, dst: os.PathLike[str] | str) -> None:
                nonlocal calls
                calls += 1
                if calls == 1:
                    real_replace(src, dst)
                    return
                raise OSError("install failed" if calls == 2 else "restore failed")

            with mock.patch.object(plugin_sync.os, "replace", side_effect=failing_replace):
                why = plugin_sync._update_gemini_local_dir(ext_dir, bundle)
            self.assertEqual(calls, 3)
            self.assertIn("kept at", why)
            self.assertFalse(ext_dir.exists())
            self.assertEqual(list(ext_parent.glob(".stage-gungye-wiki-*")), [])
            kept_manifests = list(ext_parent.glob(".old-gungye-wiki-*/prev/gemini-extension.json"))
            self.assertEqual(len(kept_manifests), 1)
            self.assertIn("0.9.1", kept_manifests[0].read_text(encoding="utf-8"))



class TestRetiredIdentity(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.object(gye, "_account_home", return_value=self.home))
        self.enterContext(mock.patch.dict(os.environ, {
            "HOME": str(self.home), "USERPROFILE": str(self.home),
            "CLAUDE_CONFIG_DIR": "", "CODEX_HOME": "", "GEMINI_CLI_HOME": "",
        }))

    def test_setup_removes_only_the_marked_legacy_shim(self) -> None:
        shim = legacy_shim()
        shim.parent.mkdir(parents=True)
        (self.home / ".config" / "anchorwiki").mkdir(parents=True)
        shim.write_text(f'# {LEGACY_SHIM_MARK}\nexec uv run --project "/old" script.py "$@"\n', encoding="utf-8")
        self.assertIsNone(shim_target(shim))
        self.assertEqual(shim_target(shim, include_legacy=True), "/old")
        with mock.patch.object(gye, "on_path", return_value=None), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(gye._setup([]), 0)
            said = output.getvalue()
            self.assertIn("removed legacy anc shim", said)
            self.assertIn("copy knowledge-bases.toml and trusted-folders.txt", said)
            self.assertIn("only the files that exist", said)
            self.assertIn("directory with mode 700", said)
            self.assertIn("install -d -m 700 ~/.config/gungye-wiki", said)
            self.assertIn("copied files to mode 600", said)
            self.assertIn("run gye build --kb <name or path> before the first gye check", said)
            self.assertIn("gye self uninstall removes the installed Gungye Wiki program", said)
            self.assertIn("AI tool integrations and the current plugin bundle", said)
            self.assertIn("keeps the previous program", said)
            self.assertIn("both settings folders, the search and parser caches", said)
            self.assertFalse(shim.exists())
            shim.write_bytes(b"\x00foreign executable")
            self.assertEqual(gye._setup([]), 0)
            self.assertEqual(shim.read_bytes(), b"\x00foreign executable")

    def test_uninstall_from_clone_removes_orphaned_legacy_settings(self) -> None:
        settings = self.home / ".claude" / "settings.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps({"enabledPlugins": {
            "anchorwiki@anchorwiki-marketplace": True,
            "other@other": True,
        }}), encoding="utf-8")
        with mock.patch.object(self_cli.installation, "installed_home", return_value=None), redirect_stdout(io.StringIO()):
            self.assertEqual(self_cli.main(["uninstall"]), 0)
        self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), {"enabledPlugins": {"other@other": True}})

    def test_plugins_sync_retires_legacy_plugin_and_settings(self) -> None:
        from gungye_wiki.adapters.uninstall import collect_extras

        legacy = self.home / ".codex" / "plugins" / "anchorwiki"
        (legacy / "kagkit").mkdir(parents=True)
        (legacy / "kagkit" / "__init__.py").write_text('__version__ = "0.9.5"\n', encoding="utf-8")
        (legacy / "scripts").mkdir()
        (legacy / "scripts" / "anc.py").touch()
        self.assertEqual(installed_plugins(), [])
        config = self.home / ".codex" / "config.toml"
        config.write_text(
            'model = "keep"\n[plugins."anchorwiki@anchorwiki-marketplace"]\nenabled = true\n'
            '[marketplaces.anchorwiki-marketplace]\nsource = "/old"\n'
            '[plugins."gungye-wiki@gungye-wiki-marketplace"]\nenabled = true\n',
            encoding="utf-8",
        )
        shim = legacy_shim()
        shim.parent.mkdir(parents=True)
        shim.write_text(f"# {LEGACY_SHIM_MARK}\n", encoding="utf-8")
        hooks = config.with_name("hooks.json")
        kept = {"type": "command", "name": "other-hook"}
        hooks.write_text(json.dumps({"hooks": {"SessionStart": [{"hooks": [
            {"type": "command", "name": "anchorwiki-session"},
            {"type": "command", "name": "gungye-wiki-session"},
            kept,
        ]}]}}), encoding="utf-8")
        calls: list[list[str]] = []

        def run(argv: list[str]) -> tuple[int, str, str]:
            calls.append(argv)
            return 0, "", ""

        resolve = lambda name: f"/bin/{name}" if name == "codex" else None
        preview = collect_extras(dry_run=True, plugins=True, cache=False, lsp=False, config=False, resolve=resolve, runner=run)
        self.assertTrue(any("anchorwiki@anchorwiki-marketplace" in " ".join(item.manual) for item in preview))
        results = plugin_sync.sync_installed_plugins(
            ROOT, target_version="0.9.6", resolve=resolve, runner=run, cache_root=self.home / "cache",
        )
        self.assertTrue(any(item.status == "removed" for item in results))
        self.assertTrue(any(argv[-1] == "anchorwiki@anchorwiki-marketplace" for argv in calls))
        self.assertLess(next(i for i, argv in enumerate(calls) if argv[-1] == "gungye-wiki@gungye-wiki-marketplace"),
                        next(i for i, argv in enumerate(calls) if argv[-1] == "anchorwiki@anchorwiki-marketplace"))
        self.assertNotIn("anchorwiki", config.read_text(encoding="utf-8"))
        self.assertIn("gungye-wiki@", config.read_text(encoding="utf-8"))
        self.assertEqual(json.loads(hooks.read_text(encoding="utf-8"))["hooks"]["SessionStart"], [{"hooks": [kept]}])
        self.assertFalse(shim.exists())


if __name__ == "__main__":
    unittest.main()

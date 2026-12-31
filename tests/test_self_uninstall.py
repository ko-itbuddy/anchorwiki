"""Tests for expanded `gye self uninstall`: dry-run, shared settings protection, cache/LSP/config cleanup, KB preservation."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - isolated test settings
from gungye_wiki.adapters import installation, uninstall  # noqa: E402
from gungye_wiki.adapters.lsp.installer import RECEIPT  # noqa: E402
from gungye_wiki.adapters.program import SHIM_MARK  # noqa: E402
from gungye_wiki.adapters.vcs.push_hook import BESIDE, hook_text  # noqa: E402
from scripts import self as self_cli  # noqa: E402


class TestCleanSharedSettings(unittest.TestCase):
    def test_remove_lsp_skips_symlink_share_root_in_both_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            target = home / "target"
            target.mkdir()
            target.chmod(0o700)
            servers = target / "servers"
            servers.mkdir()
            servers.chmod(0o700)
            note = target / "keep"
            note.touch()
            note.chmod(0o600)
            root = home / "share"
            root.symlink_to(target, target_is_directory=True)
            with mock.patch.object(uninstall, "share_dir", return_value=root):
                for mode in (True, False):
                    with self.subTest(dry_run=mode):
                        outcomes = uninstall.remove_lsp(dry_run=mode, home_dir=home)
                        self.assertTrue(servers.is_dir())
                        self.assertTrue(note.is_file())
                        self.assertTrue(root.is_symlink())
                        self.assertEqual([outcome.status for outcome in outcomes], ["skipped"])
                        self.assertIn("symbolic link", outcomes[0].detail)

    def test_json_settings_removes_only_gungye_wiki_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / "settings.json"
            original: dict[str, Any] = {
                "env": {"MY_TOOL": "1"},
                "enabledPlugins": {
                    "gungye-wiki@gungye-wiki-marketplace": True,
                    "other-plugin@other-marketplace": True,
                },
                "hooks": {
                    "PreToolUse": [
                        {
                            "matcher": "Bash|Read",
                            "hooks": [
                                {"type": "command", "command": "python3 /opt/gungye-wiki/agent-src/hooks/plugin_guard.py", "timeout": 10},
                                {"type": "command", "command": "/usr/local/bin/other-guard", "timeout": 5},
                            ],
                        },
                        {
                            "matcher": "Write",
                            "hooks": [
                                {"name": "gungye-wiki-guard", "type": "command", "command": "python3 /x/guard.py"},
                            ],
                        },
                    ],
                    "PostToolUse": [
                        {"matcher": "Edit", "hooks": [{"type": "command", "command": "echo keep"}]},
                    ],
                },
            }
            settings.write_text(json.dumps(original, indent=2), encoding="utf-8")

            preview = uninstall.clean_json_settings(settings, dry_run=True)
            self.assertIsNotNone(preview)
            assert preview is not None
            self.assertEqual(preview.status, "dry-run")
            self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), original)

            removed = uninstall.clean_json_settings(settings, dry_run=False)
            self.assertIsNotNone(removed)
            assert removed is not None
            self.assertEqual(removed.status, "removed")
            after = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual(after["env"], {"MY_TOOL": "1"})
            self.assertEqual(after["enabledPlugins"], {"other-plugin@other-marketplace": True})
            self.assertEqual(len(after["hooks"]["PreToolUse"]), 1)
            self.assertEqual(after["hooks"]["PreToolUse"][0]["hooks"], [{"type": "command", "command": "/usr/local/bin/other-guard", "timeout": 5}])
            self.assertEqual(after["hooks"]["PostToolUse"], original["hooks"]["PostToolUse"])

            # Running a second time finds nothing left to remove.
            self.assertIsNone(uninstall.clean_json_settings(settings, dry_run=False))

    def test_codex_config_removes_only_gungye_wiki_section(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.toml"
            cfg.write_text(
                'model = "gpt-5"\n\n'
                '[plugins."gungye-wiki@gungye-wiki-marketplace"]\n'
                "enabled = true\n\n"
                '[plugins."other@other"]\n'
                "enabled = true\n",
                encoding="utf-8",
            )
            preview = uninstall.clean_codex_config(cfg, dry_run=True)
            self.assertIsNotNone(preview)
            assert preview is not None
            self.assertEqual(preview.status, "dry-run")
            self.assertIn("gungye-wiki@gungye-wiki-marketplace", cfg.read_text(encoding="utf-8"))

            removed = uninstall.clean_codex_config(cfg, dry_run=False)
            self.assertIsNotNone(removed)
            assert removed is not None
            self.assertEqual(removed.status, "removed")
            after = cfg.read_text(encoding="utf-8")
            self.assertNotIn("gungye-wiki", after)
            self.assertIn('model = "gpt-5"', after)
            self.assertIn('[plugins."other@other"]', after)

    def test_codex_config_handles_inline_comments_and_json_preserves_custom_hook(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "config.toml"
            cfg.write_text(
                'model = "gpt-5"\n\n'
                '[plugins."gungye-wiki@gungye-wiki-marketplace"] # installed\n'
                "enabled = true\n\n"
                "[mcp_servers.personal] # keep me\n"
                'command = "npx"\n\n'
                "[[items]] # keep array too\n"
                'name = "x"\n',
                encoding="utf-8",
            )
            removed = uninstall.clean_codex_config(cfg, dry_run=False)
            self.assertIsNotNone(removed)
            after = cfg.read_text(encoding="utf-8")
            self.assertNotIn("gungye-wiki@gungye-wiki-marketplace", after)
            self.assertIn("[mcp_servers.personal] # keep me", after)
            self.assertIn('command = "npx"', after)
            self.assertIn("[[items]] # keep array too", after)

            settings = root / "settings.json"
            settings.write_text(
                json.dumps({
                    "hooks": {
                        "PreToolUse": [
                            {
                                "matcher": "Bash",
                                "hooks": [
                                    {"type": "command", "command": "/Users/me/gungye-wiki-tools/my-linter.sh"},
                                    {"type": "command", "command": "python3 /opt/gungye-wiki/agent-src/hooks/guard.py"},
                                ],
                            }
                        ]
                    }
                }),
                encoding="utf-8",
            )
            res = uninstall.clean_json_settings(settings, dry_run=False)
            self.assertIsNotNone(res)
            remaining = json.loads(settings.read_text(encoding="utf-8"))["hooks"]["PreToolUse"][0]["hooks"]
            self.assertEqual(remaining, [{"type": "command", "command": "/Users/me/gungye-wiki-tools/my-linter.sh"}])

            kb_dir = root / "my-kb"
            kb_dir.mkdir()
            (kb_dir / "kb.toml").write_text('[kb]\nname = "keep"\n', encoding="utf-8")
            refused = uninstall.remove_dir_safely("config", kb_dir, dry_run=False, home_dir=root / "home")
            self.assertEqual(refused.status, "failed")
            self.assertTrue((kb_dir / "kb.toml").is_file())

    def test_codex_marketplace_hooks_state_and_plugin_bundle_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            home = root / "home"
            codex = home / ".codex"
            codex.mkdir(parents=True)
            cfg = codex / "config.toml"
            cfg.write_text(
                'model = "gpt-5"\n\n'
                '[plugins."gungye-wiki@gungye-wiki-marketplace"]\n'
                "enabled = true\n\n"
                "[marketplaces.gungye-wiki-marketplace]\n"
                'source = "/tmp/plugin-bundle"\n\n'
                '[hooks.state."gungye-wiki@gungye-wiki-marketplace:SessionStart"]\n'
                "enabled = true\n\n"
                '[marketplaces.other]\n'
                'source = "/tmp/other"\n',
                encoding="utf-8",
            )
            hooks_json = codex / "hooks.json"
            hooks_json.write_text(
                json.dumps({
                    "hooks": {
                        "UserPromptSubmit": [
                            {
                                "hooks": [
                                    {"type": "command", "command": "python3 /opt/gungye-wiki/agent-src/hooks/plugin_hint.py"},
                                    {"type": "command", "command": "/usr/bin/keep-me"},
                                ]
                            }
                        ]
                    }
                }),
                encoding="utf-8",
            )
            cache = root / "cache"
            bundle = cache / "plugin-bundle" / "gungye-wiki-plugin"
            bundle.mkdir(parents=True)
            (bundle / "plugin.json").write_text("{}", encoding="utf-8")
            keep_cache = cache / "parsers-keep"
            keep_cache.mkdir(parents=True)

            json_files, toml_files = uninstall.shared_settings_candidates(home)
            self.assertIn(hooks_json, json_files)
            self.assertIn(cfg, toml_files)

            with (
                mock.patch.object(uninstall, "installed_plugins", return_value=[]),
                mock.patch.object(uninstall, "default_cache_dir", return_value=cache),
            ):
                outcomes = uninstall.collect_extras(dry_run=False, plugins=True, cache=False, lsp=False, config=False, home_dir=home)
            self.assertTrue(outcomes)
            after_toml = cfg.read_text(encoding="utf-8")
            self.assertNotIn("gungye-wiki", after_toml)
            self.assertIn("[marketplaces.other]", after_toml)
            after_hooks = json.loads(hooks_json.read_text(encoding="utf-8"))
            self.assertEqual(after_hooks["hooks"]["UserPromptSubmit"][0]["hooks"], [{"type": "command", "command": "/usr/bin/keep-me"}])
            self.assertFalse((cache / "plugin-bundle").exists())
            self.assertTrue(keep_cache.exists())


class TestSelfUninstallFlow(unittest.TestCase):
    def _build_layout(self, base: Path) -> dict[str, Path]:
        home = base / "home"
        share = home / ".local" / "share" / "gungye-wiki"
        program = share / "program"
        ver = program / "versions" / "1.0.0"
        ver.mkdir(parents=True)
        (ver / installation.SHIPPED).write_text("", encoding="utf-8")
        shim = home / ".local" / "bin" / "gye"
        shim.parent.mkdir(parents=True)
        shim.write_text(f'#!/bin/sh\n# {SHIM_MARK}\nexec uv run --project "{ver}" "{ver / "scripts" / "gye.py"}" "$@"\n', encoding="utf-8")

        cache = base / "cache"
        (cache / "parsers-abc").mkdir(parents=True)
        (cache / "parsers-abc" / "complete").write_text("", encoding="utf-8")

        lsp_dir = share / "servers" / "pyright" / "1.2.3"
        lsp_dir.mkdir(parents=True)
        (lsp_dir / RECEIPT).write_text("{}", encoding="utf-8")
        legacy = share / "typescript"
        legacy.mkdir()
        (legacy / RECEIPT).write_text("{}", encoding="utf-8")

        unknown_share = share / "user-notes"
        unknown_share.mkdir(parents=True)
        (unknown_share / "keep.txt").write_text("mine", encoding="utf-8")

        cfg = base / "config"
        cfg.mkdir(parents=True, mode=0o700)
        (cfg / "peers.json").write_text("[]", encoding="utf-8")

        kb = base / "my-wiki"
        kb.mkdir(parents=True)
        (kb / "kb.toml").write_text('[kb]\nname = "keep-me"\n', encoding="utf-8")

        second_kb = base / "other-wiki"
        second_kb.mkdir()
        (second_kb / "kb.toml").write_text('[kb]\nname = "other"\n', encoding="utf-8")
        for folder in (kb, second_kb):
            (folder / ".git" / "hooks").mkdir(parents=True)
        owned = second_kb / ".git" / "hooks" / "pre-push"
        sidecar = kb / ".git" / BESIDE
        for target in (owned, sidecar):
            target.write_text(hook_text(str(ROOT)), encoding="utf-8")
        foreign = kb / ".git" / "hooks" / "pre-push"
        foreign.write_text("#!/bin/sh\nexit 17\n", encoding="utf-8")
        registered = cfg / "knowledge-bases.toml"
        registered.write_text(
            f'[primary]\npath = {json.dumps(str(kb))}\n[secondary]\npath = {json.dumps(str(second_kb))}\n',
            encoding="utf-8",
        )
        registered.chmod(0o600)

        claude_settings = home / ".claude" / "settings.json"
        claude_settings.parent.mkdir(parents=True)
        claude_settings.write_text(json.dumps({"enabledPlugins": {"gungye-wiki@gungye-wiki-marketplace": True, "keep@x": True}}), encoding="utf-8")
        return {
            "home": home, "share": share, "program": program, "shim": shim,
            "cache": cache, "lsp": lsp_dir, "unknown_share": unknown_share,
            "cfg": cfg, "kb": kb, "claude_settings": claude_settings, "legacy": legacy,
            "owned": owned, "sidecar": sidecar, "foreign": foreign, "second_kb": second_kb,
        }

    def test_dry_run_all_and_kb_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._build_layout(Path(tmp).resolve())
            kb_hash = hashlib.sha256((paths["kb"] / "kb.toml").read_bytes()).hexdigest()
            called: list[list[str]] = []
            plugins = [("Antigravity", paths["home"] / ".gemini" / "config" / "plugins" / "gungye-wiki", "0.9.0")]

            def fake_run(argv: list[str]) -> tuple[int, str, str]:
                called.append(argv)
                return (0, "ok", "")

            def run_uninstall(**kw: object) -> tuple[int, str, str]:
                out, err = io.StringIO(), io.StringIO()
                with (
                    mock.patch.object(Path, "home", return_value=paths["home"]),
                    mock.patch.object(self_cli, "windows_shells", return_value=False),
                    mock.patch.object(uninstall, "default_cache_dir", return_value=paths["cache"]),
                    mock.patch.object(uninstall, "settings_dir", return_value=paths["cfg"]),
                    mock.patch.object(uninstall, "share_dir", return_value=paths["share"]),
                    mock.patch.object(uninstall, "installed_plugins", return_value=plugins),
                    mock.patch.object(self_cli, "collect_extras", wraps=lambda **options: uninstall.collect_extras(
                        **options, home_dir=paths["home"], resolve=lambda name: f"/bin/{name}"
                    )),
                    mock.patch("gungye_wiki.adapters.plugin_sync._default_runner", side_effect=fake_run),
                    mock.patch.object(self_cli, "somebody_there", return_value=False),
                    mock.patch.object(self_cli, "somebody_sees", return_value=False),
                    redirect_stdout(out),
                    redirect_stderr(err),
                ):
                    code = self_cli._uninstall(paths["program"], **kw)  # type: ignore[arg-type]
                return code, out.getvalue(), err.getvalue()

            # 1. Non-interactive --all without --yes must refuse and touch nothing.
            code, _, err = run_uninstall(cache=True, lsp=True, config=True, yes=False)
            self.assertEqual(code, 1)
            self.assertIn("--yes", err)
            self.assertTrue(paths["program"].exists())
            self.assertEqual(called, [])

            # 2. --dry-run previews everything and touches nothing.
            code, out, err = run_uninstall(dry_run=True, cache=True, lsp=True, config=True)
            self.assertEqual(code, 0, out + err)
            self.assertIn("would remove", out)
            self.assertIn("Preserved (never deleted)", out)
            for key in ("owned", "sidecar"):
                self.assertTrue(paths[key].exists())
                self.assertIn(str(paths[key]), out)
            self.assertNotIn(str(paths["foreign"]), out)
            self.assertTrue(paths["program"].exists())
            self.assertTrue(paths["cache"].exists())
            self.assertTrue(paths["cfg"].exists())
            self.assertEqual(called, [])

            # 3. --all --yes removes Gungye Wiki parts, leaves unknown share dir and KB untouched.
            code, out, _ = run_uninstall(cache=True, lsp=True, config=True, yes=True)
            self.assertEqual(code, 0, out)
            self.assertFalse(paths["program"].exists())
            self.assertFalse(paths["shim"].exists())
            self.assertFalse(paths["cache"].exists())
            self.assertFalse((paths["share"] / "servers").exists())
            self.assertFalse(paths["legacy"].exists())
            self.assertFalse(paths["owned"].exists())
            self.assertFalse(paths["sidecar"].exists())
            self.assertEqual(paths["foreign"].read_text(encoding="utf-8"), "#!/bin/sh\nexit 17\n")
            self.assertTrue((paths["second_kb"] / "kb.toml").exists())
            self.assertFalse(paths["cfg"].exists())
            self.assertTrue((paths["unknown_share"] / "keep.txt").is_file())
            self.assertEqual(hashlib.sha256((paths["kb"] / "kb.toml").read_bytes()).hexdigest(), kb_hash)
            after_claude = json.loads(paths["claude_settings"].read_text(encoding="utf-8"))
            self.assertEqual(after_claude["enabledPlugins"], {"keep@x": True})
            self.assertTrue(called)

    def test_partial_plugin_failure_reports_manual_commands_and_exits_1(self) -> None:
        outcomes = uninstall.uninstall_plugins(
            dry_run=False,
            resolve=lambda name: None,
            detected=[("Claude Code", Path("/tmp/fake-claude-plugin"), "0.9.0")],
        )
        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0].status, "failed")
        self.assertIn("not found on PATH", outcomes[0].detail)
        self.assertTrue(outcomes[0].manual)

    def test_busy_commands_lock_stops_uninstall_without_deleting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._build_layout(Path(tmp).resolve())
            with (
                mock.patch.object(Path, "home", return_value=paths["home"]),
                mock.patch.object(self_cli, "windows_shells", return_value=False),
                mock.patch.object(self_cli.installation, "home_of", return_value=paths["program"]),
                mock.patch.object(self_cli.installation, "no_command_runs") as lock_mock,
                redirect_stdout(io.StringIO()),
                redirect_stderr(err := io.StringIO()),
            ):
                lock_mock.return_value.__enter__.return_value = False
                code = self_cli.main(["uninstall", "--no-plugins"])
            self.assertEqual(code, 1)
            self.assertIn("another `gye` command is running", err.getvalue())
            self.assertTrue(paths["program"].exists())
            self.assertTrue(paths["shim"].exists())


if __name__ == "__main__":
    unittest.main()

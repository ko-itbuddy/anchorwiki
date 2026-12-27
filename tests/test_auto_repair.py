"""Tests for opt-in, zero-API-key local CLI auto-repair."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from kagkit.adapters import auto_repair


class AutoRepairTest(unittest.TestCase):
    def test_config_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / "settings"
            kb = Path(tmp) / "wiki"
            kb.mkdir()
            with (
                mock.patch.object(auto_repair, "settings_dir", return_value=settings),
                mock.patch.object(auto_repair, "make_settings_dir", side_effect=lambda: settings.mkdir(parents=True, exist_ok=True) or settings),
            ):
                self.assertFalse(auto_repair.is_auto_repair_enabled(kb))
                auto_repair.set_auto_repair(kb, True, cli="claude", model="sonnet")
                self.assertTrue(auto_repair.is_auto_repair_enabled(kb))
                listed = auto_repair.list_auto_repair()
                self.assertEqual(len(listed), 1)
                self.assertEqual(listed[0].cli, "claude")
                self.assertEqual(listed[0].model, "sonnet")
                with self.assertRaises(ValueError):
                    auto_repair.set_auto_repair(kb, True, cli="auto")
                with self.assertRaises(ValueError):
                    auto_repair.set_auto_repair(kb, True, cli="agy")
                with self.assertRaises(ValueError):
                    auto_repair.set_auto_repair(kb, True, cli="codex")
                auto_repair.set_auto_repair(kb, False)
                self.assertFalse(auto_repair.is_auto_repair_enabled(kb))

    def test_skips_when_nothing_to_repair(self) -> None:
        called = False

        def runner(argv: list[str], stdin_text: str, env: dict[str, str], cwd: str, timeout: int) -> tuple[int, str, str]:
            nonlocal called
            called = True
            return 0, "ok", ""

        res = auto_repair.run_auto_repair("/tmp/wiki", stale=0, fillable_gaps=0, cli="claude", runner=runner)
        self.assertFalse(res.ran)
        self.assertTrue(res.ok)
        self.assertFalse(called)

    def test_invokes_bound_cli_in_fixed_cwd_with_guard_env(self) -> None:
        seen: list[tuple[list[str], str, str | None, str]] = []

        def runner(argv: list[str], stdin_text: str, env: dict[str, str], cwd: str, timeout: int) -> tuple[int, str, str]:
            seen.append((argv, stdin_text, env.get("ANCHORWIKI_REPAIR_RUNNING"), cwd))
            return 0, "repaired 2", ""

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "program"
            kb = Path(tmp) / "my wiki"
            src = Path(tmp) / "app-src"
            root.mkdir()
            kb.mkdir()
            src.mkdir()
            with mock.patch.object(auto_repair, "on_path", side_effect=lambda name: f"/usr/bin/{name}"):
                res = auto_repair.run_auto_repair(
                    kb, stale=2, fillable_gaps=1, cli="claude", source_roots=[src], repo_root=root, runner=runner,
                )
                self.assertTrue(res.ran and res.ok and res.model == "sonnet")
                argv, stdin_text, flag, cwd = seen[-1]
                self.assertIn("--permission-mode", argv)
                self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
                self.assertIn("--tools", argv)
                self.assertIn("--allowedTools", argv)
                allowed = argv[argv.index("--allowedTools") + 1].split(",")
                for bare in ("Read", "Grep", "Glob"):
                    self.assertNotIn(bare, allowed)
                kb_norm = kb.resolve().as_posix().strip("/")
                src_norm = src.resolve().as_posix().strip("/")
                for tool in ("Read", "Grep", "Glob"):
                    self.assertIn(f"{tool}(//{kb_norm}/**)", allowed)
                    self.assertIn(f"{tool}(//{src_norm}/**)", allowed)
                self.assertEqual(flag, "1")
                self.assertEqual(cwd, str(root.resolve()))
                self.assertIn("anc review changed", stdin_text)
                self.assertIn("anc map", stdin_text)

                with self.assertRaises(ValueError):
                    auto_repair.run_auto_repair(kb, stale=1, fillable_gaps=0, cli="codex", repo_root=root, runner=runner)

    def test_rejects_unbound_or_missing_cli_without_fallback(self) -> None:
        with self.assertRaises(ValueError):
            auto_repair.run_auto_repair("/tmp/wiki", stale=1, fillable_gaps=0, cli="auto")
        with mock.patch.object(auto_repair, "on_path", return_value=None):
            res = auto_repair.run_auto_repair("/tmp/wiki", stale=1, fillable_gaps=0, cli="claude")
            self.assertFalse(res.ran)
            self.assertFalse(res.ok)
            self.assertIn("no fallback", res.note)

    def test_recursion_guard_skips_nested_run(self) -> None:
        with mock.patch.dict(os.environ, {"ANCHORWIKI_REPAIR_RUNNING": "1"}):
            res = auto_repair.run_auto_repair("/tmp/wiki", stale=3, fillable_gaps=2, cli="claude")
        self.assertFalse(res.ran)
        self.assertTrue(res.ok)
        self.assertIn("already inside", res.note)

    def test_waiting_words_triggers_jev_first_prompt_and_quotes_path(self) -> None:
        captured: list[str] = []

        def runner(argv: list[str], stdin_text: str, env: dict[str, str], cwd: str, timeout: int) -> tuple[int, str, str]:
            captured.append(stdin_text)
            return 0, "words updated", ""

        with mock.patch.object(auto_repair, "on_path", side_effect=lambda name: f"/usr/bin/{name}"):
            res = auto_repair.run_auto_repair(
                "/tmp/wiki's dir", stale=0, fillable_gaps=0, waiting_words=1, cli="claude", runner=runner,
            )
        self.assertTrue(res.ran and res.ok)
        self.assertIn("anc words", captured[0])
        self.assertIn("Jev", captured[0])
        self.assertIn("haiku", captured[0])
        self.assertIn("sonnet", captured[0])
        self.assertIn("private wikis stay out", captured[0])


if __name__ == "__main__":
    unittest.main()

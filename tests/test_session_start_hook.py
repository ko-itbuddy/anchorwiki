"""Tests for the read-only, zero-process, zero-network SessionStart hook."""

from __future__ import annotations

import importlib.util
import io
import json
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "agent-src" / "hooks" / "session_start.py"
_spec = importlib.util.spec_from_file_location("session_start", HOOK)
assert _spec and _spec.loader
session_start = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(session_start)


def _fake_copy(folder: Path, version: str) -> Path:
    (folder / "kagkit").mkdir(parents=True, exist_ok=True)
    (folder / "scripts").mkdir(parents=True, exist_ok=True)
    (folder / "kagkit" / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    (folder / "scripts" / "anc.py").write_text("# fake\n", encoding="utf-8")
    return folder


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _fake_stdin(data: bytes) -> object:
    return mock.MagicMock(buffer=io.BytesIO(data))


class TestSessionStartHook(unittest.TestCase):
    def test_drift_and_news_and_no_lessons(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            this_plugin = _fake_copy(home / ".gemini" / "config" / "plugins" / "anchorwiki", "0.8.3")
            _fake_copy(home / ".claude" / "plugins" / "cache" / "m" / "anchorwiki" / "0.8.1", "0.8.1")
            cli_dir = _fake_copy(home / ".local" / "share" / "anchorwiki" / "program" / "versions" / "0.8.2", "0.8.2")
            shim = home / ".local" / "bin" / ("anc.cmd" if session_start._WINDOWS else "anc")
            shim.parent.mkdir(parents=True)
            if session_start._WINDOWS:
                shim_text = f'@echo off\r\nREM anchorwiki shim, written by scripts/anc.py setup\r\nuv run --project "{cli_dir}" "{cli_dir}\\scripts\\anc.py" %*\r\n'
            else:
                shim_text = f'#!/bin/sh\n# anchorwiki shim, written by scripts/anc.py setup\nexec uv run --project "{cli_dir}" "{cli_dir}/scripts/anc.py" "$@"\n'
            shim.write_text(shim_text, encoding="utf-8")
            news = home / ".local" / "share" / "anchorwiki" / "program" / "news.txt"
            news.parent.mkdir(parents=True, exist_ok=True)
            news.write_text("Updated to 0.8.2\nRun anc self plugins\n", encoding="utf-8")
            before = _snapshot(home)

            with (
                mock.patch.object(subprocess, "run", side_effect=AssertionError("no subprocess")),
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no subprocess")),
                mock.patch.object(socket, "create_connection", side_effect=AssertionError("no network")),
                mock.patch.object(socket.socket, "connect", side_effect=AssertionError("no network")),
            ):
                parts = session_start.collect_parts(this_plugin, {}, plugin=True, home=home, env={})

            self.assertEqual(_snapshot(home), before, "SessionStart must never write or delete files")
            joined = "\n".join(parts)
            self.assertIn("0.8.3", joined)
            self.assertIn("anc CLI 0.8.2", joined)
            self.assertIn("Claude Code 0.8.1", joined)
            self.assertIn("anc self plugins", joined)
            self.assertIn("Updated to 0.8.2 | Run anc self plugins", joined)
            self.assertNotIn("lesson", joined.lower())

    def test_matching_versions_and_no_news_is_silent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            this_plugin = _fake_copy(home / ".gemini" / "config" / "plugins" / "anchorwiki", "0.9.0")
            _fake_copy(home / ".claude" / "plugins" / "cache" / "m" / "anchorwiki" / "0.9.0", "0.9.0")
            self.assertEqual(session_start.collect_parts(this_plugin, {}, plugin=True, home=home, env={}), [])

    def test_output_shape_per_tool(self) -> None:
        parts = ["AnchorWiki version drift: this copy is 0.9.0, while Claude Code 0.8.1 differ. Ask the user to run: anc self plugins"]
        agy_out = json.loads(session_start.render("agy", parts))
        self.assertLessEqual(set(agy_out), {"injectSteps", "terminationBehavior"})
        self.assertEqual(agy_out["injectSteps"], [{"systemMessage": {"systemMessage": parts[0]}}])
        for agent in ("claude", "codex", "gemini"):
            with self.subTest(agent=agent):
                out = json.loads(session_start.render(agent, parts))
                self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
                self.assertEqual(out["hookSpecificOutput"]["additionalContext"], parts[0])

    def test_the_wikis_are_told_once_and_only_in_a_session_that_anc_opened(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            place, env = Path(tmp), {"ANCHORWIKI_WIKIS": "AnchorWiki wikis:\n- backend"}
            for source, given, told in (
                ("startup", env, ["AnchorWiki wikis:\n- backend"]), ("clear", env, ["AnchorWiki wikis:\n- backend"]),
                (None, env, ["AnchorWiki wikis:\n- backend"]), ("resume", env, []), ("compact", env, []), ("startup", {}, []),
            ):
                with self.subTest(source=source, given=bool(given)):
                    data = {"source": source} if source else {}
                    self.assertEqual(session_start.collect_parts(place, data, plugin=True, home=place, env=given), told)

    def test_plugin_inside_clone_and_broken_input_stay_silent(self) -> None:
        with mock.patch.object(Path, "cwd", return_value=ROOT):
            for raw in (b"", b"not json", b"[]", b"\xff"):
                with self.subTest(raw=raw):
                    out = io.BytesIO()
                    with mock.patch.object(sys, "stdin", _fake_stdin(raw)), mock.patch.object(sys, "stdout", mock.MagicMock(buffer=out)):
                        self.assertEqual(session_start.main(["--agent", "agy", "--plugin"]), 0)
                    self.assertEqual(out.getvalue(), b"")
        out = io.BytesIO()
        payload = json.dumps({"cwd": str(ROOT)}).encode("utf-8")
        with mock.patch.object(sys, "stdin", _fake_stdin(payload)), mock.patch.object(sys, "stdout", mock.MagicMock(buffer=out)):
            self.assertEqual(session_start.main(["--agent", "claude", "--plugin"]), 0)
        self.assertEqual(out.getvalue(), b"")

    def test_symlink_version_file_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outside = _fake_copy(Path(tmp) / "outside", "9.9.9")
            target = Path(tmp) / "plugin"
            (target / "kagkit").mkdir(parents=True)
            (target / "scripts").mkdir(parents=True)
            (target / "kagkit" / "__init__.py").symlink_to(outside / "kagkit" / "__init__.py")
            (target / "scripts" / "anc.py").write_text("# fake\n", encoding="utf-8")
            self.assertEqual(session_start.read_version(target), "")

    def test_orphaned_claude_cache_folder_is_skipped(self) -> None:
        from kagkit.adapters import program

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            this_plugin = _fake_copy(home / ".gemini" / "config" / "plugins" / "anchorwiki", "0.8.3")
            old_claude = _fake_copy(home / ".claude" / "plugins" / "cache" / "m" / "anchorwiki" / "0.8.0", "0.8.0")
            orphan = old_claude / ".orphaned_at"
            orphan.write_text("1735200000\n", encoding="utf-8")

            with mock.patch.object(Path, "home", return_value=home):
                self.assertEqual(session_start.drift_notice(this_plugin, home, {}), "")
                found = [(tool, ver) for tool, _, ver in program.installed_plugins()]
                self.assertNotIn(("Claude Code", "0.8.0"), found)

            orphan.unlink()
            with mock.patch.object(Path, "home", return_value=home):
                self.assertIn("Claude Code 0.8.0", session_start.drift_notice(this_plugin, home, {}))
                found = [(tool, ver) for tool, _, ver in program.installed_plugins()]
                self.assertIn(("Claude Code", "0.8.0"), found)

    def test_folder_walk_limit_returns_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            this_plugin = _fake_copy(home / ".gemini" / "config" / "plugins" / "anchorwiki", "0.8.3")
            cache = home / ".claude" / "plugins" / "cache"
            for i in range(10):
                (cache / f"other-{i}").mkdir(parents=True)
            _fake_copy(cache / "m" / "anchorwiki" / "0.8.0", "0.8.0")

            with mock.patch.object(session_start, "MAX_FOLDERS", 5):
                self.assertIsNone(session_start.find_installed_plugins(home, {}))
                self.assertEqual(session_start.drift_notice(this_plugin, home, {}), "")
                self.assertEqual(session_start.collect_parts(this_plugin, {}, plugin=True, home=home, env={}), [])

    def test_zero_regex_imports(self) -> None:
        text = HOOK.read_text(encoding="utf-8")
        self.assertNotIn("import re", text)

    def test_maintainer_notice_fires_only_in_clone_and_warns_on_main(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp) / "repo"
            (clone / "agent-src" / "contributor").mkdir(parents=True)
            (clone / "agent-src" / "hooks").mkdir(parents=True)
            (clone / "agent-src" / "hooks" / "session_start.py").write_text("", encoding="utf-8")
            (clone / ".git").mkdir()
            (clone / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")

            self.assertEqual(session_start.maintainer_notice(clone, {}, plugin=False), "")
            for name in ("who-does-what", "change"):
                path = clone / ".claude/skills" / name / "SKILL.md"
                path.parent.mkdir(parents=True)
                path.touch()
            msg = session_start.maintainer_notice(clone, {"cwd": str(clone), "source": "startup"}, plugin=False)
            self.assertIn("do not commit directly on `main`", msg)
            self.assertIn("Project #7", msg)
            self.assertEqual(session_start.maintainer_notice(clone, {"cwd": str(clone), "source": "startup"}, plugin=True), "")
            self.assertEqual(session_start.maintainer_notice(clone, {"cwd": str(clone), "source": "resume"}, plugin=False), "")

            # Worktree `.git` pointer file.
            wt = Path(tmp) / "wt"
            (wt / "agent-src" / "contributor").mkdir(parents=True)
            (wt / "agent-src" / "hooks").mkdir(parents=True)
            (wt / "agent-src" / "hooks" / "session_start.py").write_text("", encoding="utf-8")
            real_gitdir = Path(tmp) / "gitdir"
            real_gitdir.mkdir()
            (real_gitdir / "HEAD").write_text("ref: refs/heads/release/0.9.1\n", encoding="utf-8")
            (wt / ".git").write_text(f"gitdir: {real_gitdir}\n", encoding="utf-8")
            for name in ("who-does-what", "change"):
                path = wt / ".claude/skills" / name / "SKILL.md"
                path.parent.mkdir(parents=True)
                path.touch()
            wt_msg = session_start.maintainer_notice(wt, {"cwd": str(wt), "source": "startup"}, plugin=False)
            self.assertIn("branch `release/0.9.1`", wt_msg)
            self.assertNotIn("do not commit directly", wt_msg)


if __name__ == "__main__":
    unittest.main()

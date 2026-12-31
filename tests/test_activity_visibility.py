"""Tests for JAO-style plugin attachment banner, live activity tracking, and elapsed time across CLIs."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - isolated settings
from gungye_wiki.adapters import activity_log  # noqa: E402
from gungye_wiki.domain.activity import (  # noqa: E402
    extract_kb_arg,
    format_activity_line,
    format_elapsed,
    format_ready_line,
    short_kb_label,
)

ROOT = Path(__file__).resolve().parents[1]


def _load_hook(name: str):
    path = ROOT / "agent-src" / "hooks" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"hook_{name}", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


session_start = _load_hook("session_start")
skill_hint = _load_hook("skill_hint")
activity = _load_hook("activity")


def _fake_plugin(folder: Path, version: str = "0.9.1") -> Path:
    (folder / "gungye_wiki").mkdir(parents=True, exist_ok=True)
    (folder / "scripts").mkdir(parents=True, exist_ok=True)
    (folder / "gungye_wiki" / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    (folder / "scripts" / "gye.py").write_text("# fake\n", encoding="utf-8")
    return folder


class TestActivityDomainAndLog(unittest.TestCase):
    def test_formatting_and_path_safe_kb_labels(self) -> None:
        self.assertEqual(format_elapsed(420), "0.4s")
        self.assertEqual(format_elapsed(12_340), "12.3s")
        self.assertEqual(format_elapsed(83_000), "1m23s")
        self.assertEqual(short_kb_label("@shop"), "@shop")
        self.assertEqual(short_kb_label("/some/private/path/my-wiki/kb"), "my-wiki")
        self.assertEqual(short_kb_label("C:\\Users\\x\\notes\\kb"), "notes")
        self.assertEqual(extract_kb_arg(["--kb", "/a/b/shop/kb", "query"]), "shop")
        self.assertEqual(extract_kb_arg(["--kb=@team"]), "@team")
        self.assertEqual(
            format_ready_line("0.9.1", 3, "shop", True),
            "Gungye Wiki 0.9.1 · 연결됨 · 위키 3개 (기본 @shop) · Jev 켜짐",
        )
        self.assertEqual(
            format_ready_line("0.9.1", 0, "", False),
            "Gungye Wiki 0.9.1 · 연결됨 · 등록된 위키 없음 · Jev 꺼짐",
        )
        self.assertEqual(
            format_activity_line("answer", "@shop", elapsed_ms=1200, ok=True, running=False),
            "Gungye Wiki · 질문 조회 (answer @shop) · 완료 · 1.2s",
        )
        self.assertEqual(
            format_activity_line("check", "shop", elapsed_ms=400, running=True),
            "Gungye Wiki ● 무결성 검사 (check shop) · 실행 중 · 0.4s",
        )

    def test_track_command_writes_running_then_done_and_failed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            with activity_log.track_command("check", ["--kb", "/x/y/shop/kb"], cache_dir=cache) as outcome:
                running = activity_log.read_current(cache)
                assert running is not None
                self.assertEqual(running["state"], "running")
                self.assertEqual(running["verb"], "check")
                self.assertEqual(running["kb"], "shop")
                outcome.ok = False
            finished = activity_log.read_current(cache)
            assert finished is not None
            self.assertEqual(finished["state"], "failed")
            self.assertFalse(finished["ok"])
            self.assertIsInstance(finished["elapsed_ms"], int)


class TestSessionStartBanner(unittest.TestCase):
    def test_ready_banner_and_render_shapes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            plugin = _fake_plugin(home / "plugin", "0.9.1")
            cfg = home / ".config" / "gungye-wiki"
            cfg.mkdir(parents=True)
            (cfg / "knowledge-bases.toml").write_text(
                '[shop]\npath = "/x/shop"\nid = "0123456789abcdef0123456789abcdef"\ntrust = false\n',
                encoding="utf-8",
            )
            (cfg / "defaults.toml").write_text('default = "shop"\n', encoding="utf-8")
            (cfg / "keyword-chooser.toml").write_text('use = "jev"\n', encoding="utf-8")

            banner = session_start.ready_banner(plugin, {"source": "startup"}, home=home, env={})
            self.assertEqual(banner, "Gungye Wiki 0.9.1 · 연결됨 · 위키 1개 (기본 @shop) · Jev 켜짐")
            self.assertEqual(session_start.ready_banner(plugin, {"source": "compact"}, home=home, env={}), "")
            self.assertEqual(session_start.ready_banner(plugin, {}, home=home, env={"GUNGYE_WIKI_QUIET": "1"}), "")

            claude_json = json.loads(session_start.render("claude", [], banner))
            self.assertEqual(claude_json, {"systemMessage": banner})
            codex_json = json.loads(session_start.render("codex", ["drift"], banner))
            self.assertEqual(codex_json["systemMessage"], banner)
            self.assertEqual(codex_json["hookSpecificOutput"]["additionalContext"], "drift")
            agy_json = json.loads(session_start.render("agy", [], banner))
            self.assertEqual(
                agy_json["injectSteps"],
                [{"systemMessage": {"systemMessage": "", "metadata": {"user_markdown": banner}}}],
            )


class TestActivityHook(unittest.TestCase):
    def _run_hook(self, module, argv: list[str], payload: dict[str, object], env: dict[str, str]) -> str:
        out = io.BytesIO()
        stdin = mock.MagicMock(buffer=io.BytesIO(json.dumps(payload).encode("utf-8")))
        stdout = mock.MagicMock(buffer=out, write=lambda text: out.write(text.encode("utf-8")))
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", stdout):
            self.assertEqual(module.main(argv), 0)
        return out.getvalue().decode("utf-8")

    def test_claude_and_codex_emit_system_message_and_ignore_non_gungye_wiki(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = {"GUNGYE_WIKI_CACHE_DIR": tmp}
            for agent in ("claude", "codex"):
                with self.subTest(agent=agent):
                    call_id = f"call-{agent}"
                    start_payload = {
                        "tool_name": "Bash",
                        "tool_use_id": call_id,
                        "tool_input": {"command": "gye answer --kb @shop '환불 정책'"},
                    }
                    with mock.patch.dict(os.environ, env):
                        activity.note_start(agent, start_payload)
                    raw = self._run_hook(activity, ["--agent", agent], start_payload, env)
                    parsed = json.loads(raw)
                    self.assertIn("Gungye Wiki · 질문 조회 (answer @shop) · 완료 · ", parsed["systemMessage"])
                    self.assertNotIn("환불 정책", parsed["systemMessage"])

                    noop = self._run_hook(
                        activity,
                        ["--agent", agent],
                        {"tool_name": "Bash", "tool_use_id": "other", "tool_input": {"command": "git status"}},
                        env,
                    )
                    self.assertEqual(noop, "")
                    # Unknown gye arg or unrelated repo scripts/build.py must be ignored.
                    for cmd in ("gye secrettoken", "python3 scripts/build.py"):
                        self.assertEqual(
                            self._run_hook(
                                activity,
                                ["--agent", agent],
                                {"cwd": tmp, "tool_name": "Bash", "tool_use_id": "skip", "tool_input": {"command": cmd}},
                                env,
                            ),
                            "",
                        )

    def test_agy_queues_in_post_tool_use_and_flushes_inline_in_pre_invocation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = {"GUNGYE_WIKI_CACHE_DIR": tmp}
            cid = "conv-123"
            start_payload = {
                "conversationId": cid,
                "cwd": tmp,
                "toolCall": {
                    "id": "tc-1",
                    "name": "run_command",
                    "args": {"CommandLine": "gye check --kb /tmp/my-wiki/kb"},
                },
            }
            with mock.patch.dict(os.environ, env):
                activity.note_start("agy", start_payload)
            post_out = self._run_hook(activity, ["--agent", "agy"], start_payload, env)
            self.assertEqual(json.loads(post_out), {})

            pre_out = self._run_hook(
                skill_hint,
                ["--agent", "agy", "--plugin"],
                {"conversationId": cid, "cwd": tmp, "invocationNum": 2, "lastUserInput": "ok"},
                env,
            )
            step = json.loads(pre_out)["injectSteps"][0]["systemMessage"]
            self.assertEqual(step["systemMessage"], "")
            self.assertIn("Gungye Wiki · 무결성 검사 (check my-wiki) · 완료 · ", step["metadata"]["user_markdown"])

            second = self._run_hook(
                skill_hint,
                ["--agent", "agy", "--plugin"],
                {"conversationId": cid, "cwd": tmp, "invocationNum": 3, "lastUserInput": "ok"},
                env,
            )
            self.assertEqual(second, "")

    def test_completion_does_not_bleed_across_different_kbs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = {"GUNGYE_WIKI_CACHE_DIR": tmp}
            act_dir = Path(tmp) / "activity"
            act_dir.mkdir(parents=True)
            (act_dir / "current.json").write_text(
                json.dumps({
                    "state": "failed",
                    "verb": "check",
                    "kb": "@other",
                    "finished_at": 9_999_999_999.0,
                    "elapsed_ms": 98765,
                    "ok": False,
                }),
                encoding="utf-8",
            )
            payload = {
                "tool_name": "Bash",
                "tool_use_id": "c-shop",
                "tool_input": {"command": "gye check --kb @shop"},
            }
            with mock.patch.dict(os.environ, env):
                activity.note_start("claude", payload)
            parsed = json.loads(self._run_hook(activity, ["--agent", "claude"], payload, env))
            self.assertIn("완료", parsed["systemMessage"])
            self.assertNotIn("98.8s", parsed["systemMessage"])

    def test_subagent_role_detected_and_zero_regex(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = {"GUNGYE_WIKI_CACHE_DIR": tmp}
            payload = {
                "tool_name": "Agent",
                "tool_use_id": "sub-1",
                "tool_input": {"subagent_type": "gungye-wiki:kb-reviewer", "prompt": "secret prompt"},
            }
            with mock.patch.dict(os.environ, env):
                activity.note_start("claude", payload)
            parsed = json.loads(self._run_hook(activity, ["--agent", "claude"], payload, env))
            self.assertIn("독립 검증 에이전트 (kb-reviewer)", parsed["systemMessage"])
            self.assertNotIn("secret prompt", parsed["systemMessage"])
        self.assertNotIn("import re", (ROOT / "agent-src" / "hooks" / "activity.py").read_text(encoding="utf-8"))
        self.assertNotIn("import re", (ROOT / "gungye_wiki" / "domain" / "activity.py").read_text(encoding="utf-8"))
        self.assertNotIn("import re", (ROOT / "gungye_wiki" / "adapters" / "activity_log.py").read_text(encoding="utf-8"))

    def test_cache_root_is_private_under_0002_umask(self) -> None:
        if not hasattr(os, "umask") or os.name == "nt":
            self.skipTest("POSIX umask only")
        from gungye_wiki.adapters.cache.view_cache import FolderViewCache

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kb_dir = root / "kb"
            kb_dir.mkdir()
            old = os.umask(0o002)
            try:
                c1 = root / "cache-log"
                with activity_log.track_command("query", ["--kb", "x"], cache_dir=c1):
                    pass
                self.assertEqual(c1.stat().st_mode & 0o077, 0)
                self.assertIsNotNone(FolderViewCache(c1 / "views", kb_dir, kb_dir).rows_folder())

                c2 = root / "cache-hook"
                with mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(c2)}):
                    activity._write_json(c2 / "activity" / "calls" / "c1.json", {"ok": True})
                self.assertEqual(c2.stat().st_mode & 0o077, 0)
                self.assertIsNotNone(FolderViewCache(c2 / "views", kb_dir, kb_dir).rows_folder())
            finally:
                os.umask(old)

    def test_maintainer_reminder_fires_only_inside_clone_without_plugin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp) / "repo"
            (clone / "agent-src" / "contributor").mkdir(parents=True)
            (clone / "agent-src" / "hooks").mkdir(parents=True)
            (clone / "agent-src" / "hooks" / "activity.py").write_text("", encoding="utf-8")
            env = {"GUNGYE_WIKI_CACHE_DIR": str(Path(tmp) / "cache")}
            payload: dict[str, object] = {"cwd": str(clone), "tool_name": "Bash", "tool_use_id": "git-1", "tool_input": {"command": "git commit -s -m test"}}
            self.assertEqual(self._run_hook(activity, ["--agent", "claude"], payload, env), "")
            path = clone / ".claude/skills/who-does-what/SKILL.md"
            path.parent.mkdir(parents=True)
            path.touch()
            raw = self._run_hook(activity, ["--agent", "claude"], payload, env)
            parsed = json.loads(raw)
            self.assertIn("Project #7", parsed["systemMessage"])
            self.assertIn("Project #7", parsed["hookSpecificOutput"]["additionalContext"])
            # Plugin mode must stay silent.
            self.assertEqual(self._run_hook(activity, ["--agent", "claude", "--plugin"], payload, env), "")
            # Outside a clone, git commit must stay silent.
            plain = {"cwd": tmp, "tool_name": "Bash", "tool_use_id": "git-2", "tool_input": {"command": "git commit -m x"}}
            self.assertEqual(self._run_hook(activity, ["--agent", "claude"], plain, env), "")


if __name__ == "__main__":
    unittest.main()

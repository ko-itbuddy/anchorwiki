"""Exercise lesson retrieval and conversation resets through the four hook adapters."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import ModuleType
from unittest import mock

import tests  # noqa: F401

from gungye_wiki.adapters import lesson_hook_store
from gungye_wiki.adapters.lessons_shown import claim_shown, clear_session_shown, shown_lately
from gungye_wiki.application.lesson_hook_uc import LessonHooks
from gungye_wiki.domain.lesson_files import new_lesson
from gungye_wiki.domain.lesson_list import LessonList, ListedFiles, as_json
from gungye_wiki.domain.lessons_shown import CLEARED, Shown, read_shown, written

HOOKS = Path(__file__).resolve().parents[1] / "agent-src" / "hooks"
AGENTS = ("claude", "codex", "gemini", "agy")
FILE = "src/refunds.py"
SENTENCE = "Keep the refund ledger append-only."
lessons = LessonHooks(lesson_hook_store.LocalLessonHookStore())


def _allow_bytes(agent: str, plugin: bool) -> bytes:
    if agent not in ("agy", "gemini"):
        return b""
    if plugin:
        return b'{"decision": "allow"}\n'
    return b'{"decision":"allow"}' + os.linesep.encode()


def _session_start() -> ModuleType:
    spec = importlib.util.spec_from_file_location("lesson_hook_session_start", HOOKS / "session_start.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _snapshot(home: Path) -> dict[str, bytes | None]:
    return {str(path.relative_to(home)): path.read_bytes() if path.is_file() else None for path in home.rglob("*")}


class TestLessonHooks(unittest.TestCase):
    def setUp(self) -> None:
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name).resolve()
        self.project = self.home / "project"
        self.project.mkdir()
        clone = self.project / ".git"
        clone.mkdir()
        self.config = self.home / "config"
        self.config.mkdir(mode=0o700)
        self.cache = self.home / "cache"
        self.index = self.cache / "lessons" / "index-cache.json"
        self.config_file = self.config / "lesson-places.json"
        self.source = self.home / "originals" / "lessons.md"
        self.source.parent.mkdir()
        self.lesson = new_lesson(SENTENCE, "The source of each transaction must be visible.", "2026-01-31",
                                 when="reconcile refund ledger", files=(FILE,))
        self.source.write_text(self.lesson.raw + "\n", encoding="utf-8")
        entry = ListedFiles("lessons", str(self.source.parent), "shop", clones=(str(clone),))
        self.config_file.write_text(as_json(LessonList(files=(entry,))), encoding="utf-8")
        self.config_file.chmod(0o600)
        self.env = {"GUNGYE_WIKI_CONFIG_DIR": str(self.config), "GUNGYE_WIKI_CACHE_DIR": str(self.cache),
                    "HOME": str(self.home), "USERPROFILE": str(self.home)}
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)

    def _run(self, hook: str, agent: str, data: dict[str, object], *extra: str) -> bytes:
        payload = {"cwd": str(self.project), **data}
        result = subprocess.run(
            [sys.executable, "-I", str(HOOKS / hook), "--agent", agent, *extra],
            input=json.dumps(payload).encode(), capture_output=True, cwd=self.project, check=False,
        )
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        return result.stdout

    def test_compact_notice_is_one_line_with_the_search_and_collect_does_not_write(self) -> None:
        session = _session_start()
        before = _snapshot(self.home)
        for source in ("startup", "resume", "compact", "clear"):
            with self.subTest(source=source), mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no process")):
                data = {"source": source, "cwd": str(self.project)}
                notice = "\n".join(session.collect_parts(HOOKS.parent.parent, data, plugin=True, home=self.home, env=self.env))
                said = [line for line in notice.splitlines() if " log lessons WORDS" in line]
                self.assertEqual(len(said), source in ("compact", "clear"), notice)
                self.assertNotIn(str(self.source), notice)
                self.assertEqual(_snapshot(self.home), before)
        self.assertEqual(lessons.compact_recovery_notice(str(self.home), str(self.home), self.env), "")
        self.config_file.unlink()
        self.assertEqual(lessons.compact_recovery_notice(str(self.project), str(self.home), self.env), "")

    def test_request_lesson_on_first_prompt_for_all_four_agents(self) -> None:
        for agent in AGENTS:
            with self.subTest(agent=agent):
                if agent == "agy":
                    data = {"conversationId": agent, "lastUserInput": "Help reconcile the refund ledger", "invocationNum": 0}
                    later = self._run("skill_hint.py", agent, {**data, "invocationNum": 1})
                    self.assertEqual(later, b"")
                else:
                    data = {"session_id": agent, "prompt": "Help reconcile the refund ledger"}
                out = json.loads(self._run("skill_hint.py", agent, data))
                context = (out["injectSteps"][0]["systemMessage"]["systemMessage"] if agent == "agy"
                           else out["hookSpecificOutput"]["additionalContext"])
                self.assertIn(SENTENCE, context)
                prompt_again = self._run("skill_hint.py", agent, data).decode()
                self.assertNotIn(SENTENCE, prompt_again)

    def _tool_data(self, agent: str, path: str, session: str) -> dict[str, object]:
        if agent == "agy":
            return {"conversationId": session, "toolCall": {"name": "write_to_file", "args": {"TargetFile": path}}}
        return {"session_id": session, "tool_name": "Write", "tool_input": {"file_path": path}}

    def test_allowed_tool_context_and_byte_identical_no_match_or_no_list(self) -> None:
        for mode in ((), ("--plugin",)):
            for agent in AGENTS:
                with self.subTest(agent=agent, mode=mode):
                    session = f"{agent}-{bool(mode)}"
                    raw = self._run("guard.py", agent, self._tool_data(agent, FILE, session), *mode)
                    out = json.loads(raw)
                    if agent == "agy":
                        self.assertEqual(out["decision"], "allow")
                        self.assertIn(SENTENCE, out["systemMessage"])
                    else:
                        output = out["hookSpecificOutput"]
                        self.assertEqual(output["hookEventName"], "BeforeTool" if agent == "gemini" else "PreToolUse")
                        self.assertNotIn("permissionDecision", output)
                        self.assertIn(SENTENCE, output["additionalContext"])
                    if agent == "gemini":
                        self.assertEqual(out["decision"], "allow")
                    unmatched = self._run("guard.py", agent, self._tool_data(agent, "elsewhere/other.py", session), *mode)
                    self.assertEqual(unmatched, _allow_bytes(agent, bool(mode)))
        self.config_file.unlink()
        for mode in ((), ("--plugin",)):
            for agent in AGENTS:
                with self.subTest(agent=agent, mode=mode):
                    out = self._run("guard.py", agent, self._tool_data(agent, FILE, "unseen"), *mode)
                    self.assertEqual(out, _allow_bytes(agent, bool(mode)))

    def test_shell_phrase_and_patch_paths_fit_but_read_tools_do_not(self) -> None:
        folder = str(self.project)
        self.assertIn(SENTENCE, lessons.lessons_for_tool("Bash", {"command": "reconcile refund ledger"}, folder, "shell-phrase"))
        self.assertIn(SENTENCE, lessons.lessons_for_tool("Bash", {"command": f"touch '{FILE}'"}, folder, "shell-file"))
        patch = f"*** Begin Patch\n*** Update File: {FILE}\n*** End Patch"
        self.assertIn(SENTENCE, lessons.lessons_for_tool("apply_patch", {"input": patch}, folder, "patch"))
        self.assertEqual(lessons.lessons_for_tool("Read", {"file_path": FILE}, folder, "read"), "")

    def test_index_cache_reuses_parse_then_refreshes_for_mtime_and_size(self) -> None:
        folder = str(self.project)
        self.assertIn(SENTENCE, lessons.lessons_for_tool("Edit", {"file_path": FILE}, folder, "before"))
        original_cache = self.index.read_bytes()
        with mock.patch.object(lesson_hook_store, "read_lessons", side_effect=AssertionError("expected a cached parse")):
            self.assertIn(SENTENCE, lessons.lessons_for_tool("Edit", {"file_path": FILE}, folder, "cached"))
        first = self.source.stat()
        changed = SENTENCE.replace("ledger", "record")
        self.source.write_text(self.lesson.raw.replace(SENTENCE, changed) + "\n", encoding="utf-8")
        new_mtime = first.st_mtime_ns + 2_000_000_000
        os.utime(self.source, ns=(first.st_atime_ns, new_mtime))
        self.assertEqual(self.source.stat().st_size, first.st_size)
        self.assertIn(changed, lessons.lessons_for_tool("Edit", {"file_path": FILE}, folder, "mtime"))
        current_cache = self.index.read_bytes()
        self.assertNotEqual(current_cache, original_cache)
        second = self.source.stat()
        longer = changed + " Preserve daily totals."
        self.source.write_text(self.lesson.raw.replace(SENTENCE, longer) + "\n", encoding="utf-8")
        os.utime(self.source, ns=(second.st_atime_ns, second.st_mtime_ns))
        self.assertIn(longer, lessons.lessons_for_tool("Edit", {"file_path": FILE}, folder, "size"))
        self.assertNotEqual(self.index.read_bytes(), current_cache)
        corrupt = json.loads(self.index.read_bytes())
        corrupt["files"][str(self.source)]["lessons"][0]["files"] = None
        self.index.write_text(json.dumps(corrupt), encoding="utf-8")
        self.assertIn(longer, lessons.lessons_for_tool("Edit", {"file_path": FILE}, folder, "corrupt"))

    def _conversations_told(self, source: str) -> int:
        """In how many of the two conversations of `source` the lesson came up."""
        return len({row.conversation for row in shown_lately(date.today())
                    if row.id == self.lesson.id and row.conversation in (source, f"other-{source}")})

    def test_compact_reset_preserves_other_sessions_and_redisplays_file_match(self) -> None:
        def edit(session: str) -> str:
            return lessons.lessons_for_tool("Edit", {"file_path": FILE}, str(self.project), session)

        for source in ("compact", "clear"):
            with self.subTest(source=source):
                self.assertIn(SENTENCE, edit(source))
                self.assertIn(SENTENCE, edit(f"other-{source}"))
                self.assertEqual(edit(source), "")
                self._run("session_start.py", "claude", {"source": "resume", "session_id": source})
                self.assertEqual(edit(source), "")
                out = self._run("session_start.py", "claude", {"source": source, "session_id": source})
                self.assertIn(" log lessons WORDS", json.loads(out)["hookSpecificOutput"]["additionalContext"])
                self.assertEqual(self._conversations_told(source), 2, "a cleared conversation was still told")
                self.assertIn(SENTENCE, edit(source))
                self.assertEqual(self._conversations_told(source), 2, "and is counted once")
                self.assertEqual(edit(source), "")
                self.assertEqual(edit(f"other-{source}"), "")

    def test_a_helper_called_like_the_mark_of_a_cleared_conversation_is_shown_again(self) -> None:
        today = date.today()
        self.assertEqual(claim_shown({"L1"}, today, "talk", "cleared"), {"L1"})
        clear_session_shown("talk")
        self.assertEqual(claim_shown({"L1"}, today, "talk", "cleared"), {"L1"})
        self.assertEqual({row.conversation for row in shown_lately(today) if row.id == "L1"}, {"talk"})

    def test_the_mark_of_a_cleared_conversation_is_read_as_it_was_written(self) -> None:
        marked = Shown("2026-01-31", "talk", CLEARED, "L1")
        self.assertEqual(read_shown(written([marked])), [marked])

    def test_apart_log_isolation_and_corrupt_config_fail_closed(self) -> None:
        apart_dir = self.home / "work-apart"
        apart_dir.mkdir()
        work_log = self.config / "work-log.toml"
        work_log.write_text(
            f'kb = "main"\n[[apart]]\nname = "corp"\nkb = "{(self.home / "corp-kb").as_posix()}"\nfolders = ["{apart_dir.as_posix()}"]\n',
            encoding="utf-8",
        )
        work_log.chmod(0o600)
        global_entry = ListedFiles("global", str(self.source.parent), "")
        self.config_file.write_text(as_json(LessonList(files=(global_entry,))), encoding="utf-8")
        self.assertEqual(lessons.lessons_for_tool("Edit", {"file_path": FILE}, str(apart_dir), "apart-empty"), "")
        apart_source = self.home / "apart-originals" / "lessons.md"
        apart_source.parent.mkdir()
        apart_text = "Keep apart lessons isolated."
        apart_lesson = new_lesson(apart_text, "Separate company log.", "2026-01-31", when="isolated check", files=(FILE,))
        apart_source.write_text(apart_lesson.raw + "\n", encoding="utf-8")
        apart_list = self.config / "lesson-places-apart.json"
        apart_list.write_text(json.dumps({"corp": json.loads(as_json(LessonList(files=(ListedFiles("corp", str(apart_source.parent), ""),))))}), encoding="utf-8")
        apart_list.chmod(0o600)
        got = lessons.lessons_for_tool("Edit", {"file_path": FILE}, str(apart_dir), "apart-ok")
        self.assertIn(apart_text, got)
        self.assertNotIn(SENTENCE, got)
        work_log.write_text("not = [valid toml", encoding="utf-8")
        self.assertEqual(lessons.lessons_for_tool("Edit", {"file_path": FILE}, str(self.project), "corrupt-log"), "")

    def test_revoked_trust_or_public_kb_silences_hook_reads(self) -> None:
        from gungye_wiki.adapters.vcs import trust as trust_mod

        kb = self.home / "log-kb"
        kb.mkdir()
        kb_id = "0" * 32
        private_toml = f'[kb]\nid = "{kb_id}"\nname = "log"\nvisibility = "private"\n'
        public_toml = f'[kb]\nid = "{kb_id}"\nname = "log"\nvisibility = "public"\n'
        (kb / "kb.toml").write_text(private_toml, encoding="utf-8")
        trusted = self.config / "trusted-folders.txt"
        trusted.write_text(
            trust_mod._line(self.source.parent.resolve(), trust_mod.lesson_fact(kb.resolve())) + "\n",
            encoding="utf-8",
        )
        trusted.chmod(0o600)
        entry = ListedFiles("lessons", str(self.source.parent), "shop", clones=(str(self.project / ".git"),))
        self.config_file.write_text(as_json(LessonList(kb=str(kb), files=(entry,))), encoding="utf-8")
        self.assertIn(SENTENCE, lessons.lessons_for_tool("Edit", {"file_path": FILE}, str(self.project), "trusted-private"))
        (kb / "kb.toml").write_text(public_toml, encoding="utf-8")
        self.assertEqual(lessons.lessons_for_tool("Edit", {"file_path": FILE}, str(self.project), "public-kb"), "")
        (kb / "kb.toml").write_text(private_toml, encoding="utf-8")
        trusted.unlink()
        self.assertEqual(lessons.lessons_for_tool("Edit", {"file_path": FILE}, str(self.project), "untrusted-kb"), "")

    def test_malformed_lesson_list_scalar_types_return_none(self) -> None:
        from gungye_wiki.domain.lesson_list import from_json

        bad = json.dumps({"form": 1, "files": [{"source": "s", "place": 123, "hidden": [], "clones": []}], "lines": []})
        self.assertIsNone(from_json(bad))
        bad_bool = json.dumps({"form": 1, "files": [{"source": "s", "place": "/a", "lessons": True, "hidden": [], "clones": []}], "lines": []})
        self.assertIsNone(from_json(bad_bool))

    @unittest.skipUnless(hasattr(os, "symlink"), "needs symlink support")
    def test_symlinked_shown_tsv_is_ignored(self) -> None:
        from gungye_wiki.adapters.lessons_shown import _safe_shown_file

        folder = self.cache / "lessons"
        folder.mkdir(parents=True, exist_ok=True)
        target = self.home / "victim.tsv"
        target.write_text("2026-01-31\ts\t\tl1\n", encoding="utf-8")
        link = folder / "shown.tsv"
        os.symlink(target, link)
        self.assertIsNone(_safe_shown_file())

"""The trigger table, the skill descriptions and the prompt hook agree."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.projection._frontmatter import parse_frontmatter  # noqa: E402
from gungye_wiki.adapters.projection._hook_command import hint_command  # noqa: E402
from gungye_wiki.application.skill_budget_uc import PROFILES  # noqa: E402

HOOK = ROOT / "agent-src" / "hooks" / "skill_hint.py"
SENTENCES = ROOT / "tests" / "fixtures" / "trigger_sentences.tsv"
_spec = importlib.util.spec_from_file_location("skill_hint", HOOK)
assert _spec and _spec.loader
skill_hint = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(skill_hint)


class TestSkillTriggers(unittest.TestCase):
    def setUp(self) -> None:
        self.table = skill_hint.load_table()

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.hook = self.root / "agent-src/hooks/skill_hint.py"
        self.hook.parent.mkdir(parents=True)
        self.hook.write_bytes(HOOK.read_bytes())
        (self.root / "agent-src/contributor").mkdir()
        (self.root / "agent-src/triggers.toml").write_bytes((HOOK.parent.parent / "triggers.toml").read_bytes())

    def run_hook(self, agent: str, raw: bytes) -> tuple[int, str]:
        done = subprocess.run([sys.executable, str(self.hook), "--agent", agent], input=raw, capture_output=True)
        return done.returncode, done.stdout.decode("utf-8")

    def install(self, folder: str, name: str) -> None:
        path = self.root / folder / "skills" / name / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.touch()

    def test_unprojected_clone_does_not_advertise_a_public_skill(self) -> None:
        raw = json.dumps({"prompt": "지도 채워 줘"}).encode()
        command = [sys.executable, str(self.hook), "--agent", "codex"]
        self.assertEqual(subprocess.check_output(command, input=raw), b"")
        self.install(".agents", "map")
        self.assertIn(b"`map`", subprocess.check_output(command, input=raw))

    def test_generic_issue_words_do_not_hide_contribute(self) -> None:
        self.install(".claude", "who-does-what")
        self.install(".claude", "contribute")
        for prompt in ("I want to open PR for issue 12", "이슈 12번 기여해서 PR 올리고 싶어", "open PR for issue 500", "I want to open a PR for issue 12."):
            with self.subTest(prompt=prompt):
                raw = json.dumps({"prompt": prompt}).encode()
                out = subprocess.check_output([sys.executable, str(self.hook)], input=raw)
                self.assertIn(b"`contribute`", out)

    def test_table_and_descriptions_hold_the_same_phrases(self) -> None:
        skills = {p.parent.name: p for p in (ROOT / "agent-src/skills").glob("*/skill.src.md")}
        self.assertEqual(set(self.table), set(skills))
        for name, path in skills.items():
            with self.subTest(skill=name):
                meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
                self.assertEqual(re.findall(r'"([^"]+)"', meta["description"]), [s for s in self.table[name]["say"] if s.isascii()])
                said = " ".join(self.table[name]["say"])
                self.assertRegex(said, r"[가-힣]")
                self.assertRegex(said, r"[a-z]")

    def test_said_phrases_pick_their_own_skill(self) -> None:
        for name, row in self.table.items():
            for phrase in row["say"]:
                with self.subTest(phrase=phrase):
                    self.assertEqual(skill_hint.pick_skill(phrase, self.table), name)

    def test_sentences_pick_the_expected_skill(self) -> None:
        rows = [line.split("\t") for line in SENTENCES.read_text(encoding="utf-8").splitlines() if line]
        self.assertGreater(len(rows), 30)
        self.assertIn("-", {expected for _, expected in rows})
        self.assertEqual({expected for _, expected in rows} - {"-"}, set(self.table))
        for sentence, expected in rows:
            with self.subTest(sentence=sentence):
                self.assertEqual(skill_hint.pick_skill(sentence, self.table) or "-", expected)

    def test_commands_long_messages_and_disabled_skills_give_no_hint(self) -> None:
        self.assertIsNone(skill_hint.pick_skill("/map 지도 채워", self.table))
        self.assertIsNone(skill_hint.pick_skill("지도 채워 " + "가" * 2000, self.table))
        self.assertIsNone(skill_hint.pick_skill("지도 채워", self.table, ["ma*"]))

    def test_output_shape_per_cli(self) -> None:
        for folder in (".claude", ".agents", ".gemini"):
            self.install(folder, "map")
        raw = json.dumps({"prompt": "지도 채워 줘"}, ensure_ascii=False).encode("utf-8")
        for agent, event in {"claude": "UserPromptSubmit", "codex": "UserPromptSubmit", "gemini": "BeforeAgent"}.items():
            with self.subTest(agent=agent):
                code, out = self.run_hook(agent, raw)
                self.assertEqual(code, 0)
                output = json.loads(out)["hookSpecificOutput"]
                self.assertEqual(output["hookEventName"], event)
                self.assertIn("`map`", output["additionalContext"])
        agy_raw = json.dumps({"lastUserInput": "지도 채워 줘", "invocationNum": 0}, ensure_ascii=False).encode("utf-8")
        code, out = self.run_hook("agy", agy_raw)
        self.assertEqual(code, 0)
        agy_out = json.loads(out)
        self.assertLessEqual(set(agy_out), {"injectSteps", "terminationBehavior"})
        self.assertIn("`map`", agy_out["injectSteps"][0]["systemMessage"]["systemMessage"])
        agy_follow = json.dumps({"lastUserInput": "지도 채워 줘", "invocationNum": 1}, ensure_ascii=False).encode("utf-8")
        self.assertEqual(self.run_hook("agy", agy_follow), (0, ""))

    def test_correction_hint_fires_without_work_log_toml(self) -> None:
        import os
        with tempfile.TemporaryDirectory() as tmp:
            raw = json.dumps({"lastUserInput": "아니 그게 아니라 테스트부터 돌려", "invocationNum": 0, "cwd": tmp}, ensure_ascii=False).encode("utf-8")
            env = {**os.environ, "GUNGYE_WIKI_CONFIG_DIR": str(Path(tmp) / "no-such-config-dir")}
            done = subprocess.run([sys.executable, str(HOOK), "--agent", "agy", "--plugin"], input=raw, capture_output=True, cwd=tmp, env=env)
        self.assertEqual(done.returncode, 0)
        msg = json.loads(done.stdout.decode("utf-8"))["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Learn at once", msg)

    def test_projections_register_the_hook(self) -> None:
        for path, event, agent in (
            (".claude/settings.json", "UserPromptSubmit", "claude"),
            (".codex/hooks.json", "UserPromptSubmit", "codex"),
            (".gemini/settings.json", "BeforeAgent", "gemini"),
        ):
            with self.subTest(path=path):
                hooks = json.loads((ROOT / path).read_text(encoding="utf-8"))["hooks"]
                commands = [h["command"] for group in hooks[event] for h in group["hooks"]]
                self.assertEqual(commands, [hint_command(agent)])
                self.assertEqual(skill_hint.EVENTS[agent], event)
        agy_hooks = json.loads((ROOT / ".agents/hooks.json").read_text(encoding="utf-8"))
        self.assertIn("PreInvocation", agy_hooks["kag-skill-hint"])
        self.assertIn("SessionStart", agy_hooks["kag-session-start"])

    def test_profiles_with_the_basic_skills_include_map_and_delete(self) -> None:
        for name in ("core", "connectors"):
            self.assertLessEqual({"map", "record", "delete"}, PROFILES[name] or set())

    def test_hook_never_blocks(self) -> None:
        for raw in (b"", b"not json", b"[]", b"\xff", b'{"prompt": null}', b'{"prompt": "hello"}'):
            with self.subTest(raw=raw):
                self.assertEqual(self.run_hook("claude", raw), (0, ""))

    def test_clone_maintainer_skill_hint_only_without_plugin_flag(self) -> None:
        raw = json.dumps({"prompt": "이슈랑 현황판 정리해줘"}).encode()
        self.assertEqual(self.run_hook("claude", raw), (0, ""))
        for name in ("who-does-what", "change", "release"):
            self.install(".claude", name)
        skills = self.root / ".claude/skills"
        self.assertEqual(skill_hint.pick_clone_skill("이슈랑 현황판 정리해줘", skills), "who-does-what")
        self.assertEqual(skill_hint.pick_clone_skill("죽은 코드랑 헥사곤 구조 확인해", skills), "change")
        self.assertEqual(skill_hint.pick_clone_skill("릴리즈 노트 준비해", skills), "release")
        self.assertIsNone(skill_hint.pick_clone_skill("/release", skills))
        code, out = self.run_hook("claude", raw)
        self.assertEqual(code, 0)
        self.assertIn("`who-does-what`", json.loads(out)["hookSpecificOutput"]["additionalContext"])
        done = subprocess.run([sys.executable, str(self.hook), "--agent", "claude", "--plugin"], input=raw, capture_output=True, cwd=self.root.parent)
        self.assertEqual((done.returncode, done.stdout), (0, b""))

    def test_clone_skill_hints_require_specific_phrases(self) -> None:
        phrases = {
            "who-does-what": ("현황판", "마일스톤", "프로젝트 보드", "project #7", "project board", "milestone"),
            "plan-release": ("plan a release",),
            "release": ("release note", "release gate", "tag v"),
            "contribute": ("ready_for_pr", "open pr", "submit pr"),
            "change": ("헥사곤", "죽은 코드", "데드 코드", "dead code", "hexagonal"),
        }
        skills = self.root / ".claude/skills"
        for name in phrases:
            self.install(".claude", name)
        for name, prompts in phrases.items():
            for prompt in prompts:
                with self.subTest(prompt=prompt):
                    self.assertEqual(skill_hint.pick_clone_skill(prompt, skills), name)
        for prompt in ("이슈 확인", "there is an issue here", "배포 환경", "아키텍처 설명", "기여 내역"):
            with self.subTest(prompt=prompt):
                self.assertIsNone(skill_hint.pick_clone_skill(prompt, skills))


if __name__ == "__main__":
    unittest.main()

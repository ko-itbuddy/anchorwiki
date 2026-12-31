"""Tests for pluggable readers (haiku/ollama/codex/agy/rule), collab adapters (herdr-core/herdr-cli/orca), models, and skillshare budget."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.collab.herdr_cli import HerdrCliCollabAdapter  # noqa: E402
from gungye_wiki.adapters.collab.herdr_core import HerdrCoreCollabAdapter  # noqa: E402
from gungye_wiki.adapters.collab.orca_cli import OrcaCollabAdapter  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.projection.agy_proj import AgyProjection  # noqa: E402
from gungye_wiki.adapters.projection.claude_proj import ClaudeProjection  # noqa: E402
from gungye_wiki.adapters.projection.codex_proj import CodexProjection  # noqa: E402
from gungye_wiki.adapters.reader.cli_reader import (  # noqa: E402
    AgyCliReaderAdapter,
    CodexCliReaderAdapter,
    HaikuCliReaderAdapter,
)
from gungye_wiki.adapters.reader.ollama_reader import OllamaReaderAdapter  # noqa: E402
from gungye_wiki.adapters.reader.rule_reader import RuleReaderAdapter  # noqa: E402


class TestReaderCollabSkillshare(unittest.TestCase):
    def test_ollama_and_cli_readers_swap_cleanly(self) -> None:
        captured: dict[str, object] = {}

        def fake_http(method: str, url: str, payload):
            captured["method"] = method
            captured["url"] = url
            captured["payload"] = payload
            return {"response": '{"summary":"요약문","keywords":["키워드1","키워드2"]}'}

        ol = OllamaReaderAdapter(model="qwen2.5:3b", vision_model="llava:7b", http_fn=fake_http)
        r_text = ol.read_document("제목", "본문 내용")
        self.assertEqual(r_text["backend"], "ollama")
        self.assertEqual(r_text["model"], "qwen2.5:3b")
        self.assertEqual(r_text["keywords"], ["키워드1", "키워드2"])

        r_img = ol.read_document("화면", "모달", image_bytes=b"\x89PNG")
        self.assertEqual(r_img["model"], "llava:7b")
        self.assertIn("images", captured["payload"])

        calls: list[list[str]] = []

        def fake_runner(argv: list[str], stdin_text: str):
            calls.append(argv)
            return 0, '{"summary":"ok","keywords":["k"]}', ""

        self.assertEqual(HaikuCliReaderAdapter(runner=fake_runner).read_document("t", "b")["model"], "haiku")
        self.assertEqual(calls[-1][:4], ["claude", "-p", "--model", "haiku"])

        self.assertEqual(
            CodexCliReaderAdapter(runner=fake_runner).read_document("t", "b")["model"],
            "gpt-5.1-codex-mini",
        )
        self.assertEqual(calls[-1][:4], ["codex", "exec", "-m", "gpt-5.1-codex-mini"])

        self.assertEqual(
            AgyCliReaderAdapter(runner=fake_runner).read_document("t", "b")["model"],
            "flash_lite",
        )
        self.assertEqual(calls[-1][:3], ["agy", "--model", "flash_lite"])

        rr = RuleReaderAdapter().read_document("환불 정책", "환불 정책은 결제 후 7일 이내에 가능하다.")
        self.assertEqual(rr["backend"], "rule")
        self.assertTrue(len(rr["keywords"]) >= 1)

    def test_collab_adapters_herdr_core_herdr_cli_orca(self) -> None:
        # herdr-core (window mode + headless fallback)
        hc_calls: list[list[str]] = []

        def hc_runner(argv: list[str], env: dict[str, str]):
            hc_calls.append(argv)
            if argv[:2] == ["herdr-app", "ls"]:
                return 0, json.dumps({"spaces": [{"id": "s1", "name": "kag", "folder": "/tmp/kag"}]}), ""
            if argv[:2] == ["hc", "get"]:
                return 0, json.dumps({"id": "t1", "status": "idle"}), ""
            return 0, "ok", ""

        hc = HerdrCoreCollabAdapter(runner=hc_runner, which_fn=lambda b: f"/bin/{b}")
        res = hc.open_space("kag", "/tmp/kag", agent_cli="claude", role="kb-reader", task="check")
        self.assertEqual(res["mode"], "window")
        self.assertEqual(res["tab"], "kb-reader·claude")
        self.assertIn("--focus", hc_calls[-1])
        self.assertIn("false", hc_calls[-1])
        self.assertEqual(hc.send_message("t1", "hi", wait=True)["wait_rc"], 0)
        self.assertEqual(hc.read_status("t1")["status"], "idle")

        # Headless fallback when herdr-app returns rc 2
        hc_head = HerdrCoreCollabAdapter(
            runner=lambda argv, env: (2, "", "no window") if argv[0] == "herdr-app" else (0, "{}", ""),
            which_fn=lambda b: f"/bin/{b}",
        )
        self.assertEqual(hc_head.open_space("kag", "/tmp/kag")["mode"], "headless")

        # herdr-cli scrubs ORCA_* env
        seen_envs: list[dict[str, str]] = []

        def hcli_runner(argv: list[str], env: dict[str, str]):
            seen_envs.append(env)
            return 0, json.dumps({"result": {"workspace": "w1", "tab": "tb1", "root_pane": "p1"}}), ""

        hcli = HerdrCliCollabAdapter(
            runner=hcli_runner,
            which_fn=lambda b: f"/bin/{b}",
            env={"PATH": "/usr/bin", "ORCA_SESSION": "leak"},
        )
        hcli.open_space("kag", "/tmp/kag", agent_cli="codex", role="kb-writer", task="run")
        self.assertTrue(all("ORCA_SESSION" not in e for e in seen_envs))

        # orca adapter
        orca_calls: list[list[str]] = []

        def orca_runner(argv: list[str], env: dict[str, str]):
            orca_calls.append(argv)
            return 0, json.dumps({"result": {"workspace": "ow1", "tab": "ot1", "root_pane": "op1"}}), ""

        orca = OrcaCollabAdapter(runner=orca_runner, which_fn=lambda b: f"/bin/{b}")
        orca.open_space("kag", "/tmp/kag", agent_cli="agy", role="kb-reviewer", task="audit")
        self.assertEqual(orca_calls[0][:3], ["orca", "workspace", "create"])
        self.assertIn("--no-focus", orca_calls[0])

    def test_default_models_projected_for_all_three_agents(self) -> None:
        agent_src = LocalFS(ROOT).load_agent_src()

        cl = ClaudeProjection().render(agent_src)
        self.assertEqual(json.loads(cl[".claude/settings.json"])["model"], "sonnet")
        self.assertIn("model: haiku", cl[".claude/agents/kb-reader.md"])
        self.assertIn("omitClaudeMd: true", cl[".claude/agents/kb-reader.md"])
        self.assertIn("model: sonnet", cl[".claude/agents/kb-reviewer.md"])

        cx = CodexProjection().render(agent_src)
        self.assertIn('model = "gpt-5.4"', cx[".codex/config.toml"])
        self.assertIn('model = "gpt-5.1-codex-mini"', cx[".codex/agents/kb-reader.toml"])
        self.assertIn('model = "gpt-5.4"', cx[".codex/agents/kb-reviewer.toml"])
        self.assertIn("include_instructions = false", cx[".codex/agents/kb-reader.toml"])

        ag = AgyProjection().render(agent_src)
        self.assertEqual(json.loads(ag[".agents/models.json"])["reader_model"], "flash_lite")
        self.assertIn("model: flash_lite", ag[".agents/agents/kb-reader.md"])
        self.assertIn("model: pro", ag[".agents/agents/kb-reviewer.md"])

    def test_skillignore_trims_projected_skills(self) -> None:
        agent_src = dict(LocalFS(ROOT).load_agent_src())
        agent_src[".skillignore"] = "figma-read\nconfluence-read\n"
        cl = ClaudeProjection().render(agent_src)
        self.assertNotIn(".claude/skills/figma-read/SKILL.md", cl)
        self.assertNotIn(".claude/skills/confluence-read/SKILL.md", cl)
        self.assertIn(".claude/skills/ask/SKILL.md", cl)


if __name__ == "__main__":
    unittest.main()

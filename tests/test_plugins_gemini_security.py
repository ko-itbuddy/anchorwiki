"""Tests for Gemini CLI adapter, installable plugin bundles, installer, and security audit."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.projection.gemini_proj import GeminiProjection  # noqa: E402
from kagkit.adapters.projection.plugin_proj import PluginProjection  # noqa: E402
from kagkit.adapters.reader.cli_reader import GeminiCliReaderAdapter  # noqa: E402
from kagkit.application.project_uc import project_agents  # noqa: E402


class TestPluginsGeminiSecurity(unittest.TestCase):
    def test_gemini_reader_and_projection(self) -> None:
        calls: list[list[str]] = []

        def fake_runner(argv: list[str], stdin_text: str):
            calls.append(argv)
            return 0, '{"summary":"ok","keywords":["k"]}', ""

        res = GeminiCliReaderAdapter(runner=fake_runner).read_document("t", "b")
        self.assertEqual(res["backend"], "gemini")
        self.assertEqual(res["model"], "gemini-2.5-flash-lite")
        self.assertEqual(calls[-1][:3], ["gemini", "-m", "gemini-2.5-flash-lite"])

        agent_src = LocalFS(ROOT).load_agent_src()
        rendered = GeminiProjection().render(agent_src)
        self.assertIn("GEMINI.md", rendered)
        self.assertIn(".gemini/settings.json", rendered)
        self.assertIn("gemini-extension.json", rendered)
        ext = json.loads(rendered["gemini-extension.json"])
        self.assertEqual(ext["name"], "anchorwiki")
        self.assertIn("gemini-2.5-flash-lite", rendered[".gemini/agents/kb-reader.md"])

    def test_plugin_projection_emits_claude_codex_and_agy_bundles(self) -> None:
        agent_src = LocalFS(ROOT).load_agent_src()
        rendered = PluginProjection().render(agent_src)
        self.assertIn(".claude-plugin/plugin.json", rendered)
        self.assertIn(".claude-plugin/marketplace.json", rendered)
        self.assertIn(".antigravity-plugin/plugin.json", rendered)
        self.assertNotIn("plugin.json", rendered)  # Codex would take it before .claude-plugin/plugin.json
        self.assertIn("rules/AGENTS.md", rendered)
        self.assertIn("agents/kb-reader.md", rendered)
        self.assertIn("skills/ask/SKILL.md", rendered)
        (plugin,) = json.loads(rendered[".claude-plugin/marketplace.json"])["plugins"]
        self.assertEqual(plugin["source"], "./")
        for needed in ("scripts/anc", "scripts/anc.py", "kagkit/__init__.py", "agent-src/hooks/guard.py", "agent-src/triggers.toml"):
            self.assertTrue((ROOT / plugin["source"] / needed).is_file(), needed)

    def test_a_skill_that_nobody_projects_is_found_at_the_top_too(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for name in ("agent-src", "skills"):
                shutil.copytree(ROOT / name, Path(folder) / name, ignore=shutil.ignore_patterns("__pycache__"))
            stray = Path(folder) / "skills" / "stray" / "SKILL.md"
            stray.parent.mkdir()
            stray.write_text("x", encoding="utf-8")
            done = project_agents(LocalFS(Path(folder)), [PluginProjection()], check_only=True)
        self.assertIn("extra: skills/stray/SKILL.md", done.diffs)

    def test_security_audit_passes_clean(self) -> None:
        cp = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "security_audit.py")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(cp.returncode, 0, f"{cp.stdout}\n{cp.stderr}")
        report = json.loads(cp.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["findings"], [])

    def test_install_print_modes_json(self) -> None:
        cp = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "install.py"), "--print-modes"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(cp.returncode, 0, f"{cp.stdout}\n{cp.stderr}")
        data = json.loads(cp.stdout)
        self.assertIn("modes", data)
        self.assertIn("context_mode_mcp_snippet", data["modes"])
        self.assertEqual(data["modes"]["plugin_mode"]["agy_plugin"], "agy plugin validate .")  # not strict: agy warns about files of other tools


if __name__ == "__main__":
    unittest.main()

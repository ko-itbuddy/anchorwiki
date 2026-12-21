"""Tests for agent-src projections (Claude Code, Codex CLI, Antigravity)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.projection.agy_proj import AgyProjection  # noqa: E402
from kagkit.adapters.projection.claude_proj import ClaudeProjection  # noqa: E402
from kagkit.adapters.projection.codex_proj import CodexProjection  # noqa: E402
from kagkit.application.project_uc import project_agents  # noqa: E402


class TestProjection(unittest.TestCase):
    def test_committed_projections_match_agent_src(self) -> None:
        fs = LocalFS(ROOT)
        projs = [ClaudeProjection(), CodexProjection(), AgyProjection()]
        res = project_agents(fs, projs, check_only=True)
        self.assertTrue(res.ok, res.diffs)
        self.assertGreaterEqual(res.files, 20)

    def test_hand_edit_drift_fails_check(self) -> None:
        fs = LocalFS(ROOT)
        agent_src = fs.load_agent_src()
        proj = ClaudeProjection()
        rendered = proj.render(agent_src)
        mutated = dict(rendered)
        mutated["CLAUDE.md"] = rendered["CLAUDE.md"] + "\nhand edited\n"
        diffs = proj.diff(rendered, mutated)
        self.assertTrue(any("CLAUDE.md" in d for d in diffs), diffs)

    def test_agy_rule_has_always_on_trigger_and_named_hook_group(self) -> None:
        fs = LocalFS(ROOT)
        rendered = AgyProjection().render(fs.load_agent_src())
        self.assertIn("trigger: always_on", rendered[".agents/rules/kag.md"])
        hooks = json.loads(rendered[".agents/hooks.json"])
        self.assertIn("kag-guard", hooks)
        self.assertIn("PreToolUse", hooks["kag-guard"])

    def test_readme_documents_uv_system_certs_and_new_kb_empty_checks(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("UV_SYSTEM_CERTS=1", readme)
        self.assertIn("UnknownIssuer", readme)
        self.assertIn("empty input", readme)


if __name__ == "__main__":
    unittest.main()

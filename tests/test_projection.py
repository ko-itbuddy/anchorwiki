"""Tests for agent-src projections (Claude Code, Codex CLI, Antigravity)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.projection.agy_proj import AgyProjection  # noqa: E402
from kagkit.adapters.projection.claude_proj import ClaudeProjection  # noqa: E402
from kagkit.application.project_uc import project_agents  # noqa: E402
from scripts._wiring import make_projections  # noqa: E402


class TestProjection(unittest.TestCase):
    def test_committed_projections_match_agent_src(self) -> None:
        fs = LocalFS(ROOT)
        res = project_agents(fs, make_projections(), check_only=True)
        self.assertTrue(res.ok, res.diffs)
        self.assertGreaterEqual(res.files, 70)

    def test_hand_edit_drift_fails_check(self) -> None:
        fs = LocalFS(ROOT)
        agent_src = fs.load_agent_src()
        proj = ClaudeProjection()
        rendered = proj.render(agent_src)
        mutated = dict(rendered)
        mutated["CLAUDE.md"] = rendered["CLAUDE.md"] + "\nhand edited\n"
        diffs = proj.diff(rendered, mutated)
        self.assertTrue(any("CLAUDE.md" in d for d in diffs), diffs)

    def test_a_maintainer_skill_stays_out_of_the_plugins_and_of_every_context(self) -> None:
        agent_src = LocalFS(ROOT).load_agent_src()
        names = sorted(p.name for p in (ROOT / "agent-src" / "maintainer").iterdir())
        self.assertIn("release", names)
        rendered = [p for proj in make_projections() for p in proj.render(agent_src)]
        for name in names:
            places = [p for p in rendered if f"/{name}/" in p]
            self.assertEqual(places, [f".claude/skills/{name}/SKILL.md"])
            text = ClaudeProjection().render(agent_src)[places[0]]
            self.assertIn("\ndisable-model-invocation: true\n", text.split("\n---\n")[0] + "\n")

    def test_only_the_skills_of_the_plugin_say_that_it_needs_a_clone(self) -> None:
        agent_src = LocalFS(ROOT).load_agent_src()
        skills = {p: t for proj in make_projections() for p, t in proj.render(agent_src).items() if p.endswith("/SKILL.md")}
        said = {p for p, t in skills.items() if "needs a clone of" in t}
        self.assertEqual(said, {p for p in skills if p.startswith("plugins/")})
        self.assertGreater(len(said), 10)
        for path in said:
            _, head, body = skills[path].split("---\n", 2)
            self.assertIn("\ndescription: ", head, path)
            self.assertTrue(body.lstrip().startswith("**First look whether"), path)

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

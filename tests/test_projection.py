"""Tests for agent-src projections (Claude Code, Codex CLI, Antigravity)."""

from __future__ import annotations

import json
import re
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
from kagkit.adapters.projection.plugin_proj import AGENT_START, RULES_START, SKILL_START, PluginProjection  # noqa: E402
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

    def test_a_contributor_skill_is_for_every_program_in_a_clone_and_not_in_the_plugins(self) -> None:
        agent_src = LocalFS(ROOT).load_agent_src()
        rendered = sorted({p for proj in make_projections() for p in proj.render(agent_src) if "/contribute/" in p})
        self.assertEqual(rendered, [f"{folder}/skills/contribute/SKILL.md" for folder in (".agents", ".claude", ".gemini")])

    def test_the_texts_of_the_plugin_run_commands_that_work_in_any_folder(self) -> None:
        agent_src = LocalFS(ROOT).load_agent_src()
        plugin = {p: t for p, t in PluginProjection().render(agent_src).items() if p.endswith(".md")}
        self.assertGreater(len(plugin), 15)
        known = {p.stem for p in (ROOT / "scripts").glob("[a-z]*.py")} | {"install", "uninstall", "list", "doctor", "default", "setup"}
        for path, text in plugin.items():
            with self.subTest(path):
                body = text.replace(AGENT_START, "").replace(SKILL_START, "").replace(RULES_START, "")
                self.assertNotRegex(body, r"uv run|scripts/|examples/(?:shop|town)")
                self.assertFalse(set(re.findall(r"(?m)(?:`|^\s*)anc ([a-z_]+)", body)) - known)
                self.assertEqual(text.count(SKILL_START), int(path.startswith("skills/")))
                self.assertEqual(text.count(AGENT_START), int(path.startswith(("agents/", "claude-agents/"))))
        self.assertTrue((ROOT / "scripts" / "anc").is_file() and (ROOT / "scripts" / "anc.cmd").is_file())

    def test_the_agents_of_a_clone_and_of_the_plugin_have_the_same_model_in_claude_code(self) -> None:
        agent_src = LocalFS(ROOT).load_agent_src()
        light = agent_src["models.toml"].replace('reader_model = "haiku"', 'reader_model = "another-light-model"', 1)
        self.assertNotEqual(light, agent_src["models.toml"])
        for models, reader in ((agent_src["models.toml"], "haiku"), (light, "another-light-model")):
            src = {**agent_src, "models.toml": models}
            clone, plugin = ClaudeProjection().render(src), PluginProjection().render(src)
            listed = json.loads(plugin[".claude-plugin/plugin.json"])["agents"]
            heads = {Path(p).name: plugin[p.removeprefix("./")].split("\n---\n")[0] for p in listed}
            self.assertEqual(heads, {Path(p).name: t.split("\n---\n")[0] for p, t in clone.items() if p.startswith(".claude/agents/")})
            self.assertIn(f"\nmodel: {reader}\n", heads["kb-reader.md"])

    def test_the_agents_that_other_programs_read_name_no_model_of_claude(self) -> None:
        """Gemini CLI takes `agents/` of the same folder and knows neither the models nor the fields of Claude Code."""
        rendered = PluginProjection().render(LocalFS(ROOT).load_agent_src())
        shared = [t.split("\n---\n")[0] for p, t in rendered.items() if p.startswith("agents/")]
        self.assertEqual(len(shared), 3)
        for head in shared:
            self.assertEqual([line.split(":")[0] for line in head.splitlines()], ["---", "name", "description"])

    def test_only_the_plugin_speaks_of_anc_instead_of_the_scripts(self) -> None:
        agent_src = LocalFS(ROOT).load_agent_src()
        clone = {p: t for proj in make_projections() if not isinstance(proj, PluginProjection) for p, t in proj.render(agent_src).items() if p.endswith("/SKILL.md")}
        self.assertGreater(len(clone), 30)
        for path, text in clone.items():
            self.assertNotIn("is short for", text, path)

    def test_the_rules_of_the_plugin_leave_out_what_holds_in_a_clone_only(self) -> None:
        rules = PluginProjection().render(LocalFS(ROOT).load_agent_src())["rules/AGENTS.md"]
        self.assertNotIn("agent-src", rules)
        self.assertNotIn("Stay in this folder", rules)
        self.assertNotIn("To change AnchorWiki", rules)
        self.assertEqual(re.findall(r"(?m)^(\d)\. ", rules), list("123456"))

    def test_every_program_reads_at_the_start_where_work_on_anchorwiki_goes(self) -> None:
        for name in ("CLAUDE.md", "AGENTS.md", "GEMINI.md", ".agents/rules/kag.md"):
            with self.subTest(name=name):
                self.assertRegex((ROOT / name).read_text(encoding="utf-8"), r"(?m)^9\. To change AnchorWiki: comment on the issue first, branch from and PR into its `release/X\.Y\.Z`")

    def test_a_changed_line_that_the_plugin_replaces_is_told_of(self) -> None:
        agent_src = dict(LocalFS(ROOT).load_agent_src())
        agent_src["instructions.md"] = agent_src["instructions.md"].replace("8. Stay in this folder.", "8. Stay here.")
        with self.assertRaisesRegex(ValueError, "instructions.md no longer holds"):
            PluginProjection().render(agent_src)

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

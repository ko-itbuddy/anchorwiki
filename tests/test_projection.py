"""Tests for agent-src projections (Claude Code, Codex CLI, Antigravity)."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.projection._frontmatter import parse_frontmatter, parse_models_toml_text  # noqa: E402
from gungye_wiki.adapters.projection.agy_proj import AgyProjection  # noqa: E402
from gungye_wiki.adapters.projection.claude_proj import ClaudeProjection  # noqa: E402
from gungye_wiki.adapters.projection.plugin_proj import AGENT_START, RULES_START, SKILL_START, PluginProjection  # noqa: E402
from gungye_wiki.application.project_uc import project_agents  # noqa: E402
from gungye_wiki.domain import shared_settings  # noqa: E402
from scripts import check, project  # noqa: E402
from scripts._wiring import make_projections  # noqa: E402
from tests.test_peers import run  # noqa: E402


class CheckOfAWikiTest(unittest.TestCase):
    def c11(self, kb: Path) -> list[str]:
        drift = mock.Mock(ok=False, diffs=["drift in projected file: .claude/settings.json"], files=1)
        with mock.patch("gungye_wiki.application.check_uc.project_agents", return_value=drift):
            _, said = run(check, "--kb", str(kb))[:2]
        self.assertIn("C1_", said)
        return [line for line in said.splitlines() if "C11_" in line]

    def test_a_changed_file_of_the_program_fails_only_the_wikis_beside_it(self) -> None:
        self.assertRegex("".join(self.c11(ROOT / "examples" / "shop" / "kb")), r"^FAIL C11_projection_current drift")
        with tempfile.TemporaryDirectory() as folder:
            shutil.copytree(ROOT / "examples" / "shop", Path(folder) / "shop", ignore=tests.AS_IN_GIT)
            self.assertEqual(self.c11(Path(folder) / "shop" / "kb"), [])


class SharedSettingsTest(unittest.TestCase):
    """.claude/settings.json and .gemini/settings.json: other tools write them too."""

    OURS = {"model": "m", "hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "guard", "timeout": 15}]}]}}

    def problems(self, change) -> list[str]:  # noqa: ANN001
        theirs = json.loads(json.dumps(self.OURS))
        change(theirs)
        return shared_settings.problems(json.dumps(self.OURS), json.dumps(theirs))

    def test_what_others_add_is_theirs(self) -> None:
        def added(found: dict) -> None:
            found["permissions"] = {"allow": ["Bash(ls:*)"]}
            found["env"] = {"EDITOR": "vi"}
            found["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": "theirs"}]}]
            found["hooks"]["PreToolUse"].insert(0, {"matcher": "Bash", "hooks": [{"type": "command", "command": "theirs"}]})
            found["hooks"]["PreToolUse"][1]["hooks"].append({"type": "command", "command": "theirs"})

        self.assertEqual(self.problems(added), [])

    def test_a_guard_entry_that_is_missing_changed_or_switched_off_fails(self) -> None:
        def entry(found: dict) -> dict:
            return found["hooks"]["PreToolUse"][0]

        for name, change in (
            ("gone", lambda f: f["hooks"].pop("PreToolUse")),
            ("narrower", lambda f: entry(f).update(matcher="Read")),
            ("another command", lambda f: entry(f)["hooks"][0].update(command="true")),
            ("a condition on it", lambda f: entry(f)["hooks"][0].update({"if": "Bash(ls:*)"})),
            ("all hooks off", lambda f: f.update(disableAllHooks=True)),
            ("only managed hooks", lambda f: f.update(allowManagedHooksOnly=True)),
            ("another PATH", lambda f: f.update(env={"PATH": "/tmp"})),
            ("another settings folder", lambda f: f.update(env={"appdata": "C:/x"})),
            ("another start of the shell", lambda f: f.update(env={"ZDOTDIR": "/tmp"})),
            ("another home", lambda f: f.update(env={"HOME": "/tmp"})),
            ("a library before all", lambda f: f.update(env={"LD_PRELOAD": "x.so"})),
            ("off in gemini", lambda f: f.update(hooksConfig={"enabled": False})),
            ("one disabled", lambda f: f["hooks"].update(disabled=["kag-guard"])),
        ):
            with self.subTest(name):
                self.assertTrue(self.problems(change))
        self.assertEqual(shared_settings.problems(json.dumps(self.OURS), "{"), ["it is no JSON"])


class TestProjection(unittest.TestCase):
    def test_public_files_are_english(self) -> None:
        skills = sorted(ROOT.glob("skills/*/SKILL.md"))
        self.assertEqual(len(skills), 20)
        for path in [*skills, ROOT / "rules/AGENTS.md", ROOT / "agent-src/instructions.md",
                     ROOT / "agent-src/contributor/contribute/skill.src.md",
                     *ROOT.glob("agents/*.md"), *ROOT.glob("claude-agents/*.md")]:
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"[가-힣ᄀ-ᇿ㄰-㆏]", str(path))

    @unittest.skipUnless((ROOT / ".git").exists(), "needs the git index")
    def test_only_public_skills_are_tracked(self) -> None:
        tracked = subprocess.check_output(["git", "ls-files", "*SKILL.md"], cwd=ROOT, text=True).splitlines()
        self.assertEqual(tracked, sorted(p.relative_to(ROOT).as_posix() for p in ROOT.glob("skills/*/SKILL.md")))

    def test_committed_projections_match_agent_src(self) -> None:
        fs = LocalFS(ROOT)
        res = project_agents(fs, make_projections(), check_only=True)
        self.assertTrue(res.ok, res.diffs)
        self.assertGreaterEqual(res.files, 70)

    def test_check_in_fresh_default_and_maintainer_clones(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(project, "ROOT", Path(tmp)):
            root = Path(tmp)
            shutil.copytree(ROOT / "agent-src", root / "agent-src", ignore=shutil.ignore_patterns("__pycache__"))
            fs = LocalFS(root)
            folders = (".agents", ".claude", ".gemini")
            names = {p.parent.name for p in root.glob("agent-src/maintainer/*/skill.src.md")}
            self.assertEqual(len(names), 6)
            self.assertEqual(project.main([]), 0)
            for folder in folders:
                shutil.rmtree(root / folder / "skills")
            self.assertEqual(project.main(["--check"]), 0)
            tracked = {p: (root / p).read_bytes() for p in ("hooks.json", "hooks/hooks.json", ".claude/settings.json", ".agents/hooks.json", ".gemini/settings.json")}
            for flags in ([], ["--maintainer"], []):
                self.assertEqual(project.main(flags), 0)
                self.assertEqual(project.main(["--check"]), 0)
                self.assertEqual(len(fs.list_projected_skill_files()), 20 + 3 * (27 if flags else 21))
                for folder in folders:
                    installed = {p.parent.name for p in (root / folder).glob("skills/*/SKILL.md")}
                    self.assertEqual(installed & names, names if flags else set())
                for path, content in tracked.items():
                    self.assertEqual((root / path).read_bytes(), content)
            (root / "skills/ask/SKILL.md").unlink()
            result = project_agents(fs, make_projections(), check_only=True)
            self.assertFalse(result.ok)
            self.assertIn("skills/ask/SKILL.md", str(result.diffs))

    def test_check_distinguishes_empty_incomplete_and_edited_local_roots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(project, "ROOT", Path(tmp)):
            root = Path(tmp)
            shutil.copytree(ROOT / "agent-src", root / "agent-src", ignore=shutil.ignore_patterns("__pycache__"))
            self.assertEqual(project.main([]), 0)
            skills = root / ".claude/skills"

            def refused(flags: list[str], why: str) -> None:
                with self.subTest(why=why, flags=flags), mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                    self.assertEqual(project.main(["--check", *flags]), 1)
                    self.assertIn(why, err.getvalue())

            refused(["--maintainer"], "missing projected file: .claude/skills/change/SKILL.md")
            (skills / "contribute/SKILL.md").unlink()
            refused([], "missing projected file: .claude/skills/contribute/SKILL.md")
            shutil.rmtree(skills)
            self.assertEqual(project.main(["--check"]), 0)
            refused(["--maintainer"], "missing projected file: .claude/skills/contribute/SKILL.md")
            self.assertEqual(project.main(["--maintainer"]), 0)
            self.assertEqual(project.main(["--check", "--maintainer"]), 0)
            (skills / "change/SKILL.md").write_text("edited", encoding="utf-8")
            for flags in ([], ["--maintainer"]):
                refused(flags, "drift in projected file: .claude/skills/change/SKILL.md")

    def test_cleanup_preserves_edited_skills_and_unrelated_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "agent-src/maintainer/change/skill.src.md"
            edited = root / ".agents/skills/change/SKILL.md"
            copy = root / ".claude/skills/change/SKILL.md"
            for path in (source, edited, copy):
                path.parent.mkdir(parents=True)
                path.write_bytes(b"original\n")
            edited.write_bytes(b"edited\n")
            extra = copy.with_name("notes.md")
            extra.touch()
            LocalFS(root).remove_maintainer_skills()
            self.assertEqual(edited.read_bytes(), b"edited\n")
            self.assertTrue(extra.is_file())
            self.assertFalse(copy.exists())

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
            self.assertEqual(places, [])
        claude = ClaudeProjection(include_maintainer=True).render(agent_src)
        locked = {n for n in names if "\ndisable-model-invocation: true\n" in claude[f".claude/skills/{n}/SKILL.md"].split("\n---\n")[0] + "\n"}
        self.assertLessEqual({"release", "publish"}, locked)  # nobody turns these on by a setting
        self.assertEqual(json.loads(claude[".claude/settings.json"])["skillOverrides"], dict.fromkeys(sorted(set(names) - locked), "user-invocable-only"))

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
                self.assertFalse(set(re.findall(r"(?m)(?:`|^\s*)gye ([a-z_]+)", body)) - known)
                self.assertEqual(text.count(SKILL_START), int(path.startswith("skills/")))
                self.assertEqual(text.count(AGENT_START), int(path.startswith(("agents/", "claude-agents/")) and not any(name in path for name in ("kb-part-reader", "kb-finder"))))  # that one runs nothing
        self.assertTrue((ROOT / "scripts" / "gye").is_file() and (ROOT / "scripts" / "gye.cmd").is_file())

    def test_which_model_each_agent_has_in_a_clone_and_in_the_plugin(self) -> None:
        """The reader is light in both. In the plugin the writer and the reviewer run on mid-tier sonnet:
        strong enough for accurate repair and adversarial review without burning main flagship tokens."""
        agent_src = LocalFS(ROOT).load_agent_src()
        read_only = "Read, Grep, Glob, Bash"
        for light in ("haiku", "another-light-model"):
            src = {**agent_src, "models.toml": agent_src["models.toml"].replace('reader_model = "haiku"', f'reader_model = "{light}"', 1)}
            clone, plugin = ClaudeProjection().render(src), PluginProjection().render(src)
            listed = [p.removeprefix("./") for p in json.loads(plugin[".claude-plugin/plugin.json"])["agents"]]
            self.assertEqual(listed, sorted(p for p in plugin if p.startswith("claude-agents/")))

            def fields(text: str) -> tuple[str | None, ...]:
                head = dict(line.split(": ", 1) for line in text.split("\n---\n")[0].splitlines()[1:])
                return tuple(head.get(name) for name in ("name", "model", "tools", "omitClaudeMd"))
            self.assertEqual([fields(plugin[p]) for p in listed], [
                ("kb-finder", light, "Read, Grep, Glob", "true"), ("kb-part-reader", light, "Read", "true"), ("kb-reader", light, read_only, "true"), ("kb-reviewer", "sonnet", read_only, "true"), ("kb-writer", "sonnet", read_only, None)])
            self.assertEqual([fields(clone[f".claude/{p.removeprefix('claude-')}"]) for p in listed], [
                ("kb-finder", light, "Read, Grep, Glob", "true"), ("kb-part-reader", light, "Read", "true"), ("kb-reader", light, read_only, "true"), ("kb-reviewer", "sonnet", read_only, "true"), ("kb-writer", "haiku", read_only, None)])

    def test_the_agents_that_other_programs_read_name_no_model_of_claude(self) -> None:
        """Gemini CLI takes `agents/` of the same folder and knows neither the models nor the fields of Claude Code."""
        rendered = PluginProjection().render(LocalFS(ROOT).load_agent_src())
        shared = {p: t.split("\n---\n")[0] for p, t in rendered.items() if p.startswith("agents/")}
        self.assertEqual(len(shared), 5)
        for path, head in shared.items():
            only = {"agents/kb-part-reader.md": ["tools", "  - read_file"], "agents/kb-finder.md": ["tools", "  - read_file", "  - grep_search"]}.get(path, [])
            self.assertEqual([line.split(":")[0] for line in head.splitlines()], ["---", "name", "description", *only])

    def test_whoever_reads_the_text_of_strangers_can_run_nothing(self) -> None:
        agent_src = LocalFS(ROOT).load_agent_src()
        rendered = {p: t for proj in make_projections() for p, t in proj.render(agent_src).items() if "kb-part-reader" in p}
        tools = {p: t.split("\n---\n")[0].partition("tools:")[2].split("\nmodel")[0].split() for p, t in rendered.items() if p.endswith(".md")}
        self.assertEqual(tools, {
            ".claude/agents/kb-part-reader.md": ["Read"], "claude-agents/kb-part-reader.md": ["Read"], ".agents/agents/kb-part-reader.md": ["read_file"],
            ".gemini/agents/kb-part-reader.md": ["-", "read_file"], "agents/kb-part-reader.md": ["-", "read_file"]})
        for path, text in rendered.items():
            self.assertNotRegex(text, r"uv run|scripts/|\banc\b", path)
        finder = {p: t.split("\n---\n")[0] for proj in make_projections() for p, t in proj.render(agent_src).items() if "kb-finder.md" in p}
        self.assertEqual(len(finder), 5)
        for path, head in finder.items():
            self.assertRegex(head, r"(?i)tools:.*(\n  - .*)*(grep)", path)
            self.assertNotRegex(head, r"(?i)bash|run_command|shell|write|edit", path)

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
        self.assertNotIn("To change Gungye Wiki", rules)
        self.assertEqual(re.findall(r"(?m)^(\d)\. ", rules), list("123456"))

    def test_every_program_reads_at_the_start_where_work_on_gungye_wiki_goes(self) -> None:
        for name in ("CLAUDE.md", "AGENTS.md", "GEMINI.md", ".agents/rules/kag.md"):
            with self.subTest(name=name):
                self.assertRegex((ROOT / name).read_text(encoding="utf-8"), r"(?m)^9\. To change Gungye Wiki, trials too: take a task, branch from and PR into its `release/X\.Y\.Z`")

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


class TestHeadsAndModels(unittest.TestCase):
    def test_a_head_gives_every_value_as_text(self) -> None:
        head = "---\nname: a\nmay_run: false\ndescription: >\n  one\n  two\ntools:\n  - read_file\n---\nbody\n"
        meta, body = parse_frontmatter(head)
        self.assertEqual((meta, body), ({"name": "a", "may_run": "false", "description": "one two", "tools": "- read_file"}, "body"))

    def test_a_head_that_would_lose_letters_is_refused(self) -> None:
        for head, said in (("name: a\ndescription: Use: now", "no YAML at its line 3, `description: Use: now`"),
                           ("description: issue #12", "would lose what follows `#` in `description: issue #12`"),
                           ("- a\n- b", "no list of `name: value` lines")):
            with self.subTest(head), self.assertRaisesRegex(ValueError, re.escape(said)):
                parse_frontmatter(f"---\n{head}\n---\n")

    def test_models_that_are_not_there_are_told(self) -> None:
        for call, said in ((lambda: parse_models_toml_text(""), "missing or empty"),
                           (lambda: parse_models_toml_text("[claude]\nfast_model = haiku"), "at line 2"),
                           (lambda: parse_models_toml_text("[claude]\n")["claude"]["fast_model"], r"no `fast_model` in \[claude\]")):
            with self.subTest(said), self.assertRaisesRegex(ValueError, said):
                call()


if __name__ == "__main__":
    unittest.main()

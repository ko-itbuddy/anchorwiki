"""Skill checks use a memory workspace and never inspect the user's plugins or git."""

import contextlib
import io
import json
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import tests  # noqa: F401

from gungye_wiki.domain import skill_provenance
from gungye_wiki.domain.layer_rules import check_module_imports
from gungye_wiki.domain.skill_provenance import RepoStamp, classify_skill
from gungye_wiki.ports.protocols import Projection, WorkspaceFS
from scripts import project, skill_share


class TestSkillProvenance(unittest.TestCase):
    def setUp(self) -> None:
        self.files: dict[str, str] = {}
        self.src = {
            "models.toml": '[codex]\ndefault_model = "first"\n',
            "skill_overrides.toml": '[claude]\nask = "manual"\n',
            "skills/ask/skill.src.md": "ask",
            "skills/map/skill.src.md": "map",
        }
        self.fs = mock.create_autospec(WorkspaceFS, instance=True)
        self.fs.remove_maintainer_skills = mock.Mock()
        self.fs.load_agent_src.return_value = self.src
        self.fs.list_projected_skill_files.side_effect = lambda: [p for p in self.files if p.endswith("/SKILL.md")]
        self.fs.read_projected_files.side_effect = lambda paths: {p: self.files[p] for p in paths if p in self.files}
        self.fs.write_projected_file.side_effect = self.files.__setitem__
        self.fs.join_path.side_effect = lambda *parts: "/".join(parts)
        self.fs.is_file.side_effect = self.files.__contains__
        self.fs.read_text.side_effect = self.files.__getitem__
        self.fs.replace_text.side_effect = self.files.__setitem__
        self.fs.change_private.side_effect = lambda path, change: self.files.__setitem__(path, change(self.files.get(path, "")))
        projection = mock.create_autospec(Projection, instance=True)
        projection.render.return_value = {"skills/ask/SKILL.md": "ask", "skills/map/SKILL.md": "map",
                                          ".agents/skills/ask/SKILL.md": "ask", ".agents/skills/map/SKILL.md": "map"}
        for script in (project, skill_share):
            self.enterContext(mock.patch.object(script, "LocalFS", return_value=self.fs))
            self.enterContext(mock.patch.object(script, "make_projections", return_value=[projection]))
        self.repo = RepoStamp("example", "main", "a", "1", False)
        self.enterContext(mock.patch.object(skill_share, "repo_stamp", side_effect=lambda root: self.repo))
        self.enterContext(mock.patch.object(skill_share, "installed_plugins", return_value=[]))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def report(self, *flags: str, code: int = 0) -> dict:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(skill_share.main(["provenance", "--json", "--check", *flags]), code)
        return json.loads(out.getvalue())

    def test_external_and_inactive_local_roots(self) -> None:
        self.assertEqual(classify_skill("skills", "other", None, "abc").origin, "external")
        self.files.update({"skills/ask/SKILL.md": "ask", "skills/map/SKILL.md": "map", ".agents/skills/other/SKILL.md": "other"})
        report = self.report()
        self.assertEqual(report["stamp_state"], "missing")
        self.assertEqual(sorted(t["status"] for t in report["targets"]), ["external", "synced", "synced"])
        self.assertFalse(self.report("--strict-stamp", code=1)["ok"])
        self.files[".agents/skills/ask/SKILL.md"] = "ask"
        self.assertIn("missing", [t["status"] for t in self.report(code=1)["targets"]])

    def test_model_change_and_branch_history(self) -> None:
        self.assertEqual(project.main([]), 0)
        self.assertEqual(self.report("--strict-stamp")["skills"][0]["cli_overrides"], {"claude": "manual"})
        self.src["models.toml"] = '[codex]\ndefault_model = "second"\n'
        self.assertEqual(self.report()["changed_axes"], ["models_sha256", "cli_models.codex"])
        self.report("--strict-stamp", code=1)
        self.report("--stamp")
        self.repo = replace(self.repo, branch="next", commit="b", version="2", origin_url="fork")
        self.assertEqual(self.report()["changed_axes"], ["origin_url", "branch", "commit", "version"])
        self.report("--stamp")
        history = self.report("--history", "--stamp")["history"]
        self.assertEqual(len(history), 3)
        self.assertEqual(history[-1]["from"]["branch"], "main")
        self.assertEqual(history[-1]["to"]["commit"], "b")

    def test_drift_refuses_stamp_until_project_repairs_it(self) -> None:
        self.assertEqual(project.main([]), 0)
        self.files["skills/ask/SKILL.md"] = "edited"
        self.repo = replace(self.repo, commit="new")
        result = self.report("--stamp", code=1)
        self.assertIn("drifted", [t["status"] for t in result["targets"]])
        self.assertEqual(self.report(code=1)["recorded_repo"]["commit"], "a")
        self.assertEqual(project.main([]), 0)
        self.assertTrue(self.report("--strict-stamp")["ok"])

    def test_installed_plugin_uses_public_targets_only(self) -> None:
        self.assertEqual(project.main([]), 0)
        plugin = mock.create_autospec(WorkspaceFS, instance=True)
        plugin.list_projected_skill_files.return_value = ["skills/map/SKILL.md"]
        plugin.read_projected_files.return_value = {"skills/map/SKILL.md": "map"}
        with mock.patch.object(skill_share, "installed_plugins", return_value=[("cli", Path("plugin"), "1")]), mock.patch.object(
            skill_share, "LocalFS", side_effect=[self.fs, self.fs, plugin]
        ):
            self.assertTrue(self.report()["ok"])
            report = self.report("--plugins", code=1)
        missing = [t["name"] for t in report["targets"] if t["status"] == "missing"]
        self.assertEqual(missing, ["ask"])

    def test_pure_domain(self) -> None:
        source = Path(skill_provenance.__file__).read_text(encoding="utf-8")
        self.assertEqual(check_module_imports("domain", "skill_provenance.py", source), [])

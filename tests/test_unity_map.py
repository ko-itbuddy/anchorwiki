"""Tests for Unity YAML parsing, C# call-graph reader, csharp-ls catalog, and 1b impact."""

from __future__ import annotations

import json
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401
from gungye_wiki.adapters.call_graph.csharp_calls import CSharpCallReader  # noqa: E402
from gungye_wiki.adapters.call_graph.unity_assets import build_unity_facts, extract_unity_file, read_meta_guids  # noqa: E402
from gungye_wiki.adapters.lsp.catalog import load_catalog  # noqa: E402
from gungye_wiki.application.breaks_uc import breaks_of  # noqa: E402
from gungye_wiki.application.findings import Found  # noqa: E402
from gungye_wiki.domain.unity_yaml import (  # noqa: E402
    asset_path_from_meta,
    is_unity_guid,
    is_unity_text_yaml,
    pick_primary_class,
    strip_unity_headers,
)
from gungye_wiki.ports.lsp import Place  # noqa: E402
from scripts import add_source, check, init, map as map_script, update  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402

GUID_IDAMAGEABLE = "00000000000000000000000000000001"
GUID_HEALTH = "00000000000000000000000000000002"
GUID_PLAYER = "00000000000000000000000000000003"
GUID_PREFAB = "00000000000000000000000000000004"

IDAMAGEABLE_CS = """namespace Game
{
    public interface IDamageable
    {
        void TakeHit(int amount);
    }
}
"""

HEALTH_CS = """using UnityEngine;

namespace Game
{
    public class HealthSystem : MonoBehaviour
    {
        public void TakeDamage(int amount)
        {
            Debug.Log(amount);
        }

        public static void ResetAll()
        {
        }
    }
}
"""

PLAYER_CS = """using UnityEngine;

namespace Game
{
    public class PlayerController : MonoBehaviour, IDamageable
    {
        public HealthSystem health;

        public void TakeHit(int amount)
        {
            health.TakeDamage(amount);
        }

        public void OnStartClicked()
        {
            var local = new HealthSystem();
            local.TakeDamage(10);
            this.TakeHit(1);
            HealthSystem.ResetAll();
        }
    }
}
"""

PLAYER_PREFAB = f"""%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &10
GameObject:
  m_Name: Player
--- !u!114 &20
MonoBehaviour:
  m_Script: {{fileID: 11500000, guid: {GUID_PLAYER}, type: 3}}
"""

MAIN_SCENE = f"""%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &100
GameObject:
  m_Name: MainCanvas
--- !u!114 &1001
MonoBehaviour:
  m_Script: {{fileID: 11500000, guid: {GUID_PLAYER}, type: 3}}
  m_PrefabRef: {{fileID: 10, guid: {GUID_PREFAB}, type: 3}}
--- !u!114 &1002
MonoBehaviour:
  m_OnClick:
    m_PersistentCalls:
      m_Calls:
      - m_Target: {{fileID: 1001}}
        m_MethodName: OnStartClicked
"""


def _meta(guid: str) -> str:
    return f"fileFormatVersion: 2\nguid: {guid}\n"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


class TestUnityDomainYaml(unittest.TestCase):
    def test_helpers_and_line_preserving_strip(self) -> None:
        self.assertTrue(is_unity_guid(GUID_PLAYER))
        self.assertFalse(is_unity_guid("not-a-guid"))
        self.assertTrue(is_unity_text_yaml(MAIN_SCENE))
        self.assertFalse(is_unity_text_yaml("\x00\x01binary"))
        self.assertEqual(asset_path_from_meta("Assets/Scripts/Player.cs.meta"), "Assets/Scripts/Player.cs")
        self.assertEqual(pick_primary_class("Assets/PlayerController.cs", ["Helper", "PlayerController"]), "PlayerController")

        normalized, headers = strip_unity_headers(MAIN_SCENE)
        self.assertEqual(len(normalized.split("\n")), len(MAIN_SCENE.split("\n")))
        self.assertEqual([(h.class_id, h.file_id) for h in headers], [("1", "100"), ("114", "1001"), ("114", "1002")])

    def test_meta_and_scene_extraction_line_numbers(self) -> None:
        files = {
            "Assets/Scripts/PlayerController.cs.meta": _meta(GUID_PLAYER),
            "Assets/Prefabs/Player.prefab.meta": _meta(GUID_PREFAB),
            "Assets/Prefabs/Player.prefab": PLAYER_PREFAB,
            "Assets/Scenes/Main.unity": MAIN_SCENE,
            "Assets/Data/Binary.asset": "\x00\x01unitybinary",
        }
        guids = read_meta_guids(files)
        self.assertEqual(guids[GUID_PLAYER], "Assets/Scripts/PlayerController.cs")
        self.assertEqual(guids[GUID_PREFAB], "Assets/Prefabs/Player.prefab")

        parsed = extract_unity_file("Assets/Scenes/Main.unity", MAIN_SCENE)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(len(parsed.scripts), 1)
        self.assertEqual(parsed.scripts[0].guid, GUID_PLAYER)
        self.assertEqual(parsed.scripts[0].file_id, "1001")
        self.assertEqual(MAIN_SCENE.split("\n")[parsed.scripts[0].line - 1].strip().startswith("m_Script:"), True)

        self.assertEqual(len(parsed.events), 1)
        self.assertEqual(parsed.events[0].target_file_id, "1001")
        self.assertEqual(parsed.events[0].method_name, "OnStartClicked")
        self.assertIn("m_MethodName: OnStartClicked", MAIN_SCENE.split("\n")[parsed.events[0].line - 1])

        self.assertEqual(len(parsed.refs), 1)
        self.assertEqual(parsed.refs[0].guid, GUID_PREFAB)

        self.assertIsNone(extract_unity_file("Assets/Data/Binary.asset", "\x00\x01unitybinary"))

        facts = {
            f.path: f
            for f in build_unity_facts(
                files,
                {"Assets/Scripts/PlayerController.cs": ("PlayerController",)},
                {"Assets/Scripts/PlayerController.cs": {"OnStartClicked": "PlayerController.OnStartClicked"}},
            )
        }
        self.assertNotIn("Assets/Data/Binary.asset", facts)
        main_facts = facts["Assets/Scenes/Main.unity"]
        self.assertEqual(main_facts.unaccounted, 0)
        rels = {(r.rel, r.target) for r in main_facts.refs}
        self.assertIn(("uses_component", ("Assets/Scripts/PlayerController.cs", "PlayerController")), rels)
        self.assertIn(("calls", ("Assets/Scripts/PlayerController.cs", "PlayerController.OnStartClicked")), rels)
        self.assertIn(("imports", ("Assets/Prefabs/Player.prefab", "")), rels)


class TestCSharpCallReader(unittest.TestCase):
    def test_calls_inheritance_and_external_outside(self) -> None:
        files = {
            "Assets/Scripts/IDamageable.cs": IDAMAGEABLE_CS,
            "Assets/Scripts/HealthSystem.cs": HEALTH_CS,
            "Assets/Scripts/PlayerController.cs": PLAYER_CS,
        }
        reader = CSharpCallReader(servers=None)
        facts = {f.path: f for f in reader.read("unity", files)}
        for item in facts.values():
            self.assertEqual(item.unaccounted, 0, item)
            self.assertEqual(item.error, "", item)

        player = facts["Assets/Scripts/PlayerController.cs"]
        ref_set = {(r.rel, r.from_qualname, r.target) for r in player.refs}
        self.assertIn(("implements", "PlayerController.TakeHit", ("Assets/Scripts/IDamageable.cs", "IDamageable.TakeHit")), ref_set)
        self.assertIn(("calls", "PlayerController.TakeHit", ("Assets/Scripts/HealthSystem.cs", "HealthSystem.TakeDamage")), ref_set)
        self.assertIn(("calls", "PlayerController.OnStartClicked", ("Assets/Scripts/HealthSystem.cs", "HealthSystem.TakeDamage")), ref_set)
        self.assertIn(("calls", "PlayerController.OnStartClicked", ("Assets/Scripts/PlayerController.cs", "PlayerController.TakeHit")), ref_set)
        self.assertIn(("calls", "PlayerController.OnStartClicked", ("Assets/Scripts/HealthSystem.cs", "HealthSystem.ResetAll")), ref_set)

        health = facts["Assets/Scripts/HealthSystem.cs"]
        self.assertEqual(health.outside_by_receiver, 1)  # Debug.Log

    def test_mocked_lsp_definition_resolution(self) -> None:
        files = {
            "Assets/Scripts/HealthSystem.cs": HEALTH_CS,
            "Assets/Scripts/PlayerController.cs": PLAYER_CS,
        }

        class FakeServer:
            def definition(self, path: str, row: int, column: int) -> list[Place]:
                if path.endswith("PlayerController.cs") and row == 10:
                    return [Place("Assets/Scripts/HealthSystem.cs", 6, 20, 30)]
                return []

        class FakeServers:
            def open(self, repo: str, language: str, files: dict[str, str]) -> FakeServer:
                return FakeServer()

            def done(self, server: FakeServer) -> None:
                pass

        reader = CSharpCallReader(servers=FakeServers())  # type: ignore[arg-type]
        facts = {f.path: f for f in reader.read("unity", files)}
        player = facts["Assets/Scripts/PlayerController.cs"]
        self.assertEqual(player.unaccounted, 0)
        targets = {(r.rel, r.target) for r in player.refs}
        self.assertIn(("calls", ("Assets/Scripts/HealthSystem.cs", "HealthSystem.TakeDamage")), targets)


class TestCSharpLspCatalog(unittest.TestCase):
    def test_csharp_server_entry(self) -> None:
        server = load_catalog()["csharp"]
        self.assertEqual(server.version, "0.28.0")
        self.assertEqual(server.license, "MIT")
        self.assertEqual(server.kind, "zip")
        self.assertEqual(server.needs, ("dotnet",))
        self.assertEqual(len(server.sha256), 64)
        self.assertEqual(server.languages, ("csharp",))


class TestUnityEndToEndImpact(unittest.TestCase):
    def test_unity_project_map_update_check_and_1b_impact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "game"
            (repo / "Assets" / "Scripts").mkdir(parents=True)
            (repo / "Assets" / "Prefabs").mkdir(parents=True)
            (repo / "Assets" / "Scenes").mkdir(parents=True)

            (repo / "Assets" / "Scripts" / "IDamageable.cs").write_text(IDAMAGEABLE_CS, encoding="utf-8")
            (repo / "Assets" / "Scripts" / "IDamageable.cs.meta").write_text(_meta(GUID_IDAMAGEABLE), encoding="utf-8")
            (repo / "Assets" / "Scripts" / "HealthSystem.cs").write_text(HEALTH_CS, encoding="utf-8")
            (repo / "Assets" / "Scripts" / "HealthSystem.cs.meta").write_text(_meta(GUID_HEALTH), encoding="utf-8")
            (repo / "Assets" / "Scripts" / "PlayerController.cs").write_text(PLAYER_CS, encoding="utf-8")
            (repo / "Assets" / "Scripts" / "PlayerController.cs.meta").write_text(_meta(GUID_PLAYER), encoding="utf-8")
            (repo / "Assets" / "Prefabs" / "Player.prefab").write_text(PLAYER_PREFAB, encoding="utf-8")
            (repo / "Assets" / "Prefabs" / "Player.prefab.meta").write_text(_meta(GUID_PREFAB), encoding="utf-8")
            (repo / "Assets" / "Scenes" / "Main.unity").write_text(MAIN_SCENE, encoding="utf-8")

            _git(repo, "init", "-b", "main")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "initial unity project")

            kb = root / "kb"
            self.assertEqual(init.main(["--pack", str(ROOT / "packs" / "code-repo"), "--name", "unity-test", "--visibility", "private", "--kb", str(kb)]), 0)
            toml = kb / "kb.toml"
            toml.write_text(
                toml.read_text(encoding="utf-8") + '\n[fallback_ok]\ngame = "no dotnet lsp in unit test"\n',
                encoding="utf-8",
            )
            self.assertEqual(add_source.main(["game", str(repo), "--kind", "code", "--kb", str(kb)]), 0)
            self.assertEqual(map_script.main(["--kb", str(kb)]), 0)
            self.assertEqual(update.main(["--kb", str(kb)]), 0)
            self.assertEqual(check.main(["--kb", str(kb)]), 0)

            ctx = load_kb_context(str(kb))
            rows = ctx.store.load_all()
            nodes = list(rows.table("node"))
            take_damage = next(n for n in nodes if n["type"] == "function" and "TakeDamage" in str(n["label"]))
            on_start = next(n for n in nodes if n["type"] == "function" and "OnStartClicked" in str(n["label"]))
            sources = list(rows.table("source"))

            class _NoFindings:
                def write_findings(self, found) -> None:
                    pass

                def findings(self, kind: str, keys=None) -> dict:
                    return {}

            empty = _NoFindings()
            view = SimpleNamespace(
                full=ctx.store,
                current=ctx.store,
                stale=Found(empty, "stale"),
                refuted=Found(empty, "refuted"),
                by_person=Found(empty, "person"),
                links=[],
                addresses=[],
            )
            reach_damage = breaks_of(view, ctx.pack, take_damage, sources, None, ctx.fs, str(ctx.kb_dir))  # type: ignore[arg-type]
            self.assertIsNotNone(reach_damage)
            assert reach_damage is not None
            labels_damage = {t.label for t in reach_damage.things.values()}
            self.assertTrue(any("Main.unity" in lab for lab in labels_damage), labels_damage)
            self.assertTrue(any("OnStartClicked" in lab for lab in labels_damage), labels_damage)
            self.assertTrue(any("PlayerController.TakeHit" in lab for lab in labels_damage), labels_damage)
            self.assertTrue(any("IDamageable.TakeHit" in lab for lab in labels_damage), labels_damage)

            reach_click = breaks_of(view, ctx.pack, on_start, sources, None, ctx.fs, str(ctx.kb_dir))  # type: ignore[arg-type]
            self.assertIsNotNone(reach_click)
            assert reach_click is not None
            labels_click = {t.label for t in reach_click.things.values()}
            self.assertTrue(any("Main.unity" in lab for lab in labels_click), labels_click)

            player_class = next(n for n in nodes if n["type"] == "class" and "PlayerController" in str(n["label"]))
            reach_player = breaks_of(view, ctx.pack, player_class, sources, None, ctx.fs, str(ctx.kb_dir))  # type: ignore[arg-type]
            self.assertIsNotNone(reach_player)
            assert reach_player is not None
            labels_player = {t.label for t in reach_player.things.values()}
            self.assertTrue(any("Player.prefab" in lab for lab in labels_player), labels_player)
            self.assertTrue(any("Main.unity" in lab for lab in labels_player), labels_player)

            # Confirm Unity evidence rows carry file, line, and commit SHA.
            evidence = list(rows.table("evidence"))
            main_ev = [e for e in evidence if "Main.unity" in str(e.get("locator_json", ""))]
            prefab_ev = [e for e in evidence if "Player.prefab" in str(e.get("locator_json", ""))]
            self.assertTrue(main_ev, "expected evidence pointing at Main.unity")
            self.assertTrue(prefab_ev, "expected evidence pointing at Player.prefab")
            self.assertTrue(all(json.loads(e["anchor_json"]).get("commit") for e in [*main_ev, *prefab_ev]), [*main_ev, *prefab_ev])


if __name__ == "__main__":
    unittest.main()

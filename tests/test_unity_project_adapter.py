"""Unity projects through the file loader, C# reader, and pinned evidence adapter."""

import io
import hashlib
import struct
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock
from unittest.mock import patch

from gungye_wiki.adapters.cache.unity_asset_cache import UnityAssetCache
from gungye_wiki.adapters.call_graph.csharp_calls import CSharpCallReader
from gungye_wiki.adapters.call_graph.unity_assets import build_unity_facts, unity_diagnostics
from gungye_wiki.adapters.call_graph.unity_map import unity_blob, unity_excerpt, unity_key
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter
from gungye_wiki.adapters.route_map.commit_tree import CommitSourceTree
from gungye_wiki.adapters.route_map.source_tree import LocalSourceTree
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.domain.model import Anchor, DriftStatus, Locator, Source
from gungye_wiki.domain.source_date import CHANGED_SINCE, unknown
from gungye_wiki.domain.unity_project import BINARY_NOTICE
from tests.test_unity_map import _git

GUID = "1258a9f3d421ef67015510967ede183c"


def project(path: str, data: bytes) -> str:
    return unity_blob(path, io.BytesIO(data), lambda: len(data))


def scene(version: int, endian: str, guid: str = GUID, *, type_tree: bool = False) -> bytes:
    order = ">" if endian == "big" else "<"
    def integer(value: int) -> bytes:
        return struct.pack(order + "i", value)

    size = 48 if version >= 22 else 20
    meta = bytearray(b"6000.0.32f1\0")
    meta.extend(integer(19) + bytes([type_tree]) + integer(1))
    meta.extend(integer(114) + bytes(version >= 16) + bytes(2 * (version >= 17)) + bytes(32 if version >= 16 else 16))
    if type_tree:
        if version >= 23:
            meta.extend(bytes(16) + integer(8) + b"mhtt" + bytes(4))
        else:
            meta.extend(integer(1) + integer(0) + bytes(32 if version >= 19 else 24))
        if version >= 21:
            meta.extend(integer(0))
    meta.extend(integer(1))
    meta.extend(bytes(-(size + len(meta)) % 4))
    meta.extend(bytes(8 + (8 if version >= 22 else 4) + 8))
    meta.extend(bytes(2 * (version < 16) + 2 * (version < 17) + (version in (15, 16))))
    meta.extend(integer(0))
    meta.extend(integer(1) + b"\0" + bytes.fromhex(guid) + integer(0) + b"Assets/Example.prefab\0")
    data_at = size + len(meta)
    flag = bytes([int(endian == "big"), 0, 0, 0])
    if version >= 22:
        return struct.pack(">4I", 0, 0, version, 0) + flag + struct.pack(">IQQQ", len(meta), data_at, data_at, 0) + meta
    return struct.pack(">4I", len(meta), data_at, version, data_at) + flag + meta


class UnityProjectTest(TestCase):
    def test_packed_external_guids_and_bad_scene_notice(self):
        for version in (15, 16, 17, 19, 21, 22, 23):
            for order in ("big", "little"):
                with self.subTest(version=version, order=order):
                    text = project("Assets/Level.unity", scene(version, order, type_tree=True))
                    self.assertIn(GUID, unity_excerpt(text, 1, 8))
        self.assertEqual(project("Assets/Bad.unity", b"UnityFS\0unreadable"), BINARY_NOTICE)
        valid = scene(22, "little")
        inflated = bytearray(valid)
        struct.pack_into(">QQ", inflated, 24, len(valid) + 4096, len(valid) + 4096)
        self.assertEqual(project("Assets/Inflated.unity", bytes(inflated)), BINARY_NOTICE)
        self.assertEqual(project("Assets/Short.unity", valid[:-4]), BINARY_NOTICE)
        truncated = bytearray(valid[:-4])
        struct.pack_into(">IQQ", truncated, 20, len(truncated) - 48, len(truncated), len(truncated))
        self.assertEqual(project("Assets/Short.unity", bytes(truncated)), BINARY_NOTICE)

    def test_unread_yaml_keeps_sibling_documents_and_original_lines(self):
        path = "Assets/Mixed.asset"
        ref = f"  m_Target: {{fileID: 1, guid: {GUID}, type: 3}}\n"
        first = "%YAML 1.1\n--- !u!114 &1\nMonoBehaviour:\n" + ref
        broken = "--- !u!114 &2\nMonoBehaviour:\n  m_Broken: [1, 2\n"
        last = "--- !u!114 &3\nMonoBehaviour:\n" + ref
        target = "Assets/Target.prefab"
        with TemporaryDirectory() as root:
            base = Path(root)
            (base / "Assets").mkdir()
            (base / "ProjectSettings").mkdir()
            (base / "ProjectSettings/ProjectVersion.txt").write_text("m_EditorVersion: 6000.0.32f1\n")
            (base / path).write_text(first + broken + last)
            (base / (path + ".meta")).write_text("guid: " + "a" * 32 + "\n")
            (base / (target + ".meta")).write_text(f"guid: {GUID}\n")
            (base / target).write_text("%YAML 1.1\n--- !u!1 &1\nGameObject: {}\n")
            reader = CSharpCallReader()
            loaded = LocalSourceTree().load("game", root, (reader,))
            self.assertEqual([(item.reason, item.span) for item in loaded.unread if item.file == path],
                             [("U04_quality_floor", (5, 5))])
            fact = next(item for item in reader.read("game", loaded.files) if item.path == path)
            self.assertEqual([(item.line, item.target) for item in fact.refs], [(4, (target, "")), (10, (target, ""))])

            with patch("gungye_wiki.adapters.call_graph.unity_map._PROJECTION_LIMIT", len(first + broken) + 20):
                loaded = LocalSourceTree().load("game", root, (reader,))
            self.assertEqual([(item.reason, item.span) for item in loaded.unread if item.file == path],
                             [("U04_quality_floor", (5, 5)), ("U04_quality_floor", (8, 8))])

    def test_projection_limit_at_document_boundary_keeps_completed_object(self):
        path = "Assets/Mixed.asset"
        target = "Assets/Target.prefab"
        ref = f"  m_Target: {{fileID: 1, guid: {GUID}, type: 3}}\n"
        first = ("%YAML 1.1\n--- !u!114 &1\nMonoBehaviour:\n" + ref).encode()
        second = ("--- !u!114 &2\nMonoBehaviour:\n" + ref).encode()
        reader = CSharpCallReader()
        for limit, lines, unread in ((len(first), [4], 5), (len(first) - 1, [], 2)):
            with self.subTest(limit=limit):
                with patch("gungye_wiki.adapters.call_graph.unity_map._PROJECTION_LIMIT", limit):
                    projected = project(path, first + second)
                files = {path: projected, path + ".meta": "guid: " + "a" * 32 + "\n",
                         target: "GameObject: {}\n", target + ".meta": f"guid: {GUID}\n"}
                gaps = unity_diagnostics("game", files, files)
                self.assertEqual([(gap.reason, gap.span) for gap in gaps if gap.file == path],
                                 [("U04_quality_floor", (unread, unread))])
                fact = next(item for item in reader.read("game", files) if item.path == path)
                self.assertEqual([(item.line, item.target) for item in fact.refs],
                                 [(line, (target, "")) for line in lines])

    def test_symlink_markers_do_not_enable_local_or_committed_unity(self):
        with TemporaryDirectory() as root:
            base = Path(root)
            (base / "Assets").mkdir()
            (base / "ProjectSettings").mkdir()
            image = "Assets/Logo.png"
            (base / image).write_bytes(b"PNG")
            (base / "Assets/Sample.cs").write_text("class Sample {}\n")
            (base / "README").write_text("sample\n")
            marker = base / "ProjectSettings/ProjectVersion.txt"
            meta = base / "Assets/Sample.cs.meta"
            try:
                marker.symlink_to("../README")
                meta.symlink_to("../README")
            except OSError:
                self.skipTest("symlinks unavailable")
            _git(base, "init", "-b", "main")
            # Windows Git can default to treating symlinks as regular files.
            _git(base, "config", "core.symlinks", "true")
            vcs = GitVersionControl()
            source = Source("game", "code", root, "main")
            reader = (CSharpCallReader(),)
            for case in ("links", "marker", "pair"):
                with self.subTest(case=case):
                    if case == "marker":
                        marker.unlink()
                        marker.write_text("m_EditorVersion: 6000.0.32f1\n")
                    if case == "pair":
                        marker.unlink()
                        meta.unlink()
                        meta.write_text(f"guid: {GUID}\n")
                    _git(base, "add", "-A")
                    _git(base, "commit", "-m", case)
                    commit = vcs.head(source)
                    local = LocalSourceTree().load("game", root, reader)
                    pinned = CommitSourceTree(vcs, {"game": (source, commit)}).load("game", root, reader)
                    self.assertEqual(image in local.files, case != "links")
                    self.assertEqual(image in pinned.files, case != "links")

    def test_code_asset_text_anchor_survives_project_detection(self):
        with TemporaryDirectory() as root:
            base = Path(root)
            (base / "Assets").mkdir()
            (base / "ProjectSettings").mkdir()
            path = "Assets/Fixture.asset"
            block = "  typelessdata: 1234"
            original = "%YAML 1.1\n--- !u!114 &1\nMonoBehaviour:\n" + block + "\n"
            (base / path).write_text(original)
            _git(base, "init", "-b", "main")
            _git(base, "add", ".")
            _git(base, "commit", "-m", "text")
            adapter = CodeEvidenceAdapter()
            source = Source("game", "code", root, "main")
            loc = Locator("code", {"path": path, "line": 4})
            text_anchor = adapter.anchor(source, loc)
            self.assertEqual(adapter.read_full(source, loc, text_anchor), (original, block))
            self.assertEqual(adapter.read_full(source, loc, Anchor("code", {})), (original, block))
            self.assertEqual(adapter.text_then(source, loc, text_anchor)[0], block)
            self.assertEqual(text_anchor.data["sha256"], hashlib.sha256(block.encode()).hexdigest())

            (base / "ProjectSettings/ProjectVersion.txt").write_text("m_EditorVersion: 6000.0.32f1\n")
            _git(base, "add", ".")
            _git(base, "commit", "-m", "project")
            projected = adapter.anchor(source, loc)
            legacy_text = Anchor("code", {**text_anchor.data, "commit": projected.data["commit"]})
            old_projection = Anchor("code", {key: val for key, val in projected.data.items() if key != "unity_projection"})
            self.assertTrue(projected.data["unity_projection"])
            self.assertEqual(adapter.read_full(source, loc, legacy_text), (original, block))
            self.assertEqual(adapter.text_then(source, loc, legacy_text)[0], block)
            for anchor in (projected, old_projection):
                self.assertEqual(adapter.read_full(source, loc, anchor), ("", "  typelessdata: []"))
                self.assertEqual(adapter.text_then(source, loc, anchor), ("  typelessdata: []", ""))

    def test_text_asset_references_respect_token_and_attribute_boundaries(self):
        files = {
            "Assets/Tile.prefab": "%YAML 1.1\n--- !u!1 &1\nGameObject: {}\n",
            "Assets/Tile.prefab.meta": f"fileFormatVersion: 2\r\nGuId: {GUID.upper()} \r\n",
            "Assets/Main.asmdef": f'{{"references": ["GUID:{GUID.upper()}", "notGUID:{GUID}"]}}',
            "Assets/Materials/Core.shader": ' # include_with_pragmas "Lighting.hlsl"\n#include_more "Fake.hlsl"',
            "Assets/Materials/Lighting.hlsl": "",
            "Assets/Materials/Fake.hlsl": "",
            "Assets/Ui.uxml": """<ui:Style note="src='Fake.uss'" src = "Colours.uss" />""",
            "Assets/Colours.uss": "",
            "Assets/Fake.uss": "",
        }
        facts = {fact.path: fact for fact in build_unity_facts(files, {}, {})}
        for source, target in (
            ("Assets/Main.asmdef", "Assets/Tile.prefab"),
            ("Assets/Materials/Core.shader", "Assets/Materials/Lighting.hlsl"),
            ("Assets/Ui.uxml", "Assets/Colours.uss"),
        ):
            with self.subTest(source=source):
                self.assertEqual([(ref.target, ref.line) for ref in facts[source].refs], [((target, ""), 1)])

    def test_uxml_sources_use_their_original_attribute_lines(self):
        files = {
            "Assets/Ui.uxml": '<Style\n src="Colours.uss"\n/>\n'
                             '<ui:Template\n src="Card.uxml" />\n'
                             '<Style src="Colours.uss"/><ui:Style src="Colours.uss"/>',
            "Assets/Colours.uss": "",
            "Assets/Card.uxml": "",
        }
        fact = next(fact for fact in build_unity_facts(files, {}, {}) if fact.path == "Assets/Ui.uxml")
        self.assertEqual([(ref.target, ref.line) for ref in fact.refs], [
            (("Assets/Colours.uss", ""), 2), (("Assets/Card.uxml", ""), 5), (("Assets/Colours.uss", ""), 6),
        ])

    def test_uxml_sources_follow_attribute_nodes_and_ignore_comments(self):
        cases = (
            ('<!-- <ui:Style\n src="Colours.uss"\n/> -->', []),
            ('<ui:Style\n src=\n "Colours.uss"\n/>', [3]),
            ('<ui:Style\n name="a > b" src="Colours.uss"\n/>', [3]),
            ('<ui:Style\n src=Colours.uss />', [3]),
        )
        for markup, lines in cases:
            with self.subTest(markup=markup):
                files = {
                    "Assets/Ui.uxml": '<ui:UXML xmlns:ui="UnityEngine.UIElements">\n' + markup + "\n</ui:UXML>",
                    "Assets/Colours.uss": "",
                }
                fact = next(fact for fact in build_unity_facts(files, {}, {}) if fact.path == "Assets/Ui.uxml")
                self.assertEqual([(ref.target, ref.line) for ref in fact.refs],
                                 [(("Assets/Colours.uss", ""), line) for line in lines])

    def test_consecutive_unprefixed_uxml_styles_keep_both_sources(self):
        files = {
            "Assets/Ui.uxml": '<ui:UXML xmlns:ui="UnityEngine.UIElements">\n'
                             '<Style src="First.uss" />\n<Style src="Second.uss" />\n</ui:UXML>',
            "Assets/First.uss": "",
            "Assets/Second.uss": "",
        }
        fact = next(fact for fact in build_unity_facts(files, {}, {}) if fact.path == "Assets/Ui.uxml")
        self.assertEqual([(ref.target, ref.line) for ref in fact.refs], [
            (("Assets/First.uss", ""), 2), (("Assets/Second.uss", ""), 3),
        ])

    def test_full_project_inventory_links_and_projection(self):
        files = {
            "ProjectSettings/ProjectVersion.txt": "m_EditorVersion: 6000.0.32f1\n",
            "Assets/Loader.cs": 'class Loader { void Start() { Resources.Load<object>("Tile"); SceneManager.LoadScene("Level"); } }',
            "Assets/Resources/Tile.prefab": "%YAML 1.1\n--- !u!1 &1\nGameObject: {}\n",
            "Assets/Resources/Tile.prefab.meta": f"guid: {GUID}\n",
            "Assets/Level.unity": scene(22, "little"),
            "Assets/Ui.uxml": '<ui:Style src="Colours.uss" />',
            "Assets/Colours.uss": "Button { color: blue; }",
            "Assets/Materials/Core.shader": '#include "Lighting.hlsl"',
            "Assets/Materials/Lighting.hlsl": "float4 Glow;",
            "Assets/Main.asmdef": '{"name": "Game.Main", "references": ["Game.Core"]}',
            "Assets/Core.asmdef": '{"name": "Game.Core"}',
            "Packages/manifest.json": '{"dependencies": {"game.local": "file:game.local"}}',
            "Packages/game.local/package.json": '{"name": "game.local"}',
            "Assets/Other.png": b"\x89PNG\r\n\x1a\n" + bytes(9000),
            "Assets/Motion.anim": "%YAML 1.1\n--- !u!74 &1\nAnimationClip:\n  m_FloatCurves:\n"
                                  "  - curve:\n      key: " + "a" * 550000 + "\n  m_Name: motion\n",
            "Assets/Broken.asset": "%YAML 1.1\n--- !u!114 &7\nMonoBehaviour:\n"
                                   "  m_Thing: {fileID: 1, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa, type: 3}\n",
            "Library/PackageCache/Vendor/Thing.cs": "class Ignored {}",
        }
        with TemporaryDirectory() as root:
            base = Path(root)
            for name, data in files.items():
                path = base / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data.encode() if isinstance(data, str) else data)
            reader = CSharpCallReader()
            loaded = LocalSourceTree().load("game", root, (reader,))
            self.assertIn("Assets/Other.png", loaded.files)
            self.assertNotIn("Library/PackageCache/Vendor/Thing.cs", loaded.files)
            self.assertIn("m_Name: motion", loaded.files["Assets/Motion.anim"])
            self.assertLess(len(loaded.files["Assets/Motion.anim"]), 500)
            self.assertTrue({"U01_missing_meta", "U02_broken_guid", "U05_unindexed_vendor_guard"} <= {
                item.reason for item in loaded.unread
            })
            facts = {item.path: item for item in reader.read("game", loaded.files)}
            graph = {(path, ref.target[0]) for path, fact in facts.items() for ref in fact.refs if ref.target}
            self.assertIn(("Assets/Loader.cs", "Assets/Resources/Tile.prefab"), graph)
            self.assertIn(("Assets/Loader.cs", "Assets/Level.unity"), graph)
            self.assertIn(("Assets/Level.unity", "Assets/Resources/Tile.prefab"), graph)
            self.assertIn(("Assets/Ui.uxml", "Assets/Colours.uss"), graph)
            self.assertIn(("Assets/Materials/Core.shader", "Assets/Materials/Lighting.hlsl"), graph)
            self.assertIn(("Assets/Main.asmdef", "Assets/Core.asmdef"), graph)
            self.assertIn(("Packages/manifest.json", "Packages/game.local/package.json"), graph)

    def test_pinned_evidence_only_streams_the_original_blob(self):
        vcs = Mock(spec=GitVersionControl)
        vcs.head.return_value = "original"
        vcs.branch_read.return_value = "main"
        vcs.blob_sha.return_value = "a" * 40
        vcs.map_blob_size.return_value = len(scene(22, "little"))
        vcs.exists.return_value = True
        vcs.ancestry.return_value = True
        vcs.show.side_effect = AssertionError("binary scene was opened as text")
        vcs.stream_blob.return_value = nullcontext(io.BytesIO(scene(22, "little")))
        source = Source("game", "unity", "/repo/game", "main")
        loc = Locator("unity", {"path": "Assets/Level.unity", "line": 4})
        adapter = CodeEvidenceAdapter(vcs)
        anchor = adapter.anchor(source, loc)
        vcs.stream_blob.assert_not_called()
        self.assertEqual(adapter.is_current(source, loc, anchor).status, DriftStatus.SAME)
        self.assertIn(GUID, adapter.read(source, loc, anchor))
        vcs.head.return_value = "tip"
        vcs.blob_sha.side_effect = lambda src, commit, path: "a" * 40 if commit == "original" else "b" * 40
        self.assertEqual(adapter.is_current(source, loc, anchor).status, DriftStatus.CHANGED)
        self.assertIn(GUID, adapter.text_then(source, loc, anchor)[0])
        self.assertEqual(adapter.source_dates(source, [(loc, anchor)]), [unknown(CHANGED_SINCE)])
        vcs.exists.return_value = False
        self.assertEqual(adapter.is_current(source, loc, anchor).status, DriftStatus.GONE)
        self.assertEqual(adapter.source_dates(source, [(loc, anchor)]), [unknown(CHANGED_SINCE)])
        vcs.stream_blob.assert_called_once_with(source, "a" * 40)

    def test_isolation_pointer_and_persistent_projection(self):
        with TemporaryDirectory() as root:
            path = Path(root)
            (path / "ordinary.png").write_bytes(b"PNG")
            (path / "ordinary.asset").write_text("an unrelated extension", encoding="utf-8")
            loaded = LocalSourceTree().load("code", root, (CSharpCallReader(),))
            self.assertEqual(loaded.files, {})
            key = unity_key("Assets/Level.unity", "100644", "a" * 40)
            projected = project(key[1], scene(22, "little"))
            UnityAssetCache(path / "cache").put(key, projected)
            self.assertEqual(UnityAssetCache(path / "cache").get(key), projected)
        pointer = b"version https://git-lfs.github.com/spec/v1\noid sha256:1111111\nsize 8\n"
        self.assertIn("Git LFS", project("Assets/Level.unity", pointer))

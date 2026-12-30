"""Unity projects through the file loader, C# reader, and pinned evidence adapter."""

import io
import struct
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from kagkit.adapters.cache.unity_asset_cache import UnityAssetCache
from kagkit.adapters.call_graph.csharp_calls import CSharpCallReader
from kagkit.adapters.call_graph.unity_map import unity_blob, unity_excerpt, unity_key
from kagkit.adapters.evidence.code_adapter import CodeEvidenceAdapter
from kagkit.adapters.route_map.source_tree import LocalSourceTree
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.domain.model import DriftStatus, Locator, Source
from kagkit.domain.source_date import CHANGED_SINCE, unknown
from kagkit.domain.unity_project import BINARY_NOTICE

GUID = "1258a9f3d421ef67015510967ede183c"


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
                    text = unity_blob("Assets/Level.unity", io.BytesIO(scene(version, order, type_tree=True)))
                    self.assertIn(GUID, unity_excerpt(text, 1, 8))
        self.assertEqual(unity_blob("Assets/Bad.unity", io.BytesIO(b"UnityFS\0unreadable")), BINARY_NOTICE)
        self.assertEqual(unity_blob("Assets/Short.unity", io.BytesIO(scene(22, "little")[:-4])), BINARY_NOTICE)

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
            projected = unity_blob(key[1], io.BytesIO(scene(22, "little")))
            UnityAssetCache(path / "cache").put(key, projected)
            self.assertEqual(UnityAssetCache(path / "cache").get(key), projected)
        pointer = b"version https://git-lfs.github.com/spec/v1\noid sha256:1111111\nsize 8\n"
        self.assertIn("Git LFS", unity_blob("Assets/Level.unity", io.BytesIO(pointer)))

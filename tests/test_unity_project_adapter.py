"""Unity projects through the file loader, C# reader, and pinned evidence adapter."""

import io
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from kagkit.adapters.cache.unity_asset_cache import UnityAssetCache
from kagkit.adapters.call_graph.csharp_calls import CSharpCallReader
from kagkit.adapters.call_graph.unity_map import unity_blob, unity_excerpt, unity_key
from kagkit.adapters.route_map.source_tree import LocalSourceTree
from kagkit.domain.unity_project import BINARY_NOTICE

GUID = "1258a9f3d421ef67015510967ede183c"


def scene(version: int, endian: str, guid: str = GUID) -> bytes:
    order = ">" if endian == "big" else "<"
    integer = lambda value: struct.pack(order + "i", value)
    size = 48 if version >= 22 else 20
    meta = bytearray(b"6000.0.32f1\0")
    meta.extend(integer(19) + b"\0" + integer(1))
    meta.extend(integer(114) + bytes(version >= 16) + bytes(2 * (version >= 17)) + bytes(32 if version >= 16 else 16))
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
        for version in (15, 16, 17, 19, 21, 22):
            for order in ("big", "little"):
                with self.subTest(version=version, order=order):
                    text = unity_blob("Assets/Level.unity", io.BytesIO(scene(version, order)))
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
            "Assets/Ui.uxml": "<ui:UXML />",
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

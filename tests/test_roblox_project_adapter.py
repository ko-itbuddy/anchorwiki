"""Roblox asset projection, graph evidence, and committed source boundaries."""

from __future__ import annotations

import base64
import io
import json
import struct
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import tests  # noqa: F401
from kagkit.adapters.call_graph.reader import LuauCallReader
from kagkit.adapters.call_graph.roblox_assets import project_blob, read_xml
from kagkit.adapters.evidence.code_adapter import CodeEvidenceAdapter
from kagkit.adapters.route_map.commit_tree import CommitSourceTree
from kagkit.adapters.route_map.source_tree import LocalSourceTree
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.domain.model import DriftStatus, Locator, Source
from kagkit.domain.roblox_project import BINARY_MAGIC, HEADER_BYTES
from tests.test_fresh_read import git

_XML = b"""<roblox>
  <Item class="Model" referent="root">
    <Properties><string name="Name">Level</string><Ref name="PrimaryPart">part</Ref></Properties>
    <Item class="MeshPart" referent="part">
      <Properties><string name="Name">Floor</string><Content name="MeshId"><url>rbxassetid://42</url></Content></Properties>
    </Item>
    <Item class="ObjectValue" referent="pointer">
      <Properties><Ref name="Value">missing</Ref></Properties>
    </Item>
    <Item class="ModuleScript">
      <Properties><string name="Name">Actions</string><ProtectedString name="Source"><![CDATA[
local M = {}
local function run() return 1 end
function M:call() return run() end
return M
]]></ProtectedString></Properties>
    </Item>
    <Item class="Script">
      <Properties><ProtectedString name="Source"><![CDATA[
local Actions = require(script.Parent.Actions)
Actions:call()
]]></ProtectedString></Properties>
    </Item>
  </Item>
</roblox>
"""


class RobloxProjectTest(unittest.TestCase):
    def test_xml_graph_uses_original_lines(self) -> None:
        path = "games/world.rbxlx"
        facts, = LuauCallReader().read("game", {path: _XML.decode()})
        self.assertFalse(facts.error)
        edges = [(ref.rel, ref.from_qualname, ref.target, ref.line) for ref in facts.refs]
        self.assertIn(("uses_component", "Instance.Level.@PrimaryPart", (path, "Instance.Level.Floor"), 3), edges)
        self.assertIn(("uses_component", "Instance.Level.Floor.@MeshId", (path, "rbxassetid://42"), 5), edges)
        self.assertIn(("calls", "Instance.Level.Actions.M.call", (path, "Instance.Level.Actions.run"), 14), edges)
        self.assertIn(("calls", "Instance.Level.Script", (path, "Instance.Level.Actions.M.call"), 21), edges)
        self.assertTrue(any("R04_broken_referent@8" in symbol.qualname for symbol in facts.symbols))

    def test_large_blobs_are_skipped_but_tags_and_attributes_are_read(self) -> None:
        tags = base64.b64encode(b"Walkable\0Spawn")
        attr = base64.b64encode(struct.pack("<II", 1, 5) + b"Ready\x03\x01")
        chunks = (
            b'<roblox><Item class="Part"><Properties><BinaryString name="Payload">',
            *(b"A" * HEADER_BYTES for _ in range(25)),
            b'</BinaryString><BinaryString name="Tags">' + tags + b'</BinaryString>',
            b'<BinaryString name="AttributesSerialize">' + attr + b'</BinaryString>',
            b'</Properties></Item><SharedStrings><SharedString>skip</SharedString></SharedStrings></roblox>',
        )
        items, _ = read_xml(chunks)
        self.assertEqual({p.name: p.value for p in items[0].properties}, {
            "Tags": "Walkable, Spawn", "AttributesSerialize": "Ready=True",
        })
        projection = project_blob("model.rbxmx", io.BytesIO(b"".join(chunks)))
        self.assertLess(len(projection), 1024)
        self.assertNotIn("Payload", projection)

    def test_invalid_xml_is_refused(self) -> None:
        for payload in (b"<!DOCTYPE roblox><roblox/>", b"<BinaryString/>", b"<roblox>"):
            with self.subTest(payload=payload):
                facts, = LuauCallReader().read("game", {"model.rbxmx": payload.decode()})
                self.assertTrue(facts.error)
        with patch("kagkit.adapters.call_graph.roblox_assets.XML_BYTES", 10):
            with self.assertRaisesRegex(ValueError, "byte limit"):
                read_xml([b"<roblox>", b"</roblox>"])

    def test_rojo_diagnostics_and_dependencies(self) -> None:
        files = {
            "games/a/a.project.json": json.dumps({"tree": {
                "Missing": {"$path": "absent"},
                "Optional": {"$path": {"optional": "absent"}},
                "Clash": {"$path": "Start.server.lua", "$className": "ModuleScript"},
            }}, indent=2),
            "games/a/Start.server.lua": "print('test')",
            "games/b/b.project.json": '{"tree":{"$path":"."}}',
            "wally.toml": '[dependencies]\nExample = "owner/example@1.0.0"\n',
            "wally.lock": '[[package]]\nname = "owner/example"\nversion = "1.0.0"\n',
            "aftman.toml": '[tools]\nrojo = "rojo-rbx/rojo@7.0.0"\n',
            "rokit.toml": '[tools]\nrojo = "rojo-rbx/rojo@7.0.0"\n',
            "selene.toml": 'std = "roblox"\n',
            "Panel.model.json": '{"ClassName":"Part"}',
            "init.meta.json": '{"className":"Folder","tags":["sample"]}',
        }
        facts = {fact.path: fact for fact in LuauCallReader().read("game", files)}
        names = [s.qualname for s in facts["games/a/a.project.json"].symbols if s.qualname.startswith("R")]
        self.assertEqual(len([name for name in names if name.startswith("R01_")]), 1)
        self.assertEqual(len([name for name in names if name.startswith("R02_")]), 1)
        self.assertFalse(facts["games/b/b.project.json"].error)
        for path in files.keys() - {"games/a/Start.server.lua"}:
            self.assertTrue(facts[path].symbols, path)

    def test_header_reads_at_most_one_block(self) -> None:
        binary = BINARY_MAGIC + struct.pack("<HII", 0, 2, 17)
        png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR" + struct.pack(">II", 40, 20)
        for name, raw, expected in (
            ("world.rbxl", binary, "R03_binary_place_notice"),
            ("model.rbxm", binary, "17 instances"),
            ("cover.png", png, "PNG 40"),
            ("model.obj", b"v 0 0 0\n", "OBJ header"),
            ("sound.ogg", b"OggS", "OGG header"),
            ("sound.mp3", b"ID3", "MP3 header"),
            ("model.fbx", b"; FBX", "FBX header"),
            ("large.rbxmx", b"version https://git-lfs.github.com/spec/v1\n", "Git LFS"),
        ):
            with self.subTest(name=name):
                stream = io.BytesIO(raw + b" " * HEADER_BYTES)
                self.assertIn(expected, project_blob(name, stream))
                self.assertEqual(stream.tell(), HEADER_BYTES)


class RobloxCommittedEvidenceTest(unittest.TestCase):
    def test_committed_text_keeps_manifest_and_caps_large_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git(root, "init", "-q", "-b", "main")
            (root / "default.project.json").write_text('{"tree":{"$path":"Big.luau"}}', encoding="utf-8")
            (root / "Big.luau").write_bytes(b" " * (1024 * 1024 + 1))
            (root / "Small.luau").write_text("return 1", encoding="utf-8")
            git(root, "add", ".")
            git(root, "commit", "-qm", "project")
            source = Source("game", "roblox", tmp, "main")
            vcs = GitVersionControl()
            tree = CommitSourceTree(vcs, {"game": (source, vcs.head(source))})
            loaded = tree.load("game", tmp, (LuauCallReader(),))
            self.assertIn("default.project.json", loaded.files)
            self.assertEqual(loaded.files["Small.luau"], "return 1")
            self.assertIn(("Big.luau", "too_large"), [(row.file, row.reason) for row in loaded.unread])

    def test_pinned_blob_increment_and_drift_without_show(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git(root, "init", "-q", "-b", "main")
            for i in range(48):
                (root / f"model{i}.rbxmx").write_bytes(_XML.replace(b"Level", f"Level{i}".encode()))
            path = root / "model0.rbxmx"
            git(root, "add", ".")
            git(root, "commit", "-qm", "models")
            source = Source("game", "roblox", tmp, "main")
            vcs = GitVersionControl()
            first = vcs.head(source)
            with patch.object(vcs, "show", side_effect=AssertionError("asset payload opened as text")):
                self._check_drift(root, path, source, vcs, first)

    def _check_drift(self, root: Path, path: Path, source: Source, vcs: GitVersionControl, first: str) -> None:
        reader = (LuauCallReader(),)
        pinned = {"game": (source, first)}
        memo: dict[tuple[str, str], str] = {}
        tree = CommitSourceTree(vcs, pinned, memo)
        path.write_bytes(_XML.replace(b"Level", b"Changed"))
        loaded = tree.load("game", str(root), reader)
        self.assertIn("Level0", loaded.files[path.name])
        self.assertIn("Changed", LocalSourceTree().load("game", str(root), reader).files[path.name])
        loc = Locator("roblox", {"path": path.name, "line": 3, "line_end": 3, "commit": first})
        adapter = CodeEvidenceAdapter(vcs)
        anchor = adapter.anchor(source, loc)
        self.assertEqual(anchor.data["blob_sha"], vcs.blob_sha(source, first, path.name))
        self.assertIn("Level0", adapter.read_full(source, loc, anchor)[1])
        self.assertEqual(adapter.is_current(source, loc, anchor).status, DriftStatus.SAME)
        git(root, "add", ".")
        git(root, "commit", "-qm", "change one model")
        pinned["game"] = source, vcs.head(source)
        with patch.object(vcs, "stream_blob", wraps=vcs.stream_blob) as stream:
            start = time.monotonic()
            loaded = tree.load("game", str(root), reader)
            self.assertLess(time.monotonic() - start, 5)
            self.assertEqual(stream.call_count, 1)
        self.assertIn("Changed", loaded.files[path.name])
        self.assertEqual(adapter.is_current(source, loc, anchor).status, DriftStatus.CHANGED)
        git(root, "rm", "-q", path.name)
        git(root, "commit", "-qm", "remove the model")
        self.assertEqual(adapter.is_current(source, loc, anchor).status, DriftStatus.GONE)

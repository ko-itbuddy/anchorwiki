"""Roblox asset projection, graph evidence, and committed source boundaries."""

from __future__ import annotations

import base64
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import tests  # noqa: F401
from kagkit.adapters.cache.roblox_asset_cache import RobloxAssetCache
from kagkit.adapters.call_graph.reader import LuauCallReader
from kagkit.adapters.call_graph.roblox_assets import asset_key, project_blob, read_xml
from kagkit.adapters.evidence.code_adapter import CodeEvidenceAdapter
from kagkit.adapters.route_map.commit_tree import CommitSourceTree
from kagkit.adapters.route_map.source_tree import LocalSourceTree
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.domain.model import DriftStatus, Locator, Source
from kagkit.domain.roblox_project import BINARY_MAGIC, BROKEN_PATH, HEADER_BYTES, wally_wrapper
from kagkit.domain.source_date import CHANGED_SINCE, unknown
from tests.test_fresh_read import git
from tests.test_id_migration import _KB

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
    def test_wally_wrapper_requires_a_quoted_sibling_index_link(self) -> None:
        local = 'require(script.Parent._Index["scope_dep@1.0.0"]["dep"])'
        typed = (
            f"local REQUIRED_MODULE = {local}\n"
            "export type Alias = REQUIRED_MODULE.Alias\n"
            "export type Generic<T, U = T> = REQUIRED_MODULE.Generic<T, U>\n"
            "return REQUIRED_MODULE"
        )
        for text in (
            'return require(script.Parent._Index["dep"])',
            f"\n  -- Generated wrapper\n  return {local} ; \n-- End of wrapper\n",
            f"local REQUIRED_MODULE = {local}\nreturn REQUIRED_MODULE",
            typed,
        ):
            with self.subTest(text=text):
                self.assertTrue(wally_wrapper(text))
        for text in (
            'return require(script.Parent.Parent.Core._Index["Shared"])',
            'return require(other._Index["dep"])',
            'return require(script.Parent._Index["dep"][key])',
            'return require(script.Parent._Index["dep"]["mod"]["extra"])',
            'return require(script.Parent._Index["dep"] .. extra)',
            f"return {local}; print('extra')",
            typed.replace("script.Parent", "script.Parent.Parent.Core"),
            typed.replace("return REQUIRED_MODULE", "print('extra')\nreturn REQUIRED_MODULE"),
            typed.replace("REQUIRED_MODULE.Alias", "REQUIRED_MODULE.Alias print('extra')"),
            typed.replace("Generic<T, U = T>", "Generic<T> = number print('extra') export type Other<U>"),
        ):
            with self.subTest(text=text):
                self.assertFalse(wally_wrapper(text))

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
    def test_first_party_packages_remain_in_map_and_chunks(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        repo = root / "game"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        shared = "Packages/Shared.lua"
        first_party = {shared, "Packages/combat/init.luau", "games/Packages/Local.lua"}
        wrapper = "Packages/Wrapper.lua"
        vendor = {
            "Packages/_Index/dependency/init.luau",
            "ServerPackages/_Index/dependency/init.luau", "DevPackages/_Index/dependency/init.luau",
            "WallyPackages/dependency/init.luau",
        }
        for index, name in enumerate(sorted((first_party - {shared}) | vendor)):
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"local function action{index}() return 1 end\nreturn action{index}\n", encoding="utf-8")
        (repo / shared).write_text('return require(script.Parent.Parent.Core._Index["Shared"])\n', encoding="utf-8")
        (repo / wrapper).write_text(
            'return require(script.Parent._Index["scope_dep@1.0.0"]["dep"])\n', encoding="utf-8",
        )
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "game and Wally dependencies")
        vcs = GitVersionControl()
        source = Source("game", "roblox", str(repo), "main")
        reader = LuauCallReader()
        for tree in (LocalSourceTree(), CommitSourceTree(vcs, {"game": (source, vcs.head(source))})):
            with self.subTest(tree=type(tree).__name__):
                loaded = tree.load("game", str(repo), (reader,))
                self.assertEqual(set(loaded.files), first_party)
                self.assertEqual({fact.path for fact in reader.read("game", loaded.files)}, first_party)
        kb = _KB(root, "roblox-project")
        kb.source("game", repo, "roblox")
        kb.ingest()
        self.assertEqual({json.loads(chunk["locator_json"])["path"] for chunk in kb.rows().table("chunk")}, first_party)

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

    def test_pinned_blob_drift_dates_without_show(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git(root, "init", "-q", "-b", "main")
            path = root / "model.rbxmx"
            path.write_bytes(_XML)
            git(root, "add", ".")
            git(root, "commit", "-qm", "models")
            source = Source("game", "roblox", tmp, "main")
            vcs = GitVersionControl()
            first = vcs.head(source)
            with patch.object(vcs, "show", side_effect=AssertionError("asset payload opened as text")):
                self._check_drift(root, path, source, vcs, first)

    def _check_drift(self, root: Path, path: Path, source: Source, vcs: GitVersionControl, first: str) -> None:
        reader = (LuauCallReader(),)
        tree = CommitSourceTree(vcs, {"game": (source, first)})
        path.write_bytes(_XML.replace(b"Level", b"Changed"))
        loaded = tree.load("game", str(root), reader)
        self.assertIn("Level", loaded.files[path.name])
        self.assertIn("Changed", LocalSourceTree().load("game", str(root), reader).files[path.name])
        loc = Locator("roblox", {"path": path.name, "line": 3, "line_end": 3, "commit": first})
        adapter = CodeEvidenceAdapter(vcs)
        anchor = adapter.anchor(source, loc)
        self.assertEqual(anchor.data["blob_sha"], vcs.blob_sha(source, first, path.name))
        self.assertIn("Level", adapter.read_full(source, loc, anchor)[1])
        self.assertEqual(adapter.is_current(source, loc, anchor).status, DriftStatus.SAME)
        git(root, "add", ".")
        git(root, "commit", "-qm", "change one model")
        self.assertEqual(adapter.is_current(source, loc, anchor).status, DriftStatus.CHANGED)
        self.assertEqual(adapter.source_dates(source, [(loc, anchor)]), [unknown(CHANGED_SINCE)])
        git(root, "rm", "-q", path.name)
        git(root, "commit", "-qm", "remove the model")
        self.assertEqual(adapter.is_current(source, loc, anchor).status, DriftStatus.GONE)
        self.assertEqual(adapter.source_dates(source, [(loc, anchor)]), [unknown(CHANGED_SINCE)])

    def test_two_map_commands_only_open_changed_xml_blob(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        repo = root / "game"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        for i in range(48):
            (repo / f"model{i}.rbxmx").write_bytes(_XML.replace(b"Level", f"Level{i}".encode()))
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "models")
        kb = _KB(root, "roblox-project")
        kb.source("game", repo, "roblox")
        config = kb.dir / "kb.toml"
        with config.open("a", encoding="utf-8") as settings:
            settings.write('\n[fallback_ok]\ngame = "test without a language server"\n')
        cache = root / "cache"
        self.assertEqual(len(self._map_blobs(kb, cache)), 48)
        path = repo / "model0.rbxmx"
        path.write_bytes(_XML.replace(b"Level", b"Changed"))
        git(repo, "add", path.name)
        git(repo, "commit", "-qm", "change one model")
        changed = git(repo, "rev-parse", f"HEAD:{path.name}")
        start = time.monotonic()
        self.assertEqual(self._map_blobs(kb, cache), [changed])
        self.assertLess(time.monotonic() - start, 5)
        settings = config.read_text(encoding="utf-8")
        self.assertIn('cache = "sqlite-cache"', settings)
        config.write_text(settings.replace('cache = "sqlite-cache"', 'cache = "null"'), encoding="utf-8")
        self.assertEqual(len(self._map_blobs(kb, cache)), 48)

    def test_large_xml_projection_is_reused_across_map_commands(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        repo = root / "game"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        scripts = [
            b'<Item class="ModuleScript"><Properties><string name="Name">Script%d</string>'
            b'<ProtectedString name="Source"><![CDATA[--%s\nreturn %d]]></ProtectedString></Properties></Item>'
            % (index, b"x" * 100_000, index) for index in range(12)
        ]
        xml = b"<roblox>" + b"".join(scripts) + b"</roblox>"
        asset = repo / "world.rbxlx"
        asset.write_bytes(xml)
        self.assertGreater(len(project_blob(asset.name, io.BytesIO(xml)).encode("utf-8")), 1024 * 1024)
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "large world")
        kb = _KB(root, "roblox-project")
        kb.source("game", repo, "roblox")
        with (kb.dir / "kb.toml").open("a", encoding="utf-8") as settings:
            settings.write('\n[fallback_ok]\ngame = "test without a language server"\n')
        cache = root / "cache"
        self.assertEqual(self._map_blobs(kb, cache), [git(repo, "rev-parse", f"HEAD:{asset.name}")])
        (repo / "New.luau").write_text("return 1", encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "change another file")
        self.assertEqual(self._map_blobs(kb, cache), [])

    def test_missing_git_blob_is_retried_and_empty_blob_is_cached(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        repo = root / "game"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        name = "world.rbxlx"
        (repo / name).write_bytes(_XML)
        (repo / "empty.rbxmx").touch()
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "world and empty model")
        blob = git(repo, "rev-parse", f"HEAD:{name}")
        empty = git(repo, "rev-parse", "HEAD:empty.rbxmx")
        source = Source("game", "roblox", str(repo), "main")
        vcs = GitVersionControl()
        loc = Locator("roblox", {"path": name, "line": 3, "line_end": 3})
        adapter = CodeEvidenceAdapter(vcs)
        anchor = adapter.anchor(source, loc)
        self.assertEqual(anchor.data["blob_sha"], blob)
        loose = repo / ".git" / "objects" / blob[:2] / blob[2:]
        withheld = loose.rename(root / "withheld")
        cache = RobloxAssetCache(root / "cache")
        tree = CommitSourceTree(vcs, {"game": (source, vcs.head(source))}, cache)
        reader = LuauCallReader()
        try:
            loaded = tree.load("game", str(repo), (reader,))
            self.assertIn((name, "unreadable_file"), {(row.file, row.reason) for row in loaded.unread})
            self.assertIsNone(cache.get(asset_key(name, "100644", blob)))
            self.assertEqual(cache.get(asset_key("empty.rbxmx", "100644", empty)), loaded.files["empty.rbxmx"])
            with self.assertRaisesRegex(OSError, f"^git cat-file could not read blob {blob}$"):
                adapter.read_full(source, loc, anchor)
        finally:
            withheld.rename(loose)
        self.assertIn("Level", adapter.read_full(source, loc, anchor)[1])
        # A fresh cache reader must recover the same object ID.
        retry = CommitSourceTree(vcs, tree.sources, RobloxAssetCache(cache.root)).load("game", str(repo), (reader,))
        self.assertIn("Level", retry.files[name])

    def _map_blobs(self, kb: _KB, cache: Path) -> list[str]:
        command = """
import sys
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from scripts import map as map_cli

stream = GitVersionControl.stream_blob

def counted(self, source, blob):
    print("opened blob", blob)
    return stream(self, source, blob)

GitVersionControl.stream_blob = counted
raise SystemExit(map_cli.main(["--kb", sys.argv[1], "--servers", "off", "--dry-run"]))
"""
        run = subprocess.run(
            [sys.executable, "-c", command, str(kb.dir)],
            cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, "KAG_CACHE_DIR": str(cache)},
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return [line.removeprefix("opened blob ") for line in run.stdout.splitlines() if line.startswith("opened blob ")]

    def test_plain_sources_keep_media_out_of_roblox_catalog(self) -> None:
        repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        git(repo, "init", "-q", "-b", "main")
        (repo / "main.py").write_text("print('hello')", encoding="utf-8")
        (repo / "main.js").write_text("console.log('hello')", encoding="utf-8")
        (repo / "cover.png").write_bytes(b"sample")
        (repo / "sound.mp3").write_bytes(b"ID3")
        (repo / "aftman.toml").write_text('[tools]\nrojo = "rojo-rbx/rojo@7.0.0"\n', encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "ordinary files and media")
        vcs = GitVersionControl()
        source = Source("game", "code", str(repo), "main")
        reader = LuauCallReader()

        def catalog(tree: CommitSourceTree | LocalSourceTree) -> set[tuple[str, str]]:
            loaded = tree.load("game", str(repo), (reader,))
            return {(fact.path, symbol.qualname) for fact in reader.read("game", loaded.files) for symbol in fact.symbols}

        tip = vcs.head(source)
        self.assertEqual(catalog(LocalSourceTree()), set())
        self.assertEqual(catalog(CommitSourceTree(vcs, {"game": (source, tip)})), set())
        explicit = Source("game", "roblox-project", str(repo), "main")
        self.assertIn(("sound.mp3", "Asset"), catalog(CommitSourceTree(vcs, {"game": (explicit, tip)})))
        (repo / "wally.toml").write_text("[package]", encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "declare a Roblox project")
        for tree in (LocalSourceTree(), CommitSourceTree(vcs, {"game": (source, vcs.head(source))})):
            self.assertLessEqual({("cover.png", "Asset"), ("sound.mp3", "Asset")}, catalog(tree))

    def test_rojo_mounts_only_real_files_and_annex_pointers(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        git(root, "init", "-q", "-b", "main")
        links = {
            "broken.rbxmx": "missing.rbxmx",
            "external.txt": str(root.parent / "outside"),
            "annex.rbxmx": ".git/annex/objects/ab/cd/key/key",
            "annex.txt": ".git/annex/objects/ab/cd/key/key",
        }
        try:
            for name, target in links.items():
                (root / name).symlink_to(target)
        except OSError as error:
            self.skipTest(f"symlinks unavailable: {error}")
        rojo = "default.project.json"
        (root / rojo).write_text(json.dumps({"tree": {
            Path(name).stem + str(index): {"$path": name} for index, name in enumerate(links)
        }}), encoding="utf-8")
        git(root, "add", ".")
        git(root, "commit", "-qm", "Rojo mounts")
        source = Source("game", "code", str(root), "main")
        vcs = GitVersionControl()
        reader = LuauCallReader()
        for tree in (LocalSourceTree(), CommitSourceTree(vcs, {"game": (source, vcs.head(source))})):
            with self.subTest(tree=type(tree).__name__):
                loaded = tree.load("game", str(root), (reader,))
                self.assertIn("git-annex", loaded.files["annex.rbxmx"])
                self.assertNotIn("broken.rbxmx", loaded.files)
                facts = {fact.path: fact for fact in reader.read("game", loaded.files)}
                broken = [symbol.doc for symbol in facts[rojo].symbols if symbol.qualname.startswith(BROKEN_PATH)]
                self.assertEqual(len(broken), 2)
                self.assertEqual({desc.rsplit(" → ", 1)[-1] for desc in broken}, {"broken.rbxmx", "external.txt"})

    def test_asset_cache_caps_entries_and_refuses_links(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        cache = RobloxAssetCache(root / "cache")
        key = asset_key("model.rbxmx", "100644", "blob")
        value = project_blob("model.rbxmx", io.BytesIO(_XML))
        cache.put(key, value)
        self.assertEqual(cache.get(key), value)
        cache.put(key, "x" * (16 * 1024 * 1024 + 1))
        self.assertEqual(cache.get(key), value)
        file, = cache.folder.iterdir()
        saved = root / "saved"
        file.rename(saved)
        try:
            file.symlink_to(saved)
        except OSError as error:
            self.skipTest(f"symlinks unavailable: {error}")
        self.assertIsNone(cache.get(key))
        cache.put(key, "replacement")
        self.assertTrue(file.is_symlink())
        alias = root / "alias"
        alias.symlink_to(cache.root, target_is_directory=True)
        self.assertIsNone(RobloxAssetCache(alias).get(key))

    def test_asset_cache_evicts_oldest_projection_under_budget(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        cache = RobloxAssetCache(root / "cache")
        oldest, previous, latest = (asset_key("model.rbxmx", "100644", str(index)) for index in range(3))
        value = project_blob("model.rbxmx", io.BytesIO(_XML))
        cache.put(oldest, value)
        old_file, = cache.folder.iterdir()
        os.utime(old_file, (1, 1))
        cache.put(previous, value)
        with patch("kagkit.adapters.cache.roblox_asset_cache._CACHE_BYTES", 2 * old_file.stat().st_size):
            cache.put(latest, value)
        self.assertIsNone(cache.get(oldest))
        self.assertEqual(cache.get(previous), value)
        self.assertEqual(cache.get(latest), value)

"""Lua/Luau admission, server targets, static calls, and Rojo/Roblox relations."""

from __future__ import annotations

import ast
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch

import tests  # noqa: F401
from gungye_wiki.adapters.call_graph import luau_calls, roblox_map
from gungye_wiki.adapters.call_graph.definitions import defined_in, definitions_with_reason, has_definitions
from gungye_wiki.adapters.call_graph.reader import LuauCallReader, _ROBLOX_STUB
from gungye_wiki.adapters.lsp.catalog import load_catalog
from gungye_wiki.adapters.lsp.client import LspClient
from gungye_wiki.adapters.lsp.pool import ServerSession
from gungye_wiki.adapters.lsp.workspace import Workspace
from gungye_wiki.domain.cache_policy import DEFAULT_CODE_ALLOW_EXTENSIONS
from gungye_wiki.domain.code_files import map_reads, without_reader
from gungye_wiki.domain.left_out import CODE_ENDINGS
from gungye_wiki.ports.lsp import Place, ServerFailed
from tests.test_fresh_read import git
from tests.living_codec import WikiCodec
from tests.test_id_migration import _KB
from tests.test_map_kb import PINNED, StandIn, run
from tests.test_route_map import NEEDS_PARSERS
from scripts import add_source, check, extract, fetch, ingest, init, update
from scripts import map as map_cli

_MODULE = """local M = {}
local function baz() return 1 end
function M.foo() return baz() end
function M:bar() return self:foo() end
return M
"""
_ROJO = {
    "tree": {
        "$className": "DataModel",
        "ReplicatedStorage": {"$className": "ReplicatedStorage", "Shared": {"$path": "shared"}},
        "ServerScriptService": {"$path": "server"},
        "StarterPlayer": {"StarterPlayerScripts": {"$path": "client"}},
    },
}
_FILES = {
    "suite/default.project.json": json.dumps(_ROJO),
    "suite/shared/Math/init.lua": _MODULE,
    "suite/server/Main.server.luau": """local RS = game:GetService("ReplicatedStorage")
local Math = require(RS:WaitForChild("Shared").Math)
local Helper = require(script.Parent.Helper)
local Client = require(game.StarterPlayer.StarterPlayerScripts.Client)
local function run()
    Math.foo()
    Helper.foo()
    Client.foo()
end
""",
    "suite/server/Helper.luau": _MODULE,
    "suite/client/Client.luau": _MODULE,
}
_COMMON = """local NetCore = require("./NetCore")
local remote = NetCore.event("BuyShipWithGold")
local request = NetCore.func("ProfileSync")
local actions = game:GetService("ReplicatedStorage"):WaitForChild("CombatImpact")
local store = game:GetService("DataStoreService")
local marketplace = game:GetService("MarketplaceService")
local collection = game:GetService("CollectionService")
"""


class LuauRobloxMapTest(unittest.TestCase):
    def test_code_symbol_chunks_keep_nested_luau_functions_with_their_owner(self) -> None:
        code = """local Module = {}
function Module:outer()
    local function inner()
        return 1
    end
    return inner()
end
function Module.next()
    return 2
end
return Module
"""
        for path in ("module.lua", "module.luau"):
            with self.subTest(path=path):
                self.assertTrue(has_definitions(path))
                pieces = defined_in(path, code)
                self.assertIsNotNone(pieces)
                assert pieces is not None
                self.assertEqual([(p.name, p.line, p.line_end) for p in pieces if p.piece], [
                    ("Module.outer", 2, 7), ("Module.next", 8, 10),
                ])
                index, reason = definitions_with_reason(path, code)
                self.assertEqual(reason, "")
                self.assertEqual((index or {})["function", "Module.outer"], (2,))

    def test_ingest_keeps_game_chunks_and_excludes_wally_vendor_scripts(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        repo = root / "game"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        for folder, symbol in (
            ("src", "gameAction"), ("Packages/_Index/provider", "packageAction"),
            ("ServerPackages", "serverPackageAction"), ("DevPackages", "devPackageAction"),
            ("nested/_Index", "indexedPackageAction"),
        ):
            module = repo / folder / "Module.luau"
            module.parent.mkdir(parents=True)
            module.write_text(f"local function {symbol}() return 1 end\nreturn {symbol}\n", encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "game and dependencies")
        kb = _KB(root, "roblox-project")
        kb.source("game", repo, "roblox")
        kb.ingest()
        chunks = list(kb.rows().table("chunk"))
        locators = [json.loads(chunk["locator_json"]) for chunk in chunks]
        self.assertEqual({locator["path"] for locator in locators}, {"src/Module.luau"})
        self.assertIn("gameAction", {locator.get("symbol") for locator in locators})

    def test_extensions(self) -> None:
        self.assertFalse(without_reader(["script.lua", "helper.luau"]))
        for ending in (".lua", ".luau"):
            self.assertTrue(map_reads("src/main" + ending))
            self.assertIn(ending, DEFAULT_CODE_ALLOW_EXTENSIONS)
            self.assertIn(ending, CODE_ENDINGS)
        self.assertEqual(LuauCallReader().language("game/default.project.json"), "rojo")

    def test_catalog_selects_pinned_targets_and_keeps_legacy_servers(self) -> None:
        mac = load_catalog(target="macos")
        legacy = {name: item for name, item in mac.items() if name != "luau"}
        self.assertEqual(set(legacy), {"angular", "csharp", "java", "php", "python", "spring", "typescript", "vue"})
        for target, asset, size in (
            ("macos", "macos", 7930866), ("linux-arm64", "linux-arm64", 4335149),
            ("linux-x86_64", "linux-x86_64", 4592684), ("windows-x86_64", "win64", 5505430),
        ):
            with self.subTest(target=target):
                catalog = load_catalog(target=target)
                pin = catalog.pop("luau")
                self.assertEqual(catalog, legacy)
                self.assertEqual((pin.version, pin.languages, pin.license), ("1.71.0", ("luau", "lua"), "MIT"))
                self.assertEqual((pin.kind, pin.size), ("zip", size))
                self.assertTrue(pin.source.endswith(f"1.71.0/luau-lsp-{asset}.zip"))
                self.assertEqual(len(pin.sha256), 64)
                self.assertEqual(pin.command[0].endswith(".exe"), target.startswith("windows-"))
        self.assertEqual(load_catalog(target="other-test")["luau"].source, "")

    def test_nested_rojo_project_imports_and_calls(self) -> None:
        reader = LuauCallReader()
        facts = {fact.path: fact for fact in reader.read("game", _FILES)}
        main = facts["suite/server/Main.server.luau"]
        self.assertEqual([ref.target for ref in main.refs if ref.rel == "imports"], [
            ("suite/shared/Math/init.lua", ""), ("suite/server/Helper.luau", ""), ("suite/client/Client.luau", ""),
        ])
        self.assertEqual([ref.target for ref in main.refs if ref.rel == "calls" and ref.from_qualname == "run"], [
            ("suite/shared/Math/init.lua", "M.foo"), ("suite/server/Helper.luau", "M.foo"),
            ("suite/client/Client.luau", "M.foo"),
        ])
        math = facts["suite/shared/Math/init.lua"]
        self.assertEqual([(s.kind, s.qualname) for s in math.symbols], [
            ("function", "baz"), ("function", "M.foo"), ("method", "M.bar"),
        ])
        self.assertEqual([r.target for r in math.refs], [(math.path, "baz"), (math.path, "M.foo")])
        self.assertTrue(all(fact.unaccounted == 0 for fact in facts.values()))

    def test_workspace_maps_only_supplied_sources(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "workspace"
            Workspace(root, "luau", _FILES)
            source = json.loads((root / "sourcemap.json").read_text(encoding="utf-8"))
            services = {child["name"]: child for child in source["children"]}
            math = services["ReplicatedStorage"]["children"][0]["children"][0]
            self.assertEqual(math["className"], "ModuleScript")
            self.assertEqual(math["filePaths"], ["suite/shared/Math/init.lua"])
            self.assertTrue((root / "suite/default.project.json").is_file())

    def test_shadowed_require_is_a_call(self) -> None:
        main, module = "main.luau", "module.luau"
        files = {main: 'local function require(path) return path end\nrequire("./module")\n', module: _MODULE}
        facts = {fact.path: fact for fact in LuauCallReader().read("game", files)}
        self.assertEqual([(ref.rel, ref.target) for ref in facts[main].refs], [("calls", (main, "require"))])

    def test_remote_and_service_edges(self) -> None:
        files = {
            "NetCore.luau": """local M = {}
local root = game:GetService("ReplicatedStorage")
function M.event(name) return root:WaitForChild(name) end
function M.func(name) return root:WaitForChild(name) end
return M
""",
            "client.luau": _COMMON + """local function send()
    remote:FireServer()
    request:InvokeServer()
    actions:FireServer()
    marketplace:UserOwnsGamePassAsync(1, 2)
    collection:HasTag(actions, "Loot")
end
""",
            "server.lua": _COMMON + """local function receive()
    remote.OnServerEvent:Connect(function() end)
    request.OnServerInvoke = function() end
    actions.OnServerEvent:Connect(function() end)
    store:GetDataStore("Profiles")
    collection:AddTag(actions, "Loot")
    collection:GetTagged("Loot")
    collection:GetInstanceAddedSignal("Loot")
    marketplace.ProcessReceipt = function() end
end
""",
        }
        by_path = {f.path: f for f in LuauCallReader().read("game", files)}
        targets = {ref.name: ref.target for ref in by_path["client.luau"].refs}
        for name in ("BuyShipWithGold", "ProfileSync", "CombatImpact"):
            self.assertEqual(targets[name], ("server.lua", "receive"))
        self.assertEqual(targets["Loot"], ("server.lua", "Roblox.CollectionService.Loot"))
        names = {s.qualname for f in by_path.values() for s in f.symbols}
        self.assertTrue({
            "Roblox.RemoteEvent.BuyShipWithGold", "Roblox.RemoteFunction.ProfileSync", "Roblox.RemoteEvent.CombatImpact",
            "Roblox.DataStore.Profiles", "Roblox.MarketplaceService.ProcessReceipt",
            "Roblox.MarketplaceService.UserOwnsGamePassAsync", "Roblox.CollectionService.Loot",
        } <= names)

    def test_rojo_and_required_table_aliases_share_remote_identity(self) -> None:
        project = {"tree": {
            "ReplicatedStorage": {"CombatHit": {"$className": "RemoteEvent"}, "Remotes": {"$path": "Remotes.luau"}},
            "ServerScriptService": {"Handler": {"$path": "server.luau"}},
        }}
        files = {
            "default.project.json": json.dumps(project),
            "Remotes.luau": 'return { hit = game.ReplicatedStorage:WaitForChild("CombatHit") }',
            "client.luau": """local shared = game:GetService("ReplicatedStorage")
local bus = require(shared.Remotes).hit
local alias = bus
local function send() alias:FireServer() end
""",
            "server.luau": """local root = script.Parent.Parent
local bus = root.ReplicatedStorage.CombatHit
local function receive() bus.OnServerEvent:Connect(function() end) end
""",
        }
        facts = {f.path: f for f in LuauCallReader().read("game", files)}
        self.assertIn(("server.luau", "receive"),
                      [ref.target for ref in facts["client.luau"].refs if ref.name == "CombatHit"])
        self.assertIn("Roblox.RemoteEvent.CombatHit", [s.qualname for s in facts["server.luau"].symbols])

    def test_unverified_receivers_remain_ordinary_calls(self) -> None:
        files = {
            "client.luau": """local bus = {}
local function send() bus:FireServer() end
local game, Instance = {}, {}
game.ReplicatedStorage.CombatHit:FireServer()
local fake = Instance.new("RemoteEvent")
fake:FireServer()
local DataStoreService = {}
DataStoreService:GetDataStore("Profiles")
local NetCore = {}
NetCore.event("CombatHit"):FireServer()
NetCore.func("Sync"):InvokeServer()
local ProfileCore = {}
ProfileCore.newStore("Profiles")
local MarketplaceService = {}
MarketplaceService:UserOwnsGamePassAsync(1, 2)
local CollectionService = {}
CollectionService:GetTagged("Loot")
local missing = require("./missing")
missing.event("CombatHit"):FireServer()
""",
            "server.luau": """local bus = {}
local function receive() bus.OnServerEvent:Connect(function() end) end
""",
            "NetCore.luau": 'local M = {}\nfunction M.event(name) return {} end\nreturn M',
            "other.luau": 'local Net = require("./NetCore")\nNet.event("CombatHit"):FireServer()',
        }
        facts = LuauCallReader().read("game", files)
        self.assertFalse([s.qualname for f in facts for s in f.symbols if s.qualname.startswith("Roblox.")])
        calls = [ref for f in facts for ref in f.refs if ref.rel == "calls"]
        self.assertIn("FireServer", [ref.name for ref in calls])
        self.assertIn("Connect", [ref.name for ref in calls])
        self.assertEqual([ref.target for f in facts for ref in f.refs
                          if ref.rel == "calls" and ref.target and ref.target[0] != f.path],
                         [("NetCore.luau", "M.event")])

    def test_constructed_remotes_use_parent_path_or_allocation(self) -> None:
        files = {
            "client.luau": """local root = game:GetService("ReplicatedStorage")
local bus = root.CombatHit
local separate = Instance.new("RemoteFunction")
local function send() bus:FireServer() separate:InvokeServer() end
""",
            "server.luau": """local bus = Instance.new("RemoteEvent", game.ReplicatedStorage)
bus.Name = "CombatHit"
local separate = Instance.new("RemoteFunction")
local function receive()
    bus.OnServerEvent:Connect(function() end)
    separate.OnServerInvoke = function() end
end
""",
        }
        facts = {f.path: f for f in LuauCallReader().read("game", files)}
        self.assertIn(("server.luau", "receive"), [ref.target for ref in facts["client.luau"].refs])
        for file in facts.values():
            self.assertIn("Roblox.RemoteFunction.RemoteFunction", [s.qualname for s in file.symbols])
        self.assertFalse([r.target for r in facts["client.luau"].refs if r.name == "RemoteFunction"])

    def test_duplicate_constructed_remotes_under_same_parent_stay_separate(self) -> None:
        project = {"tree": {
            "ReplicatedStorage": {"$className": "ReplicatedStorage"},
            "ServerScriptService": {"$path": "server"},
        }}
        files = {
            "default.project.json": json.dumps(project),
            "server/Sender.luau": """local bus = Instance.new("RemoteEvent")
bus.Name = "CombatHit"
bus.Parent = game:GetService("ReplicatedStorage")
local unique = Instance.new("RemoteEvent")
unique.Name = "UniquePing"
unique.Parent = game:GetService("ReplicatedStorage")
local function send() bus:FireServer() unique.OnServerEvent:Connect(function() end) end
""",
            "server/Receiver.luau": """local bus = Instance.new("RemoteEvent")
bus.Name = "CombatHit"
bus.Parent = game:GetService("ReplicatedStorage")
local function receive() bus.OnServerEvent:Connect(function() end) end
""",
            "server/Lookup.luau": """local rs = game:GetService("ReplicatedStorage")
local function lookup()
    rs:WaitForChild("CombatHit"):FireServer()
    rs:WaitForChild("UniquePing"):FireServer()
end
""",
        }
        facts = {f.path: f for f in LuauCallReader().read("game", files)}
        self.assertFalse([r.target for r in facts["server/Sender.luau"].refs
                          if r.name == "CombatHit" and r.target and r.target[0] != "server/Sender.luau"])
        self.assertFalse([r.target for r in facts["server/Lookup.luau"].refs
                          if r.name == "CombatHit" and r.target and r.target[0] != "server/Lookup.luau"])
        self.assertIn(("server/Sender.luau", "send"),
                      [r.target for r in facts["server/Lookup.luau"].refs if r.name == "UniquePing"])

    def test_unknown_names_class_mismatch_and_rojo_overlap_isolate_remotes(self) -> None:
        project = {"tree": {
            "ReplicatedStorage": {
                "$className": "ReplicatedStorage",
                "UnnamedFolder": {"$className": "Folder"},
                "RojoDup": {"$className": "RemoteEvent"},
            },
            "ServerScriptService": {"$path": "server"},
        }}
        files = {
            "default.project.json": json.dumps(project),
            "server/Dynamic.luau": """local rs = game:GetService("ReplicatedStorage")
local dyn = Instance.new("RemoteEvent")
dyn.Name = "Combat" .. "Hit"
dyn.Parent = rs
local conflict = Instance.new("RemoteEvent")
conflict.Name = "Alpha"
conflict.Name = "Beta"
conflict.Parent = rs
local sibling = Instance.new("RemoteEvent")
sibling.Name = "FixedSibling"
sibling.Parent = rs
local function handle()
    dyn.OnServerEvent:Connect(function() end)
    conflict.OnServerEvent:Connect(function() end)
    sibling.OnServerEvent:Connect(function() end)
end
""",
            "server/Isolated.luau": """local target = game:GetService("ReplicatedStorage").UnnamedFolder
local unnamed = Instance.new("RemoteEvent", target)
local wrong = Instance.new("RemoteFunction", target)
wrong.Name = "WrongKind"
local dup = Instance.new("RemoteEvent", game:GetService("ReplicatedStorage"))
dup.Name = "RojoDup"
local function handle()
    unnamed.OnServerEvent:Connect(function() end)
    wrong.OnServerInvoke = function() end
    dup.OnServerEvent:Connect(function() end)
end
""",
            "server/Client.luau": """local rs = game:GetService("ReplicatedStorage")
local target = rs.UnnamedFolder
local function send()
    rs:WaitForChild("RemoteEvent"):FireServer()
    rs:WaitForChild("Alpha"):FireServer()
    rs:WaitForChild("Beta"):FireServer()
    rs:WaitForChild("FixedSibling"):FireServer()
    rs:WaitForChild("RojoDup"):FireServer()
    target:WaitForChild("RemoteEvent"):FireServer()
    target:WaitForChild("WrongKind"):FireServer()
end
""",
        }
        facts = {f.path: f for f in LuauCallReader().read("game", files)}
        client_refs = facts["server/Client.luau"].refs
        for blocked in ("Alpha", "Beta", "FixedSibling", "RojoDup", "WrongKind"):
            self.assertFalse([r.target for r in client_refs if r.name == blocked and r.target and r.target[0] != "server/Client.luau"], blocked)
        self.assertFalse([r.target for r in client_refs if r.name == "RemoteEvent" and r.target == ("server/Dynamic.luau", "handle")])
        self.assertIn(("server/Isolated.luau", "handle"), [r.target for r in client_refs if r.name == "RemoteEvent"])

    def test_unnamed_sibling_blocks_rojo_and_tree_lookups_until_removed(self) -> None:
        project = {"tree": {
            "ReplicatedStorage": {
                "$className": "ReplicatedStorage",
                "Ping": {"$className": "RemoteEvent"},
            },
            "ServerScriptService": {"$path": "server"},
        }}
        base_files = {
            "default.project.json": json.dumps(project),
            "server/PingHandler.luau": """local rs = game:GetService("ReplicatedStorage")
local function handle()
    rs:WaitForChild("Ping").OnServerEvent:Connect(function() end)
    rs:WaitForChild("Unlisted").OnServerEvent:Connect(function() end)
end
""",
            "server/PingSender.luau": """local rs = game:GetService("ReplicatedStorage")
local function send()
    rs.Ping:FireServer()
    rs.Unlisted:FireServer()
end
""",
        }
        with_dynamic = {
            **base_files,
            "server/Dynamic.luau": """local dyn = Instance.new("RemoteEvent", game:GetService("ReplicatedStorage"))
dyn.Name = "Dyn" .. "Name"
local function handleDyn()
    dyn.OnServerEvent:Connect(function() end)
end
return dyn
""",
            "server/AliasSender.luau": """local dyn = require("./Dynamic")
local function sendAlias()
    dyn:FireServer()
end
""",
        }
        facts = {f.path: f for f in LuauCallReader().read("game", with_dynamic)}
        sender_refs = facts["server/PingSender.luau"].refs
        for name in ("Ping", "Unlisted"):
            self.assertFalse([r.target for r in sender_refs if r.name == name and r.target and r.target[0] != "server/PingSender.luau"], name)
        self.assertIn(("server/Dynamic.luau", "handleDyn"), [r.target for r in facts["server/AliasSender.luau"].refs])

        clean_facts = {f.path: f for f in LuauCallReader().read("game", base_files)}
        clean_refs = clean_facts["server/PingSender.luau"].refs
        for name in ("Ping", "Unlisted"):
            self.assertIn(("server/PingHandler.luau", "handle"), [r.target for r in clean_refs if r.name == name], name)

    def test_empty_generic_type_args_and_type_aliases_preserve_export(self) -> None:
        box = """local M = {}
type Box<T = any> = T
export type Handler = <U>(U) -> U
function M.second() return 1 end
return if flag then M :: Box<> else M :: Box<>
"""
        facts = {f.path: f for f in LuauCallReader().read("game", {
            "box.luau": box, "main.luau": 'local B = require("./box")\nB.second()',
        })}
        self.assertIn(("box.luau", "M.second"), [ref.target for ref in facts["main.luau"].refs])

    def test_conditional_expressions_preserve_scope_and_export(self) -> None:
        source = """local M = {}
function M.first(flag, other)
    local x = if flag then a else if other then b else c
    local typed = if flag then 1 :: number else if other then (2 :: number | nil) else 3 :: any
    local cmp = if flag :: any and 1 :: number < 2 then a :: Map<string, Array<number>> else b
    x = if flag and other then yes() elseif not other then maybe() else no()
    use(0, if flag then one() else two(), {field = if other then three() else four()})
    if flag then ordinary() else alternate() end
    return (if other then result() else fallback())
end
function M.second() return 1 end
return M
"""
        parsed = luau_calls.parse_luau(source)
        self.assertEqual(parsed.exported, ("M",))
        self.assertEqual([(s.qualname, s.line, s.line_end) for s in parsed.symbols],
                         [("M.first", 2, 10), ("M.second", 11, 11)])
        self.assertEqual([site.name.value for site in parsed.sites if site.caller == "M.first"], [
            "yes", "maybe", "no", "one", "two", "three", "four", "use",
            "ordinary", "alternate", "result", "fallback",
        ])
        facts = {f.path: f for f in LuauCallReader().read("game", {
            "module.luau": source, "main.luau": 'local M = require("./module")\nM.second()',
        })}
        self.assertIn(("module.luau", "M.second"), [ref.target for ref in facts["main.luau"].refs])

    def test_stub_definitions_verify_type_without_cross_file_identity(self) -> None:
        files = {
            "client.luau": "local function send(bus: RemoteEvent) bus:FireServer() end",
            "server.luau": "local function receive(bus: RemoteEvent) bus.OnServerEvent:Connect(function() end) end",
        }
        lines = _ROBLOX_STUB.read_text(encoding="utf-8").splitlines()
        send = next(row for row, line in enumerate(lines) if line.strip().startswith("function FireServer("))
        event = next(row for row, line in enumerate(lines) if line.strip().startswith("OnServerEvent:"))

        def request(method: str, params: dict) -> list[dict]:
            if method != "textDocument/definition":
                return []
            uri = params["textDocument"]["uri"]
            row = send if uri.endswith("/client.luau") else event
            point = {"line": row, "character": 4}
            return [{"uri": _ROBLOX_STUB.as_uri(), "range": {"start": point, "end": point}}]

        with tempfile.TemporaryDirectory() as temp:
            servers, client = Mock(), Mock()
            client.request.side_effect = request
            workspace = Workspace(Path(temp) / "workspace", "luau", files)
            servers.open.return_value = ServerSession(
                cast(LspClient, client), workspace, "luau", {"documentSymbolProvider": True},
            )
            facts = LuauCallReader(servers).read("game", files)
        self.assertEqual(len(facts), 2)
        for fact in facts:
            self.assertIn("Roblox.RemoteEvent.bus", [s.qualname for s in fact.symbols])
            self.assertFalse([ref.target for ref in fact.refs if ref.target and ref.target[0] != fact.path])

    def test_server_definitions_take_precedence_and_failure_falls_back(self) -> None:
        servers, server = Mock(), Mock()
        servers.open.return_value = server
        files = {"module.luau": _MODULE}
        server.symbols.return_value = ()
        server.definition.return_value = [Place("module.luau", 3, 11, 14)]
        reader = LuauCallReader(servers)
        result = reader.read("game", files)[0]
        self.assertIn(("module.luau", "M.bar"), [ref.target for ref in result.refs])
        server.symbols.assert_called_once_with("module.luau")
        servers.done.assert_called_once_with(server)
        server.definition.side_effect = ServerFailed("stopped")
        self.assertEqual(reader.read("game", files), LuauCallReader().read("game", files))

    def test_comments_strings_and_limits(self) -> None:
        fixtures = ["--[=[ function Fake() end ]=]", "local text = [==[ Fake() ]==]",
                    'local text = "Fake()"', 'local text = `{ `Fake()` }`']
        parsed = luau_calls.parse_luau("\n".join(fixtures) + "\n" + _MODULE)
        self.assertEqual([site.name.value for site in parsed.sites if not site.access], ["baz", "foo"])
        hostile = [
            " " * (luau_calls.MAX_SOURCE + 1),
            "+" * (luau_calls.MAX_TOKENS + 1),
            "x(" * (luau_calls.MAX_DEPTH + 1),
            "function x() " * (luau_calls.MAX_DEPTH + 1),
        ]
        for source in hostile:
            with self.subTest(prefix=source[:10]):
                with self.assertRaises(luau_calls.LuauLimit):
                    luau_calls.parse_luau(source)
        for module in (luau_calls, roblox_map):
            source = Path(module.__file__).read_text(encoding="utf-8")
            imports = {
                name.name for node in ast.walk(ast.parse(source)) if isinstance(node, (ast.Import, ast.ImportFrom))
                for name in node.names
            }
            self.assertTrue(imports.isdisjoint({"re", "regex", "re.compile", "re.search"}))


_PARCEL = """local Parcel = {}
function Parcel.send(item)
    return item
end
return Parcel
"""
_DEPOT = """local Depot = {}
function Depot.register()
    local Parcel = require("./Parcel")
    Parcel.send(1)
end
function Depot.again()
    return require("./Parcel")
end
return Depot
"""


class _KnowsNothing(StandIn):
    def references(self, file: str, row: int, column: int) -> list:
        return []


@NEEDS_PARSERS
class LuauIntoKbTest(unittest.TestCase):
    """A `require` inside a function, in a KB whose only code the map alone reads."""

    pack = "code-repo"

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(self.root / "cache")))
        self.states: dict[str, str] = {}
        self.enterContext(patch.object(map_cli, "LocalServers", lambda **_: _KnowsNothing(self.states, {})))
        for module in (map_cli, check):
            self.enterContext(patch.object(module, "pinned_versions", lambda: PINNED))
        self.kb = self.root / "kb"
        self.done(init.main, "--kb", str(self.kb), "--pack", self.pack)

    def done(self, main, *args: str) -> str:
        code, out, err = run(main, *args)
        self.assertEqual(code, 0, (out, err))
        return out + err

    def source(self, name: str, files: dict[str, str], kind: str = "code") -> None:
        (self.root / name).mkdir()
        git(self.root / name, "init", "-b", "main")
        self.commit(name, files)
        self.done(add_source.main, name, f"../{name}", "--kb", str(self.kb), "--kind", kind, "--branch", "main")

    def commit(self, name: str, files: dict[str, str]) -> None:
        for path, text in files.items():
            (self.root / name / path).write_text(text, encoding="utf-8")
        git(self.root / name, "add", "-A")
        git(self.root / name, "commit", "-m", "files")

    def imports(self) -> list[tuple[str, str]]:
        rows = WikiCodec().read(str(self.kb / "dumps"))
        return [(e["src"], e["dst"]) for e in rows.table("edge") if e["rel"] == "imports"]

    def test_update_alone_indexes_it_and_the_merge_gate_passes(self) -> None:
        self.source("game", {"Parcel.luau": _PARCEL, "Depot.luau": _DEPOT})
        drawn = [("mod.game/Depot.luau", "mod.game/Parcel.luau")]
        for files in ({}, {"Parcel.luau": "-- changed\n" + _PARCEL}):
            if files:
                self.commit("game", files)
            self.done(update.main, "--kb", str(self.kb))
            self.done(check.main, "--kb", str(self.kb), "--gate", "merge")
            self.assertEqual(self.imports(), drawn)

    def test_update_needs_no_language_server_where_extract_reads_the_source(self) -> None:
        self.states.update(python="missing", luau="missing")
        self.source("tool", {"rates.py": "def rate(x):\n    return x\n", "limit.lua": "return 1\n"})
        self.assertIn("[map] ok, ", said := self.done(update.main, "--kb", str(self.kb)))
        self.assertIn("not needed", next(line for line in said.splitlines() if line.startswith("[map]")))
        self.done(check.main, "--kb", str(self.kb), "--gate", "merge")

    def test_extract_names_a_source_that_it_left_behind(self) -> None:
        self.source("tool", {"rates.py": "def rate(x):\n    return x\n"})
        self.source("game", {"Parcel.luau": _PARCEL})
        self.done(fetch.main, "--kb", str(self.kb))
        said = self.done(extract.main, "--kb", str(self.kb))
        self.assertIn("source 'game': no extractor of pack 'code-repo' takes its code, as Parcel.luau", said)

    def test_extract_names_it_when_only_a_document_gave_rows(self) -> None:
        self.source("game", {"Parcel.luau": _PARCEL})
        (self.root / "docs").mkdir()
        (self.root / "docs" / "guide.md").write_text("# Parcel\n\n`Parcel.send` takes one item.\n", encoding="utf-8")
        self.done(add_source.main, "docs", "../docs", "--kb", str(self.kb), "--kind", "doc")
        for command in (fetch.main, ingest.main):
            self.done(command, "--kb", str(self.kb))
        said = self.done(extract.main, "--kb", str(self.kb))
        self.assertIn("source 'game': no extractor of pack 'code-repo' takes its code, as Parcel.luau", said)


@NEEDS_PARSERS
class LuauIntoKbWithoutCodeRulesTest(unittest.TestCase):
    """A pack with no rule for code: the map is where its facts come from."""

    pack = "roblox-project"
    setUp, done, source, commit = LuauIntoKbTest.setUp, LuauIntoKbTest.done, LuauIntoKbTest.source, LuauIntoKbTest.commit

    def test_update_alone_draws_the_map_and_the_merge_gate_passes(self) -> None:
        self.source("game", {"Parcel.luau": _PARCEL, "Depot.luau": _DEPOT}, kind="roblox")
        self.done(update.main, "--kb", str(self.kb))
        self.done(check.main, "--kb", str(self.kb), "--gate", "merge")

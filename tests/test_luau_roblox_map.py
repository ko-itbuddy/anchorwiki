"""Lua/Luau admission, server targets, static calls, and Rojo/Roblox relations."""

from __future__ import annotations

import ast
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import tests  # noqa: F401
from kagkit.adapters.call_graph import luau_calls, roblox_map
from kagkit.adapters.call_graph.reader import LuauCallReader
from kagkit.adapters.lsp.catalog import load_catalog
from kagkit.adapters.lsp.workspace import Workspace
from kagkit.domain.cache_policy import DEFAULT_CODE_ALLOW_EXTENSIONS
from kagkit.domain.code_files import map_reads, without_reader
from kagkit.domain.left_out import CODE_ENDINGS
from kagkit.ports.lsp import Place, ServerFailed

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
_COMMON = """local NetCore = require(script.Parent.NetCore)
local remote = NetCore.event("BuyShipWithGold")
local request = NetCore.func("ProfileSync")
local actions = game:GetService("ReplicatedStorage"):WaitForChild("CombatImpact")
local store = game:GetService("DataStoreService")
local marketplace = game:GetService("MarketplaceService")
local collection = game:GetService("CollectionService")
"""


class LuauRobloxMapTest(unittest.TestCase):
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
    ProfileCore.newStore("Profiles")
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

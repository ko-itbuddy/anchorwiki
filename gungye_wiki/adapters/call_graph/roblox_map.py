"""Resolve Rojo module paths and map Roblox APIs named in Luau source."""

from __future__ import annotations

import json
import posixpath
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.adapters.call_graph.luau_calls import LUAU_ENDINGS, Chain, Parsed, Site, module_name, required_module
from gungye_wiki.adapters.call_graph.roblox_assets import mount_path, project_text
from gungye_wiki.domain.roblox_project import project_file, script_class
from gungye_wiki.domain.code_facts import RefFact, SymbolFact

_MAX_JSON = 1_000_000
_MAX_NODES = 100_000
_MAX_PATH = 48
PROJECT = "default.project.json"
SOURCEMAP = "sourcemap.json"


@dataclass
class _Node:
    name: str
    kind: str
    file: str = ""
    children: dict[str, _Node] = field(default_factory=dict)

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name, "className": self.kind,
            **({"filePaths": [self.file]} if self.file else {}),
            "children": [child.as_json() for child in self.children.values()],
        }


def _mounted(file: str, names: tuple[str, ...], parent: _Node) -> None:
    for name in names[:-1]:
        parent = parent.children.setdefault(name, _Node(name, "Folder"))
    if names[-1].split(".", 1)[0] != "init":
        name = module_name(file)
        parent = parent.children.setdefault(name, _Node(name, script_class(file)))
    parent.kind = script_class(file)
    if parent.file != file:
        parent.file = file if not parent.file else "?"


def _read_json(text: str) -> dict[str, Any]:
    if len(text) > _MAX_JSON:
        return {}
    try:
        decoded = json.loads(text)
    except (ValueError, RecursionError):
        return {}
    return decoded if isinstance(decoded, dict) else {}


class _Tree:
    def __init__(self, files: Mapping[str, str]) -> None:
        self.files = {p for p in files if p.lower().endswith(LUAU_ENDINGS)}
        self.folders: dict[str, list[str]] = {}
        self.budget = _MAX_NODES
        for path in sorted(self.files):
            parts = path.split("/")
            if len(parts) <= _MAX_PATH:
                for count in range(len(parts)):
                    self.folders.setdefault("/".join(parts[:count]) or ".", []).append(path)

    def _use(self, depth: int, steps: int = 1) -> None:
        self.budget -= steps
        if self.budget < 0 or depth > _MAX_PATH:
            raise ValueError("Rojo tree limit")

    def _mount(self, node: _Node, folder: str, value: str, depth: int) -> None:
        path = mount_path(folder, value)
        if path in self.files:
            node.file, node.kind = path, script_class(path)
        else:
            for file in self.folders.get(path, ()):
                parts = (file if path == "." else file[len(path) + 1:]).split("/")
                self._use(depth + len(parts), len(parts))
                _mounted(file, tuple(parts), node)

    def project(self, tree: dict[str, Any], folder: str, name: str, depth: int = 0) -> _Node:
        self._use(depth)
        node = _Node(name, "Folder" if depth else "DataModel")
        path, kind = tree.get("$path"), tree.get("$className")
        if isinstance(path, dict):
            path = path.get("optional")
        if isinstance(path, str):
            self._mount(node, folder, path, depth)
        if isinstance(kind, str):
            node.kind = kind
        for child, entry in tree.items():
            if not child.startswith("$") and isinstance(entry, dict):
                node.children[child] = self.project(entry, folder, child, depth + 1)
        return node

    def sourcemap(self, tree: dict[str, Any], folder: str, depth: int = 0) -> _Node:
        self._use(depth)
        name, kind = tree.get("name"), tree.get("className")
        if not isinstance(name, str) or not isinstance(kind, str):
            raise ValueError("invalid Rojo sourcemap")
        paths = tree.get("filePaths")
        matches = {p for value in paths if isinstance(value, str) and (p := mount_path(folder, value)) in self.files} \
            if isinstance(paths, list) else set()
        node = _Node(name, kind, next(iter(matches)) if len(matches) == 1 else "")
        children = tree.get("children")
        if isinstance(children, list):
            for child in children:
                if isinstance(child, dict):
                    added = self.sourcemap(child, folder, depth + 1)
                    node.children[added.name] = added
        return node


def _trees(files: Mapping[str, str]) -> Iterator[tuple[str, _Node]]:
    reader = _Tree(files)
    names = sorted(name for name in files if project_file(name) or posixpath.basename(name) == SOURCEMAP)
    mapped = {posixpath.dirname(name) for name in names if posixpath.basename(name) == SOURCEMAP and _read_json(files[name])}
    for path in names[:128]:
        folder = posixpath.dirname(path)
        basename = posixpath.basename(path)
        data = _read_json(project_text(files[path]))
        try:
            if basename == SOURCEMAP and data:
                yield folder, reader.sourcemap(data, folder)
            elif (basename != PROJECT or folder not in mapped) and isinstance(tree := data.get("tree"), dict):
                name = data.get("name")
                yield folder, reader.project(tree, folder, name if isinstance(name, str) else "game")
        except ValueError:
            continue


def _nodes(node: _Node, path: Chain = ()) -> Iterator[tuple[Chain, _Node]]:
    yield path, node
    for child in node.children.values():
        yield from _nodes(child, (*path, child.name))


def workspace_sourcemap(files: Mapping[str, str]) -> str:
    """Build a source-only Rojo sourcemap for the copied files, with workspace-relative paths."""
    trees = _trees(files)
    first = next(trees, None)
    if first is None:
        return ""
    _, root = first
    for _, other in trees:
        for name, child in other.children.items():
            root.children.setdefault(name, child)
    for _, node in _nodes(root):
        if node.file == "?":
            node.file = ""
    return json.dumps(root.as_json())


_SERVICES = frozenset({
    "ReplicatedStorage", "ReplicatedFirst", "ServerScriptService", "ServerStorage", "StarterGui",
    "StarterPack", "StarterPlayer", "Workspace", "Players", "Lighting", "SoundService",
    "Teams", "TextChatService", "DataStoreService", "MarketplaceService", "CollectionService",
})


@dataclass(frozen=True)
class _Instance:
    scope: Chain
    path: Chain
    kind: str = ""
    file: str = ""


class Modules:
    def __init__(self, files: Mapping[str, str]) -> None:
        self.files = {p for p in files if p.lower().endswith(LUAU_ENDINGS)}
        self.trees: list[dict[Chain, _Node]] = []
        self.folders: list[str] = []
        self.instances: dict[str, list[tuple[int, Chain]]] = {}
        for index, (folder, root) in enumerate(_trees(files)):
            instances = dict(_nodes(root))
            self.trees.append(instances)
            self.folders.append(folder)
            for chain, node in instances.items():
                if node.file in self.files:
                    self.instances.setdefault(node.file, []).append((index, chain))

    def _relative(self, file: str, name: str) -> str:
        if not name.startswith(("./", "../")) or not (path := mount_path(posixpath.dirname(file), name)):
            return ""
        if path in self.files:
            return path
        matches = {p for end in LUAU_ENDINGS for p in (path + end, path + "/init" + end) if p in self.files}
        return next(iter(matches)) if len(matches) == 1 else ""

    def resolve(self, file: str, chain: Chain) -> str:
        if len(chain) == 2 and chain[0] == "@string":
            return self._relative(file, chain[1])
        target = self.instance(file, chain)
        return target.file if target and target.file in self.files else ""

    def _origins(self, file: str, root: str) -> list[tuple[int, Chain]]:
        if root == "@script":
            return self.instances.get(file, [])
        relevant = {index for index, _ in self.instances.get(file, ())}
        if not relevant:
            enclosing = [(len(folder), i) for i, folder in enumerate(self.folders)
                         if not folder or file.startswith(folder + "/")]
            if enclosing:
                depth = max(length for length, _ in enclosing)
                relevant.update(i for length, i in enclosing if length == depth)
            elif len(self.trees) == 1:
                relevant.add(0)
        return [(i, ()) for i in sorted(relevant)] or [(-1, ())]

    def instance(self, file: str, chain: Chain) -> _Instance | None:
        if not chain or chain[0] not in {"@script", "@game"}:
            return None
        root, *tail = chain
        hits = set()
        for index, origin in self._origins(file, root):
            path = _instance_path(origin, tail)
            if not path:
                continue
            node = self.trees[index].get(path) if index >= 0 else None
            if node is None and (root == "@script" or path[0] not in _SERVICES):
                continue
            kind = node.kind if node else ""
            if len(path) == 1 and path[0] in _SERVICES and kind in {"", "Folder"}:
                kind = path[0]
            scope = ("@file", file) if index < 0 and self.trees else ("@tree", str(index))
            hits.add(_Instance(scope, path, kind, node.file if node else ""))
        return next(iter(hits)) if len(hits) == 1 else None


def _instance_path(origin: Chain, tail: list[str]) -> Chain:
    path = list(origin)
    for part in tail:
        if part.startswith("@parameter:"):
            return ()
        if part == "Parent":
            if not path:
                return ()
            path.pop()
        else:
            path.append(part.removeprefix("@child:"))
    return tuple(path)


_REMOTES = {
    "FireServer": ("RemoteEvent", False), "OnServerEvent": ("RemoteEvent", True),
    "InvokeServer": ("RemoteFunction", False), "OnServerInvoke": ("RemoteFunction", True),
    "FireClient": ("RemoteEvent", False), "FireAllClients": ("RemoteEvent", False),
    "OnClientEvent": ("RemoteEvent", True), "InvokeClient": ("RemoteFunction", False),
    "OnClientInvoke": ("RemoteFunction", True),
}
_COLLECTION = {"AddTag", "RemoveTag", "GetTagged", "HasTag", "GetInstanceAddedSignal", "GetInstanceRemovedSignal"}
_FACTORIES = {
    "event": ("NetCore", "RemoteEvent"), "func": ("NetCore", "RemoteFunction"),
    "newStore": ("ProfileCore", "DataStore"),
}
RobloxDeclaration = Callable[[str, Site, str], str]


@dataclass(frozen=True)
class _Use:
    file: str
    site: Site
    kind: str
    key: str
    role: str = ""
    scope: Chain = ()

    @property
    def line(self) -> int:
        return self.site.name.row + 1


class _Provenance:
    def __init__(self, parsed: Mapping[str, Parsed], modules: Modules, declaration: RobloxDeclaration) -> None:
        self.parsed = parsed
        self.modules = modules
        self.declaration = declaration
        self.tree_creations: dict[tuple[Chain, str], list[tuple[str, str, str]]] = {}
        self.unnamed_parents: set[Chain] = set()
        self._index_creations()

    def _index_creations(self) -> None:
        for file, code in self.parsed.items():
            for site in code.sites:
                if site.receiver != ("@instance",) or site.name.value != "new":
                    continue
                kind = _literal(site.arg)
                if kind not in {"RemoteEvent", "RemoteFunction"}:
                    continue
                allocation = f"{site.name.row}:{site.name.column}"
                chain = ("@new", kind, allocation)
                name = _creation_name(code.members, chain, kind)
                parent = self.receiver(file, code.members.get((*chain, "Parent"), ()), 1)
                if parent is not None and parent.scope and parent.scope[0] == "@tree":
                    parent_scope = (*parent.scope, *parent.path)
                    if name is None:
                        self.unnamed_parents.add(parent_scope)
                    else:
                        self.tree_creations.setdefault((parent_scope, name), []).append((file, allocation, kind))

    def remote_scope(self, file: str, site: Site, kind: str, instance: _Instance) -> Chain | None:
        base_scope = (*instance.scope, *instance.path[:-1])
        if not instance.scope or instance.scope[0] != "@tree":
            return base_scope
        if base_scope in self.unnamed_parents:
            return ("@ambiguous", file, f"{site.name.row}:{site.name.column}")
        key = instance.path[-1]
        candidates = self.tree_creations.get((base_scope, key), ())
        if not candidates:
            return base_scope
        tree_index = int(instance.scope[1])
        in_rojo = 0 <= tree_index < len(self.modules.trees) and instance.path in self.modules.trees[tree_index]
        if len(candidates) == 1 and not in_rojo:
            alloc_file, allocation, alloc_kind = candidates[0]
            return ("@allocation", alloc_file, allocation) if alloc_kind == kind else None
        return ("@ambiguous", file, f"{site.name.row}:{site.name.column}")

    def factory(self, file: str, receiver: Chain, method: str, key: str, depth: int = 0) -> tuple[str, str] | None:
        module, suffix = required_module(receiver)
        if suffix or not module or method not in _FACTORIES or depth >= _MAX_PATH:
            return None
        target = self.modules.resolve(file, module)
        owner, kind = _FACTORIES[method]
        if target not in self.parsed or module_name(target) != owner:
            return None
        exported = self.parsed[target].exported
        qualname = ".".join((*exported, method))
        returns = self.parsed[target].returns.get(qualname, ())
        marker = "@parameter:" + qualname
        for value in returns:
            resolved = tuple("@child:" + key if part == marker else part for part in value)
            instance = self.receiver(target, resolved, depth + 1)
            if instance is None or instance.kind not in ({"", kind} if kind != "DataStore" else {kind}):
                return None
        return (target, kind) if returns else None

    def receiver(self, file: str, chain: Chain, depth: int = 0) -> _Instance | None:
        if not chain or depth >= _MAX_PATH or len(chain) > _MAX_PATH:
            return None
        code = self.parsed[file]
        if chain[0] == "@require":
            module, suffix = required_module(chain)
            target = self.modules.resolve(file, module)
            if target in self.parsed and (export := self.parsed[target].export_value):
                return self.receiver(target, (*export, *suffix), depth + 1)
            return None
        if chain[0] == "@factory":
            _, method, key, *owner = chain
            if factory := self.factory(file, tuple(owner), method, key, depth + 1):
                return _Instance(("@module", factory[0]), (key,), factory[1])
            return None
        if chain[0] == "@new":
            return self._created(file, chain, depth)
        if chain[0] == "@store":
            _, key, *owner = chain
            parent = self.receiver(file, tuple(owner), depth + 1)
            if parent and parent.kind == "DataStoreService":
                return _Instance(parent.scope, (*parent.path, key), "DataStore")
            return None
        for end in range(len(chain), 0, -1):
            if chain[:end] in code.members:
                value = code.members[chain[:end]]
                return self.receiver(file, (*value, *chain[end:]), depth + 1) if value else None
        return self.modules.instance(file, chain)

    def _created(self, file: str, chain: Chain, depth: int) -> _Instance | None:
        if len(chain) != 3:
            return None
        members = self.parsed[file].members
        kind, allocation = chain[1:]
        name = _creation_name(members, chain, kind) or kind
        return _Instance(("@allocation", file, allocation), (name,), kind)


def _creation_name(members: Mapping[Chain, Chain], chain: Chain, kind: str) -> str | None:
    key = (*chain, "Name")
    if key not in members:
        return kind
    return _literal(members[key]) or None


def _literal(path: Chain) -> str:
    return path[1] if len(path) == 2 and path[0] == "@string" else ""


def _remote(file: str, site: Site, call: str, receiver: Chain, proof: _Provenance) -> _Use | None:
    kind, handler = _REMOTES[call]
    if handler and not (site.assigned or site.name.value == "Connect"):
        return None
    if not handler and site.access:
        return None
    instance = proof.receiver(file, receiver)
    if instance is not None and instance.kind not in {"", kind}:
        return None
    if instance is None and proof.declaration(file, site, call) != kind:
        return None
    key = instance.path[-1] if instance else (receiver[-1] if receiver else call).removeprefix("@child:")
    if instance is not None:
        resolved = proof.remote_scope(file, site, kind, instance)
        if resolved is None:
            return None
        scope = resolved
    else:
        scope = ("@file", file, *receiver)
    direction = "client" if call in {"FireClient", "FireAllClients", "OnClientEvent", "InvokeClient", "OnClientInvoke"} else "server"
    return _Use(file, site, kind, key, ("receive-" if handler else "send-") + direction, scope)


def _uses(file: str, site: Site, proof: _Provenance) -> Iterator[_Use]:
    call, receiver = site.name.value, site.receiver
    owner = receiver[-1] if receiver else ""
    key = _literal(site.arg)
    if call == "Connect" and owner in {"OnServerEvent", "OnClientEvent"}:
        call, receiver = owner, receiver[:-1]
    if call in _REMOTES:
        if use := _remote(file, site, call, receiver, proof):
            yield use
        return
    if key and (factory := proof.factory(file, receiver, call, key)):
        yield _Use(file, site, factory[1], key, scope=("@module", factory[0]))
        return
    service = _service_kind(call)
    if not service:
        return
    instance = proof.receiver(file, receiver)
    if instance is None or not instance.kind:
        if proof.declaration(file, site, call) != service:
            return
    elif instance.kind != service:
        return
    scope = (*instance.scope, *instance.path) if instance else ("@file", file, *receiver)
    if service == "DataStoreService" and key:
        yield _Use(file, site, "DataStore", key, scope=scope)
    elif service == "MarketplaceService":
        yield _Use(file, site, service, call, scope=scope)
    elif service == "CollectionService":
        tag = _literal(site.second_arg) if call in {"AddTag", "RemoveTag", "HasTag"} else key
        if tag:
            yield _Use(file, site, service, tag, "declare" if call == "AddTag" else "", scope)


def _service_kind(call: str) -> str:
    if call in {"GetDataStore", "GetOrderedDataStore"}:
        return "DataStoreService"
    if call in {"ProcessReceipt", "UserOwnsGamePassAsync"}:
        return "MarketplaceService"
    return "CollectionService" if call in _COLLECTION else ""


def _resource_name(use: _Use) -> str:
    return f"Roblox.{use.kind}.{use.key}"


def roblox_facts(
    parsed: Mapping[str, Parsed], beside: frozenset[str], modules: Modules, declaration: RobloxDeclaration,
) -> tuple[dict[str, list[SymbolFact]], dict[str, list[RefFact]]]:
    """Name resources at their source and link sends to a unique handler in the same scope."""
    proof = _Provenance(parsed, modules, declaration)
    groups: dict[tuple[str, str, Chain], list[_Use]] = {}
    for file, code in parsed.items():
        for site in code.sites:
            for use in _uses(file, site, proof):
                if len(use.key) <= 256:
                    groups.setdefault((use.kind, use.key, use.scope), []).append(use)
    symbols: dict[str, list[SymbolFact]] = {}
    refs: dict[str, list[RefFact]] = {}
    seen: set[tuple[str, str]] = set()
    for uses in groups.values():
        handlers: dict[str, list[_Use]] = {}
        for use in uses:
            if use.role.startswith("receive-"):
                handlers.setdefault(use.role, []).append(use)
        anchor = min(uses, key=lambda use: (not use.role.startswith("receive-"), use.role != "declare", use.file, use.line))
        qualname = _resource_name(anchor)
        if (anchor.file, qualname) in seen:
            qualname += f".{anchor.line}.{anchor.site.name.column + 1}"
        seen.add((anchor.file, qualname))
        symbols.setdefault(anchor.file, []).append(SymbolFact("function", qualname, anchor.line, anchor.site.end_row + 1))
        for use in uses:
            if use is anchor or use.file in beside:
                continue
            candidates = handlers.get("receive-" + use.role.removeprefix("send-"), ()) if use.role.startswith("send-") else ()
            target = (anchor.file, qualname)
            if len(candidates) == 1 and (handler := candidates[0].site.caller):
                target = (candidates[0].file, handler)
            refs.setdefault(use.file, []).append(RefFact(
                "calls", use.site.caller, target, use.line, use.site.end_row + 1, name=use.key,
            ))
    return symbols, refs

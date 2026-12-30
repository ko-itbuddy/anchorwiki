"""Resolve Rojo module paths and map Roblox APIs named in Luau source."""

from __future__ import annotations

import json
import posixpath
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from kagkit.adapters.call_graph.luau_calls import LUAU_ENDINGS, Chain, Parsed, Site, module_name
from kagkit.domain.code_facts import RefFact, SymbolFact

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


def _kind(file: str) -> str:
    stem = posixpath.splitext(file)[0]
    if stem.endswith(".server"):
        return "Script"
    if stem.endswith(".client"):
        return "LocalScript"
    return "ModuleScript"


def _mounted(file: str, names: tuple[str, ...], parent: _Node) -> None:
    for name in names[:-1]:
        parent = parent.children.setdefault(name, _Node(name, "Folder"))
    if names[-1].split(".", 1)[0] != "init":
        name = module_name(file)
        parent = parent.children.setdefault(name, _Node(name, _kind(file)))
    parent.kind = _kind(file)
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


def _inside(folder: str, path: str) -> str:
    if "\\" in path or ":" in path or path.startswith("/"):
        return ""
    joined = posixpath.normpath(posixpath.join(folder, path))
    return "" if joined == ".." or joined.startswith("../") else joined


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
        path = _inside(folder, value)
        if path in self.files:
            node.file, node.kind = path, _kind(path)
        else:
            for file in self.folders.get(path, ()):
                parts = (file if path == "." else file[len(path) + 1:]).split("/")
                self._use(depth + len(parts), len(parts))
                _mounted(file, tuple(parts), node)

    def project(self, tree: dict[str, Any], folder: str, name: str, depth: int = 0) -> _Node:
        self._use(depth)
        node = _Node(name, "Folder" if depth else "DataModel")
        path, kind = tree.get("$path"), tree.get("$className")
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
        matches = {p for value in paths if isinstance(value, str) and (p := _inside(folder, value)) in self.files} \
            if isinstance(paths, list) else set()
        node = _Node(name, kind, next(iter(matches)) if len(matches) == 1 else "")
        children = tree.get("children")
        if isinstance(children, list):
            for child in children:
                if isinstance(child, dict):
                    added = self.sourcemap(child, folder, depth + 1)
                    node.children[added.name] = added
        return node


def _trees(files: Mapping[str, str]) -> Iterator[_Node]:
    reader = _Tree(files)
    names = sorted(name for name in files if posixpath.basename(name) in {PROJECT, SOURCEMAP})
    for folder in sorted({posixpath.dirname(name) for name in names})[:64]:
        sourcemap = _read_json(files.get(posixpath.join(folder, SOURCEMAP), ""))
        project = _read_json(files.get(posixpath.join(folder, PROJECT), ""))
        tree = project.get("tree")
        try:
            if sourcemap:
                yield reader.sourcemap(sourcemap, folder)
            elif isinstance(tree, dict):
                name = project.get("name")
                yield reader.project(tree, folder, name if isinstance(name, str) else "game")
        except ValueError:
            continue


def _nodes(node: _Node, path: Chain = ()) -> Iterator[tuple[Chain, _Node]]:
    yield path, node
    for child in node.children.values():
        yield from _nodes(child, (*path, child.name))


def workspace_sourcemap(files: Mapping[str, str]) -> str:
    """Build a source-only Rojo sourcemap for the copied files, with workspace-relative paths."""
    trees = _trees(files)
    root = next(trees, None)
    if root is None:
        return ""
    for other in trees:
        for name, child in other.children.items():
            root.children.setdefault(name, child)
    for _, node in _nodes(root):
        if node.file == "?":
            node.file = ""
    return json.dumps(root.as_json())


class Modules:
    def __init__(self, files: Mapping[str, str]) -> None:
        self.files = {p for p in files if p.lower().endswith(LUAU_ENDINGS)}
        self.trees: list[dict[Chain, str]] = []
        self.instances: dict[str, list[tuple[int, Chain]]] = {}
        for index, root in enumerate(_trees(files)):
            instances: dict[Chain, str] = {}
            for chain, node in _nodes(root):
                if node.file in self.files:
                    instances[chain] = node.file
                    self.instances.setdefault(node.file, []).append((index, chain))
            self.trees.append(instances)

    def _relative(self, file: str, name: str) -> str:
        if not name.startswith(("./", "../")) or not (path := _inside(posixpath.dirname(file), name)):
            return ""
        if path in self.files:
            return path
        matches = {p for end in LUAU_ENDINGS for p in (path + end, path + "/init" + end) if p in self.files}
        return next(iter(matches)) if len(matches) == 1 else ""

    def resolve(self, file: str, chain: Chain) -> str:
        if len(chain) == 2 and chain[0] == "@string":
            return self._relative(file, chain[1])
        if len(chain) < 2:
            return ""
        root, *tail = chain
        if root == "script":
            origins = self.instances.get(file, ())
        elif root == "game":
            relevant = {index for index, _ in self.instances.get(file, ())}
            origins = [(i, ()) for i in relevant or range(len(self.trees))]
        else:
            return ""
        matches = set()
        for index, origin in origins:
            path = list(origin)
            for part in tail:
                if part == "Parent" and path:
                    path.pop()
                elif part != "Parent":
                    path.append(part)
            if target := self.trees[index].get(tuple(path)):
                matches.add(target)
        return next(iter(matches)) if len(matches) == 1 else ""


_REMOTES = {
    "FireServer": ("RemoteEvent", False), "OnServerEvent": ("RemoteEvent", True),
    "InvokeServer": ("RemoteFunction", False), "OnServerInvoke": ("RemoteFunction", True),
    "FireClient": ("RemoteEvent", False), "FireAllClients": ("RemoteEvent", False),
    "OnClientEvent": ("RemoteEvent", True), "InvokeClient": ("RemoteFunction", False),
    "OnClientInvoke": ("RemoteFunction", True),
}
_COLLECTION = {"AddTag", "RemoveTag", "GetTagged", "HasTag", "GetInstanceAddedSignal", "GetInstanceRemovedSignal"}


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


def _literal(path: Chain) -> str:
    return path[1] if len(path) == 2 and path[0] == "@string" else ""


def _remote(file: str, site: Site, call: str, receiver: Chain) -> _Use | None:
    if not receiver:
        return None
    kind, handler = _REMOTES[call]
    marker = "@event" if kind == "RemoteEvent" else "@func"
    if receiver[0] in {"@event", "@func"} and receiver[0] != marker:
        return None
    remote = receiver[-1]
    direction = "client" if call in {"FireClient", "FireAllClients", "OnClientEvent", "InvokeClient", "OnClientInvoke"} else "server"
    return _Use(file, site, kind, remote, ("receive-" if handler else "send-") + direction, receiver[:-1])


def _uses(file: str, site: Site) -> Iterator[_Use]:
    call, receiver = site.name.value, site.receiver
    owner = receiver[-1] if receiver else ""
    key = _literal(site.arg)
    if call == "Connect" and owner in {"OnServerEvent", "OnClientEvent"}:
        call, receiver = owner, receiver[:-1]
    if call in _REMOTES and (use := _remote(file, site, call, receiver)):
        yield use
    elif owner == "NetCore" and call in {"event", "func"} and key:
        yield _Use(file, site, "RemoteEvent" if call == "event" else "RemoteFunction", key, scope=("@" + call,))
    elif key and ((owner == "DataStoreService" and call in {"GetDataStore", "GetOrderedDataStore"})
                  or (owner == "ProfileCore" and call == "newStore")):
        yield _Use(file, site, "DataStore", key)
    elif owner == "MarketplaceService" and call in {"ProcessReceipt", "UserOwnsGamePassAsync"}:
        yield _Use(file, site, "MarketplaceService", call)
    elif owner == "CollectionService" and call in _COLLECTION:
        tag = _literal(site.second_arg) if call in {"AddTag", "RemoveTag", "HasTag"} else key
        if tag:
            yield _Use(file, site, "CollectionService", tag, "declare" if call == "AddTag" else "")


def _resource_name(use: _Use) -> str:
    return f"Roblox.{use.kind}.{use.key}"


def roblox_facts(
    parsed: Mapping[str, Parsed], beside: frozenset[str],
) -> tuple[dict[str, list[SymbolFact]], dict[str, list[RefFact]]]:
    """Name resources at their source and link sends to a unique handler in the same scope."""
    groups: dict[tuple[str, str, Chain], list[_Use]] = {}
    for file, code in parsed.items():
        for site in code.sites:
            for use in _uses(file, site):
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

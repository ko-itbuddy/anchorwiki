"""Follows an import that does not name a file beside it, and a name that a module passes on.

A specifier that does not begin with `.` is looked up in the `paths` and the `baseUrl` of the nearest tsconfig, then
in the packages of the same source: each `package.json` that was loaded gives its `name` to its folder.
"""

from __future__ import annotations

import json
import posixpath
from typing import Any

from gungye_wiki.adapters.lsp.workspace import _compiler_options, is_ts_config, read_jsonc
from gungye_wiki.adapters.route_map import ts_calls
from gungye_wiki.adapters.route_map.syntax import Node, named, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child

# The conditions of `exports` that lead to code, the first one that does wins.
_CONDITIONS = ("import", "module", "default", "require", "node")


class Linked(ts_calls.Project):
    def __init__(self, files: dict[str, str]) -> None:
        super().__init__()
        self._options = {posixpath.dirname(n): _compiler_options(files, n) for n in sorted(files) if is_ts_config(n)}  # tsconfig wins
        self._packages: dict[str, tuple[str, dict[str, Any]] | None] = {}  # None: two have this name
        self._built: dict[str, tuple[str, str]] = {}  # folder -> (where the build puts files, where their sources are)
        for name in sorted(files):
            folder, base = posixpath.split(name)
            if base == "package.json":
                data = _manifest(files[name])
                if isinstance(package := data.get("name"), str) and package:
                    self._packages[package] = None if package in self._packages else (folder, data)
            elif base == "tsconfig.json" and (folders := _build_folders(folder, files[name])):
                self._built[folder] = folders
        self._left: dict[ts_calls.Symbol, str] = {}  # an import that could not be followed -> the file that has it
        self._asking: set[tuple[str, str]] = set()
        self._passing: dict[str, list[Node]] = {}  # module -> its `export .. from` statements
        self._given: dict[tuple[str, int, int], dict[str, list[Node]]] = {}  # scope -> name -> the assignments in it

    def assignments(self, scope: ts_calls.Ref, name: str) -> list[Node]:
        """As `Project` answers, with one walk of each scope: the same names are asked for over and over."""
        if scope.ident not in self._given:
            found: dict[str, list[Node]] = {}
            for node in walk(scope.node):
                if node.type in ("assignment_expression", "augmented_assignment_expression"):
                    found.setdefault(text(child(node, "left")), []).append(node)
            self._given[scope.ident] = found
        return self._given[scope.ident].get(name, [])

    def module_of(self, importer: str, specifier: str) -> str | None:
        if not specifier.startswith("."):
            folder = posixpath.dirname(importer)
            while folder and folder not in self._options:
                folder = posixpath.dirname(folder)
            options = self._options.get(folder, {})
            fitting = [a for a in options.get("paths", {}) if _stands_for(a, specifier) is not None]
            names = [n for n in self._packages if specifier == n or specifier.startswith(f"{n}/")]
            name = max(names, key=len, default="")
            package = self._packages.get(name)
            if fitting:
                alias = max(fitting, key=lambda a: ("*" not in a, len(a.partition("*")[0])))
                targets, inner = options["paths"][alias], _stands_for(alias, specifier) or ""
                tried = [posixpath.join(options["pathsFrom"], t.replace("*", inner, 1)) for t in targets if isinstance(t, str)]
                if found := next((found for t in tried if (found := self._file(t))), None):
                    return found
                if package is None:
                    return None
            elif "baseUrl" in options and (found := self._file(posixpath.join(options["baseUrl"], specifier))):
                return found
            if package is not None:
                return self._in_package(*package, specifier[len(name):])
        return super().module_of(importer, specifier)

    def _file(self, path: str) -> str | None:
        return super().module_of("", "./" + posixpath.normpath(path))

    def _in_package(self, folder: str, manifest: dict[str, Any], below: str) -> str | None:
        """The module that `<name><below>` of this package names; `exports`, where given, names all there is."""
        if "exports" in manifest:
            target = _exported(manifest["exports"], f".{below}")
            written = [target] if target is not None and target.startswith("./") else []
        elif below:
            written = [below[1:]]
        else:
            written = [manifest[k] for k in ("module", "main") if isinstance(manifest.get(k), str) and manifest[k]] or ["index"]
        for one in written:
            path = posixpath.normpath(posixpath.join(folder, one))
            if found := self._file(path) or self._source_of(folder, path):
                return found
        return None

    def _source_of(self, folder: str, path: str) -> str | None:
        """The source of a built file, when the tsconfig of the package writes both folders."""
        out, root = self._built.get(folder, ("", ""))
        return self._file(root + path[len(out):]) if out and path.startswith(f"{out}/") else None

    def follow(self, symbol: ts_calls.Symbol, at: ts_calls.Ref, depth: int) -> ts_calls.Symbol:
        if symbol.kind != "import" or depth > ts_calls._DEPTH:
            return symbol
        target = self.module_of(at.file, symbol.source)
        found = self._passed_on(target, symbol.name, depth) if target is not None else None
        if found is None and (target is None or symbol.name != "*"):
            self._left[symbol] = at.file
        return found or symbol

    def _passed_on(self, module: str, name: str, depth: int) -> ts_calls.Symbol | None:
        """What `module` gives out as `name`: its own declaration, or one that it passes on."""
        if (module, name) in self._asking or depth > ts_calls._DEPTH:
            return None
        root = self.modules[module].root
        if module not in self._passing:
            self._passing[module] = [s for s in named(root.node) if s.type == "export_statement" and child(s, "source") is not None]
        stars = []
        for statement in self._passing[module]:
            where = ts_calls._string(child(statement, "source"))
            clause = next((c for c in named(statement) if c.type in ("export_clause", "namespace_export")), None)
            if clause is None:
                stars.append(where)
            elif clause.type == "namespace_export":
                if text(named(clause)[0]) == name:
                    return self.follow(ts_calls.Symbol("import", source=where, name="*"), root, depth + 1)
            else:
                for item in named(clause):
                    original = child(item, "name")
                    if text(child(item, "alias") or original) == name:
                        return self.follow(ts_calls.Symbol("import", source=where, name=text(original)), root, depth + 1)
        exported = self.exports(module).get(name)
        if isinstance(exported, str):
            found = self.table(root).get(exported)
            return self.follow(found, root, depth + 1) if found else None
        if isinstance(exported, ts_calls.Ref):
            kind = exported.node.type
            if kind in ts_calls._FUNCTIONS:
                return ts_calls.Symbol("func", exported)
            return ts_calls.Symbol("class", exported) if kind in ts_calls._CLASSES else ts_calls.Symbol("var", exported, owner=root)
        if name == "default":
            return None
        self._asking.add((module, name))
        try:
            there: list[ts_calls.Symbol] = []
            for where in stars:
                target = self.module_of(module, where)
                found = self._passed_on(target, name, depth + 1) if target is not None else None
                if found is not None and found not in there:
                    there.append(found)
        finally:
            self._asking.discard((module, name))
        return there[0] if len(there) == 1 else None

    def import_of(self, symbol: ts_calls.Symbol) -> tuple[ts_calls.Ref, Node] | None:
        """(module, statement) of an import that could not be followed."""
        if symbol not in self._left:
            return None
        root = self.modules[self._left[symbol]].root
        found = [
            s for s in named(root.node)
            if s.type in ("import_statement", "export_statement") and (source := child(s, "source")) is not None
            and ts_calls._string(source) == symbol.source
        ]
        return (root, next((s for s in found if symbol.name in text(s)), found[0])) if found else None


def _manifest(content: str) -> dict[str, Any]:
    try:
        data = json.loads(content.lstrip("\ufeff"))
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _build_folders(folder: str, content: str) -> tuple[str, str] | None:
    try:
        data = read_jsonc(content)
    except (ValueError, RecursionError):
        return None
    options = data.get("compilerOptions") if isinstance(data, dict) else None
    if not isinstance(options, dict) or not all(isinstance(options.get(k), str) for k in ("outDir", "rootDir")):
        return None
    out, root = (posixpath.normpath(posixpath.join(folder, options[k])) for k in ("outDir", "rootDir"))
    return out, root


def _exported(exports: object, path: str) -> str | None:
    """The file that `exports` gives for `.` or `./name`."""
    value, inner = None, ""
    if isinstance(exports, dict) and any(key.startswith(".") for key in exports):
        if path in exports:
            value = exports[path]
        elif fitting := [k for k in exports if "*" in k and _stands_for(k, path) is not None]:
            key = max(fitting, key=lambda k: len(k.partition("*")[0]))
            value, inner = exports[key], _stands_for(key, path) or ""
    elif path == ".":
        value = exports
    target = _condition(value)
    return target.replace("*", inner) if target is not None and inner else target


def _condition(value: object) -> str | None:
    if isinstance(value, str):
        return value
    if not isinstance(value, dict):
        return None
    return next((found for c in _CONDITIONS if c in value and (found := _condition(value[c])) is not None), None)


def _stands_for(alias: str, specifier: str) -> str | None:
    """What the `*` of an alias stands for in this import; None when the alias does not fit."""
    head, star, tail = alias.partition("*")
    if not star:
        return "" if alias == specifier else None
    fits = len(specifier) >= len(head) + len(tail) and specifier.startswith(head) and specifier.endswith(tail)
    return specifier[len(head):len(specifier) - len(tail)] if fits else None

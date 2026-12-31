"""Screens of Expo Router: a file below `app/` is a screen, and `router.push("/orders/1")` or `<Link href>` opens it.

The rules are those of the router: `(group)` is no part of an address, `[id]` is one parameter, and a file
without a default export is no screen. An address that is not written out, or not from the root, is a gap.
"""

from __future__ import annotations

import posixpath

from gungye_wiki.adapters.route_map.native_names import Components, Shown, destructured, name_of, nodes_of, opens, packages, taken_from
from gungye_wiki.adapters.route_map.syntax import Node, line, named, required, text
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import Project, Ref, Symbol, _arguments, _function, _string, _unwrap
from gungye_wiki.adapters.route_map.ts_screens import _ELEMENTS, _attributes, _given, _opening
from gungye_wiki.adapters.route_map.ts_values import Unreadable, assemble
from gungye_wiki.domain.code_map import is_test_file
from gungye_wiki.domain.route_map import PARAM, SAME_ORIGIN, SCREEN, Gap, Path, Route
from gungye_wiki.ports.route_map import ReadResult

EXPO = "expo-router"
_MOVES = ("push", "replace", "navigate", "dismissTo")
_LINKS = ("Link", "Redirect")
_PLATFORMS = (".ios", ".android", ".native", ".web")  # beside a file without the ending, which has the same address
_API = "+api"
_VERBS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")


def _is_group(segment: str) -> bool:
    return segment.startswith("(") and segment.endswith(")")


def _segment(written: str) -> str:
    return PARAM if written.startswith("[") and written.endswith("]") else written


class ExpoFiles:
    def __init__(self, repo: str, project: Project, result: ReadResult) -> None:
        self.repo, self.project, self.result = repo, project, result
        self.components = Components(project)

    def run(self) -> None:
        for root in self._roots():
            for name in self.project.modules:
                if name.startswith(root) and not is_test_file(name):
                    self._file(name, posixpath.splitext(name[len(root):])[0])

    def _roots(self) -> set[str]:
        """`app/` and `src/app/`: the outermost folder of that name in which a file uses the router."""
        found = set()
        for name, module in self.project.modules.items():
            folders = name.split("/")[:-1]
            if "app" in folders and EXPO in packages(module.root.node):
                found.add("/".join(folders[:folders.index("app") + 1]) + "/")
        return found

    def _file(self, name: str, stem: str) -> None:
        last = posixpath.basename(stem)
        if last == "_layout" or last.startswith("+") or last.endswith(_PLATFORMS):
            return
        serves = last.endswith(_API)
        parts = [p for p in stem.removesuffix(_API).split("/") if not _is_group(p)]
        parts = parts[:-1] if parts and parts[-1] == "index" else parts
        exported = [v for v in _VERBS if v in self.project.exports(name)] if serves else ["default"]
        for each in exported:
            found = self._exported(name, each)
            if found is None:
                continue
            node, shown = found
            verb = each if serves else SCREEN
            rest = next((p for p in parts if p.startswith("[...")), "")
            if rest:
                self.result.gaps.append(Gap("route", "path_parameter_not_one_part", self.repo, name, line(node), verb, "", rest))
                continue
            handler, file, where = shown or ("", "", (0, 0))
            self.result.routes.append(Route(self.repo, name, line(node), verb, tuple(map(_segment, parts)), handler,
                                            handler_file=file, handler_lines=where))

    def _exported(self, name: str, wanted: str) -> tuple[Node, Shown | None] | None:
        """(where the file exports it, the function meant); None when it exports nothing of that name."""
        root = self.project.modules[name].root
        for node in named(root.node):
            if node.type != "export_statement":
                continue
            source = child(node, "source")
            for item in (i for clause in named(node) if clause.type == "export_clause" for i in named(clause)):
                if text(child(item, "alias") or child(item, "name")) == wanted and source is not None:
                    symbol = Symbol("import", source=_string(source), name=text(child(item, "name")))
                    return item, self.components.of(self.project.follow(symbol, root, 0))
        exported = self.project.exports(name).get(wanted)
        if isinstance(exported, Ref):
            return exported.node, self.components.given(exported)
        if not isinstance(exported, str):
            return None
        symbol_here = self.project.table(root).get(exported)
        if symbol_here is None:
            return None
        at = symbol_here.ref.node if symbol_here.ref is not None else root.node
        return at, self.components.of(self.project.follow(symbol_here, root, 0))


class ExpoMoves:
    def __init__(self, repo: str, project: Project, result: ReadResult) -> None:
        self.repo, self.project, self.result = repo, project, result

    def run(self) -> None:
        for at in nodes_of(self.project):
            if at.node.type == "call_expression" and self._moves(at) and (given := _arguments(at.node)):
                self._opens(at, at.at(given[0]))
            elif at.node.type in _ELEMENTS and (tag := child(_opening(at.node), "name")) is not None:
                if taken_from(self.project, at.at(tag)) in [(EXPO, name) for name in _LINKS]:
                    href = _given(_attributes(at.node)[0].get("href"))
                    if href is not None:
                        self._opens(at, at.at(href))

    def _moves(self, call: Ref) -> bool:
        function = _function(call.node)
        if function is None:
            return False
        if function.type == "member_expression":
            return text(child(function, "property")) in _MOVES and self._routes(call.at(required(function, "object")))
        found = destructured(self.project, call.at(function)) if function.type == "identifier" else None
        return found is not None and found[0] in _MOVES and found[1] is not None and self._routes(found[1])

    def _routes(self, at: Ref) -> bool:
        """Whether an expression is `router`, or what `useRouter()` gives."""
        node = _unwrap(at.node)
        if node.type == "identifier":
            symbol = self.project.resolve(text(node), at.at(node))
            if symbol is not None and symbol.kind == "var" and symbol.ref is not None:
                at, node = symbol.ref, _unwrap(symbol.ref.node)
        if node.type == "call_expression":
            function = _function(node)
            return function is not None and taken_from(self.project, at.at(function)) == (EXPO, "useRouter")
        return taken_from(self.project, at.at(node)) == (EXPO, "router")

    def _opens(self, at: Ref, address: Ref) -> None:
        node = _unwrap(address.node)
        if node.type == "object":
            address = self.project.entries(address.at(node))[0].get("pathname", address)
        try:
            front, path = assemble(self.project.value(address), None, None)
        except Unreadable as error:
            opens(self.repo, self.result, at, error.reason, name_of(address.node))
            return
        if front == SAME_ORIGIN:  # another one leaves the app
            opens(self.repo, self.result, at, _screen(path))


def _screen(path: Path) -> Path:
    return tuple(_segment(p) for p in path if not _is_group(p))

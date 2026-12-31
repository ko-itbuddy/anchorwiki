"""Reads Code Connect: `figma.connect(Button, "https://www.figma.com/design/…?node-id=1-2")`.

https://developers.figma.com/docs/code-connect/react/
The component is followed to its definition as the map follows a call, by the language server or by the imports.
"""

from __future__ import annotations

from dataclasses import dataclass

from gungye_wiki.adapters.call_graph.reader import SEVERAL, TsFunctionCallReader, _Read
from gungye_wiki.adapters.call_graph.sites import FileCode, Site
from gungye_wiki.adapters.route_map import ts_calls, ts_packages
from gungye_wiki.adapters.route_map.syntax import Node, grammar_version, named, parse, text
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.domain.code_map import CodePlace
from gungye_wiki.domain.drawn_screens import NO_COMPONENT, NOT_WRITTEN_OUT, Address, Statement, address_of

_PACKAGE = "@figma/code-connect"
_OF_A_LIBRARY = "the component comes from a library"


@dataclass(frozen=True)
class _Said:
    line: int
    line_end: int
    name: str
    address: Address | None
    reason: str


def _written(node: Node) -> str | None:
    """The text of a string that is written out; None for anything that is worked out."""
    if node.type == "string" or node.type == "template_string" and not any(c.type == "template_substitution" for c in node.children):
        return text(node)[1:-1]
    return None


def _imported(root: Node) -> set[str]:
    """The names that this file gives to Code Connect."""
    found = set()
    for node in root.named_children:
        if node.type != "import_statement" or (source := child(node, "source")) is None:
            continue
        if not f"{_written(source)}/".startswith(f"{_PACKAGE}/"):
            continue
        for clause in (c for c in node.named_children if c.type == "import_clause"):
            found |= {text(part) for part in named(clause) if part.type == "identifier"}
    return found


class FigmaConnectReader(TsFunctionCallReader):
    name = "figma-code-connect"
    version = f"2+{grammar_version('tree-sitter-typescript')}"
    asks_implementations = False

    def language(self, rel_path: str) -> str | None:
        return "typescript-config" if ts_calls.configures_typescript(rel_path) else super().language(rel_path)

    def _project(self, read: _Read, files: dict[str, str]) -> ts_calls.Project:
        project = ts_packages.Linked(files)
        for name, module in super()._project(read, files).modules.items():
            project.modules[name] = module
        return project

    def stated(self, source: str, files: dict[str, str]) -> tuple[list[Statement], dict[str, str]]:
        """What the files state, and the files with statements that could not be read, with the reason."""
        self._said: dict[str, list[_Said]] = {}
        if not any(_PACKAGE in content for content in files.values()):
            return [], {}
        facts = {f.path: f for f in self.read(source, files)}
        unread = {path: f.error for path, f in facts.items() if f.error and _PACKAGE in files[path]}
        places: dict[tuple[str, str], list[CodePlace]] = {}
        for path, found in facts.items():
            for d in found.symbols:
                places.setdefault((path, d.qualname), []).append(CodePlace(source, path, d.qualname, d.line, d.line_end, d.kind))
        made = []
        for path, all_said in sorted(self._said.items()):
            followed = {(r.line, r.name): r for r in facts[path].refs}
            for said in all_said:
                component, reason = None, said.reason
                if not reason:
                    ref = followed.get((said.line, said.name))
                    there = places.get(ref.target, []) if ref is not None and ref.target else []
                    component = there[0] if len(there) == 1 else None
                    reason = _OF_A_LIBRARY if ref is None else ref.reason if not there else SEVERAL if len(there) > 1 else ""
                made.append(Statement(source, path, said.line, said.line_end, said.name, said.address, component, reason))
        return made, unread

    def _more(self, name: str, source: str, code: FileCode) -> None:
        code.sites = []  # the calls of the program itself are the map's
        if _PACKAGE not in source or name.endswith(".vue"):
            return
        root = parse(self._grammar(name), source)
        own, stack = _imported(root), [root]
        while stack:
            node = stack.pop()
            stack.extend(reversed(node.named_children))
            if node.type != "call_expression" or (called := child(node, "function")) is None or called.type != "member_expression":
                continue
            if text(child(called, "object")) in own and text(child(called, "property")) == "connect":
                self._statement(name, node, code)

    def _statement(self, file: str, call: Node, code: FileCode) -> None:
        given = named(child(call, "arguments"))
        first = given[0] if given else None
        with_component = first is not None and _written(first) is None and len(given) > 1
        url = given[1] if with_component else first
        written = _written(url) if url is not None else None
        address, reason = address_of(written) if written is not None else (None, NOT_WRITTEN_OUT)
        if not with_component or first is None or first.type != "identifier":
            reason = NO_COMPONENT
        line, last = call.start_point[0] + 1, (url if url is not None else call).end_point[0] + 1
        name = text(first) if with_component else ""
        self._said.setdefault(file, []).append(_Said(line, last, name, address, reason))
        if not reason and first is not None:
            row, column = first.start_point
            code.sites.append(Site(name, row, column, line, last, "", "", "bare"))

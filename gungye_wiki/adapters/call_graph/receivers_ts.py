"""Receivers of TypeScript and JavaScript calls: annotations, imports and initial values."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping

from gungye_wiki.adapters.call_graph.receivers import (
    DEPTH, EXTERNAL, LOOSE, OUT, Classes, ClassInfo, Origin, Receivers, Verdict, around, call_at,
    has_type_parameter, inside, outside,
)
from gungye_wiki.adapters.call_graph.sites import FileCode, Site
from gungye_wiki.adapters.lsp.workspace import _compiler_options
from gungye_wiki.adapters.route_map.syntax import Node, named, parse_loosely, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import Project, Ref, configures_typescript, grammar_of, script_of

_CLASSES = ("class_declaration", "abstract_class_declaration", "interface_declaration")
_LITERALS = ("string", "template_string", "number", "regex", "true", "false", "null", "array")
_WRAPPERS = ("parenthesized_expression", "non_null_expression", "await_expression", "satisfies_expression")
# The browser's element, and what finds one. A class here may extend it: `outer` keeps that open.
_ELEMENT = "HTMLElement"
_FINDS_ELEMENT = frozenset("querySelector closest getElementById".split())
_HOLDS_ELEMENT = ("ComponentFixture", "DebugElement", "ElementRef")  # of @angular/core: `.nativeElement`
# A response: its body may be anything, its headers are the library's.
_RESPONSE = "HttpResponse"
_REQUESTS = frozenset("get post put patch delete head options request".split())
_WORKSPACE = ("packages", "libs", "apps", "modules")


class TsReceivers(Receivers):
    def __init__(
        self, codes: Mapping[str, FileCode], tree: Callable[[str], object], files: Mapping[str, str], project: Project
    ) -> None:
        super().__init__(codes, tree)
        self.project = project
        self.aliases = {name for file, source in files.items() if not file.endswith(".json") for name in self._aliases(file, source)}
        parts = {name.rpartition("/")[0] for name in files}
        self.folders = {p for folder in parts for p in folder.split("/") if p}
        self.stems = {name.rpartition("/")[2].split(".")[0] for name in files}
        self.workspace = {
            b for folder in parts for a, b in zip(folder.split("/"), folder.split("/")[1:]) if a in _WORKSPACE
        }
        self.mapped = {
            alias.split("*")[0].rstrip("/") for file in files if configures_typescript(file)
            for alias in _compiler_options(files, file).get("paths", {})}

    def _aliases(self, file: str, source: str) -> Iterator[str]:
        """The names of `type Money = ..`, also in a file that has an error somewhere."""
        if file in self.codes:
            root = self.tree(file)
        else:
            script, grammar = script_of(source) if file.endswith(".vue") else (source, grammar_of(file))
            root = parse_loosely(grammar, script.encode("utf-8"))
        return (text(child(node, "name")) for node in walk(root) if node.type == "type_alias_declaration")

    def _collect(self, file: str, classes: Classes) -> None:
        for node in walk(self.tree(file)):
            if node.type in _CLASSES and child(node, "name") is not None:
                heads = [n for n in node.named_children if n.type in ("class_heritage", "extends_type_clause")]
                supers = [text(n) for head in heads for n in walk(head) if n.type in ("identifier", "type_identifier")
                          and n.parent.type not in ("type_arguments", "member_expression")]
                classes.add(ClassInfo(file, text(child(node, "name")), node, tuple(supers)))

    def _is_package(self, importer: str, specifier: str) -> bool:
        """The import names a library: nothing in the source could be meant by it."""
        if specifier.startswith((".", "/", "@/", "~", "#", "src/")) or self.project.module_of(importer, specifier) is not None:
            return False
        if any(m and (specifier == m or specifier.startswith(f"{m}/")) for m in self.mapped):
            return False
        first, _, rest = specifier.partition("/")
        if first.startswith("@"):
            return rest.split("/")[0] not in self.workspace
        return first not in self.folders | self.stems or not rest and first not in self.workspace | self.stems

    def _type_named(self, file: str, node: Node, name: str) -> Origin | None:
        if has_type_parameter(node, name):
            return None
        symbol = self.project.lookup(name, Ref(file, node))
        if symbol is not None and symbol.kind == "import":
            if self._is_package(file, symbol.source):
                return outside(name, package=symbol.source)
            name = symbol.name if symbol.name in self.classes.by_name else name
        if name in self.classes.by_name:
            return inside(name)
        return None if symbol is not None or name in self.aliases else outside(name)

    def _typed(self, file: str, node: Node | None) -> Origin | None:
        if node is None:
            return None
        if node.type == "type_annotation":
            node = named(node)[0]
        if node.type == "predefined_type":
            return OUT if text(node) not in ("any", "unknown", "object") else None
        if node.type == "array_type":
            return LOOSE
        name = required(node, "name") if node.type == "generic_type" else node
        if name.type == "nested_type_identifier":
            name = required(name, "module")
        if name.type not in ("type_identifier", "identifier"):
            return None
        found = self._type_named(file, node, text(name))
        if found == OUT and node.type == "generic_type":
            given = [text(n) for n in walk(child(node, "type_arguments")) if n.type in ("type_identifier", "predefined_type")]
            if any(n in self.classes.by_name or n in self.aliases or n in ("any", "unknown") or has_type_parameter(node, n) for n in given):
                return outside(text(name), loose=True, package=found.package)
        return found

    def _judge(self, file: str, site: Site) -> Origin | Verdict | None:
        call = call_at(self.tree(file), site, ("call_expression", "new_expression", "jsx_attribute"))
        if call is None or call.type == "jsx_attribute":
            return None
        if call.type == "new_expression":
            made = required(call, "constructor")
            if made.type != "identifier":
                return self._origin(file, child(made, "object"), 0) if made.type == "member_expression" else None
            found = self._type_named(file, made, text(made))
            if found is None or not found.names:
                return EXTERNAL if found is not None else None
            return Verdict(among=tuple(sorted((c.file, c.qualname) for n in found.names for c in self.classes.by_name[n])))
        function = required(call, "function")
        while function.type in _WRAPPERS:
            function = named(function)[0]
        if function.type == "identifier":
            if self.project.lookup(text(function), Ref(file, function)) is None:
                return self._top_level(site.name)
            found = self._origin(file, function, 0)
            return found if found is not None and not found.names else None
        return self._origin(file, child(function, "object"), 0)

    def _origin(self, file: str, node: Node | None, depth: int) -> Origin | None:
        if node is None or depth > DEPTH:
            return None
        kind = node.type
        if kind in _WRAPPERS:
            return self._origin(file, named(node)[0], depth + 1)
        if kind == "as_expression":
            return self._typed(file, named(node)[-1]) or self._origin(file, named(node)[0], depth + 1)
        if kind in _LITERALS:
            return OUT if kind != "array" or not named(node) else LOOSE
        if kind == "this":
            own = self._own_class(node)
            return inside(text(child(own, "name"))) if own is not None and child(own, "name") is not None else None
        if kind == "new_expression":
            made = required(node, "constructor")
            found = self._type_named(file, made, text(made)) if made.type == "identifier" else None
            return OUT if found == OUT else found
        if kind == "identifier":
            return self._variable(file, node, depth)
        if kind == "member_expression":
            return self._access(file, node, depth)
        if kind == "subscript_expression":  # an element of a library's value; an array's may be anything
            owner = self._origin(file, child(node, "object"), depth + 1)
            return OUT if owner == OUT else None
        if kind == "call_expression":
            return self._result(file, node, depth)
        return None

    @staticmethod
    def _own_class(node: Node) -> Node | None:
        """The class `this` belongs to; None inside a plain function, whose `this` is another one."""
        found = around(node, ("class_declaration", "abstract_class_declaration", "class", "function_expression", "function_declaration"))
        return found if found is not None and "class" in found.type else None

    def _variable(self, file: str, node: Node, depth: int) -> Origin | None:
        name = text(node)
        symbol = self.project.lookup(name, Ref(file, node))
        if symbol is None:
            if name in ("arguments", "undefined") or (None, name) in self.members:
                return None
            return None if any(t[1] == name for t in self.members) or name in self.classes.by_name else OUT
        if symbol.kind == "import":
            return OUT if self._is_package(file, symbol.source) else (
                inside(symbol.name) if symbol.name in self.classes.by_name else None)
        if symbol.kind == "class":
            return inside(name)
        if symbol.ref is None or symbol.ref.file != file:
            return None
        if symbol.kind == "param":
            return self._typed(file, child(symbol.ref.node, "type"))
        if symbol.kind == "var":
            holder = symbol.ref.node.parent
            typed = child(holder, "type") if holder is not None and holder.type == "variable_declarator" else None
            if typed is not None:
                return self._typed(file, typed)
            again = [n for n in walk(symbol.scope.node) if n.type == "assignment_expression" and text(child(n, "left")) == name]
            return self._origin(file, symbol.ref.node, depth + 1) if not again else None
        return None

    def _access(self, file: str, node: Node, depth: int) -> Origin | None:
        owner = self._origin(file, child(node, "object"), depth + 1)
        if owner is None:
            return None
        name = text(child(node, "property"))
        if not owner.names:
            if name == "nativeElement" and owner.outer in _HOLDS_ELEMENT and owner.package.startswith("@angular/core"):
                return outside(_ELEMENT)
            if name == "headers" and owner.outer in (_RESPONSE, "HttpErrorResponse"):
                return OUT
            return OUT if not owner.loose else None
        for info in self.classes.family(owner.names):
            body = child(info.node, "body")
            for part in named(body) if body is not None else []:
                label = child(part, "name") or child(part, "property")
                if part.type in ("public_field_definition", "field_definition", "property_signature") and label is not None and text(label) == name:
                    typed = self._typed(info.file, child(part, "type"))
                    return typed or (self._origin(info.file, child(part, "value"), depth + 1) if child(part, "type") is None else None)
                if part.type == "method_definition" and text(child(part, "name")) == "constructor":
                    for p in named(child(part, "parameters")):
                        kinds = [c.type for c in p.children]
                        pattern = child(p, "pattern")
                        if pattern is not None and text(pattern) == name and ("accessibility_modifier" in kinds or "readonly" in kinds):
                            return self._typed(info.file, child(p, "type"))
        return None

    def _result(self, file: str, call: Node, depth: int) -> Origin | None:
        function, given = required(call, "function"), child(call, "arguments")
        args = named(given) if given is not None else []
        if function.type == "identifier":
            symbol = self.project.lookup(text(function), Ref(file, function))
            if symbol is not None and symbol.kind == "import" and symbol.name == "inject" and symbol.source == "@angular/core" and args:
                return self._type_named(file, args[0], text(args[0])) if args[0].type == "identifier" else None
            if symbol is not None and symbol.kind == "func" and symbol.ref is not None:
                return self._typed(symbol.ref.file, child(symbol.ref.node, "return_type"))
            owner, package = self._origin(file, function, depth + 1), symbol is not None and symbol.kind == "import"
        elif function.type == "member_expression":
            holder = child(function, "object")
            owner, package = self._origin(file, holder, depth + 1), self._from_package(file, holder)
            if owner is not None and owner.names:
                for info in self.classes.family(owner.names):
                    body = child(info.node, "body")
                    for part in named(body) if body is not None else []:
                        if part.type in ("method_definition", "method_signature") and text(child(part, "name")) == text(child(function, "property")):
                            return self._typed(info.file, child(part, "return_type"))
                return None
        else:
            return None
        name = text(child(function, "property")) if function.type == "member_expression" else ""
        if owner is None or owner.names:
            return None
        if name in _FINDS_ELEMENT:
            return outside(_ELEMENT) if not owner.loose else None
        if name in _REQUESTS and owner.outer == "HttpClient" and owner.package == "@angular/common/http":
            return outside(_RESPONSE, loose=True)
        if name == "toPromise" and owner.outer == _RESPONSE:
            return owner
        if owner.loose:
            return None
        # A library may hand back what it was given: a class, or for `Object.values` any value.
        handed = any(n.type == "identifier" and text(n)[:1].isupper() for a in args for n in walk(a))
        plain = all(a.type in _LITERALS and a.type != "array" for a in args)
        return OUT if plain or (package and not handed) else None

    def _from_package(self, file: str, node: Node) -> bool:
        while node.type in ("member_expression", "call_expression", *_WRAPPERS):
            node = child(node, "object") or child(node, "function") or named(node)[0]
        symbol = self.project.lookup(text(node), Ref(file, node)) if node.type == "identifier" else None
        return symbol is not None and symbol.kind == "import"

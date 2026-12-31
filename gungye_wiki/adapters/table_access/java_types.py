"""Types of one Java source and what a simple name stands for, by the rules of the language.

A name is resolved through its import, its file and its package. A type that two files define is
nobody: the answer is then unknown, never the first one found.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from gungye_wiki.adapters.call_graph.java_declarations import JavaDeclarations
from gungye_wiki.adapters.route_map.syntax import Node, named, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child

TYPE_NODES = ("class_declaration", "interface_declaration", "enum_declaration", "record_declaration")
UNKNOWN = ""


@dataclass
class JavaFile:
    path: str
    root: Node
    package: str = ""
    imports: dict[str, str] = field(default_factory=dict)  # simple name -> full name
    wildcards: list[str] = field(default_factory=list)
    static_imports: dict[str, str] = field(default_factory=dict)  # member -> full name of its type
    static_wildcards: list[str] = field(default_factory=list)  # full names of types whose members are all imported
    declared: JavaDeclarations = field(default_factory=JavaDeclarations)


@dataclass
class JavaType:
    file: JavaFile
    qualname: str  # `Outer.Inner`, as the ids of the map have it
    node: Node
    outer: JavaType | None = None

    @property
    def full_name(self) -> str:
        return ".".join(p for p in (self.file.package, self.qualname) if p)

    @property
    def is_interface(self) -> bool:
        return self.node.type == "interface_declaration"

    @property
    def parameters(self) -> list[str]:
        holder = child(self.node, "type_parameters")
        return [text(named(p)[0]) for p in named(holder)] if holder is not None else []

    @property
    def members(self) -> list[Node]:
        body = child(self.node, "body")
        return named(body) if body is not None else []

    @property
    def methods(self) -> list[Node]:
        return [m for m in self.members if m.type == "method_declaration"]

    def name_of(self, routine: Node) -> str:
        """`Outer.Inner.find(Long)`: a method or a constructor of this type."""
        return self.file.declared.name_at(self.file.root, routine)

    def named(self, name: str) -> list[Node]:
        """Its own methods of this name."""
        return [m for m in self.methods if text(child(m, "name")) == name]

    def parents(self) -> list[Node]:
        """Type nodes after `extends` and `implements`."""
        found: list[Node] = []
        for part in self.node.named_children:
            if part.type in ("superclass", "super_interfaces", "extends_interfaces"):
                for item in named(part):
                    found += named(item) if item.type == "type_list" else [item]
        return found

    def field_of(self, name: str) -> tuple[Node, Node] | None:
        """(declaration, declarator) of a field that this type itself declares."""
        for member in self.members:
            if member.type in ("field_declaration", "constant_declaration"):
                for part in named(member):
                    if part.type == "variable_declarator" and text(child(part, "name")) == name:
                        return member, part
        return None


def annotations_of(declaration: Node) -> list[Node]:
    modifiers = next((c for c in declaration.named_children if c.type == "modifiers"), None)
    found = modifiers.named_children if modifiers is not None else []
    return [a for a in found if a.type in ("annotation", "marker_annotation")]


def argument(annotation: Node, name: str) -> Node | None:
    """The value of one attribute; the unnamed argument is `value`."""
    holder = child(annotation, "arguments")
    for item in named(holder) if holder is not None else []:
        label = text(child(item, "key")) if item.type == "element_value_pair" else "value"
        if label == name:
            return child(item, "value") if item.type == "element_value_pair" else item
    return None


def split_generic(node: Node) -> tuple[Node, list[Node]]:
    """(raw type, type arguments)."""
    if node.type != "generic_type":
        return node, []
    raw, *rest = named(node)
    return raw, named(rest[0]) if rest else []


class JavaTypes:
    def __init__(self) -> None:
        self.files: dict[str, JavaFile] = {}
        self.types: dict[str, list[JavaType]] = {}  # full name -> definitions
        self.declared = JavaDeclarations()

    def load(self, path: str, root: Node) -> None:
        file = self.files[path] = JavaFile(path, root, declared=self.declared)
        for node in root.named_children:
            if node.type == "package_declaration":
                file.package = text(named(node)[-1])
            elif node.type == "import_declaration":
                name = text(next(n for n in named(node) if n.type in ("scoped_identifier", "identifier")))
                static = any(c.type == "static" for c in node.children)
                if any(c.type == "asterisk" for c in node.named_children):
                    (file.static_wildcards if static else file.wildcards).append(name)
                elif static:
                    file.static_imports[name.rpartition(".")[2]] = name.rpartition(".")[0]
                else:
                    file.imports[name.rpartition(".")[2]] = name
        self._types(file, root, None)

    def _types(self, file: JavaFile, node: Node, outer: JavaType | None) -> None:
        for part in node.named_children:
            if part.type in TYPE_NODES:
                name = text(child(part, "name"))
                made = JavaType(file, f"{outer.qualname}.{name}" if outer else name, part, outer)
                self.types.setdefault(made.full_name, []).append(made)
                body = child(part, "body")
                if body is not None:
                    self._types(file, body, made)

    def all(self) -> list[JavaType]:
        return [t for found in self.types.values() for t in found]

    def get(self, full_name: str) -> JavaType | None:
        """The one definition of a full name in this source."""
        found = self.types.get(full_name, [])
        return found[0] if len(found) == 1 else None

    def full_name(self, file: JavaFile, node: Node, around: JavaType | None = None) -> str:
        """Full name of the type a node names; UNKNOWN when the rules do not settle it."""
        raw, _ = split_generic(node)
        written = "".join(text(raw).split())
        if raw.type not in ("type_identifier", "identifier", "scoped_type_identifier", "scoped_identifier", "field_access"):
            return UNKNOWN
        first, _, rest = written.partition(".")
        tail = f".{rest}" if rest else ""
        scope = around
        while scope is not None:
            if first in scope.parameters:
                return UNKNOWN  # a type variable
            if f"{scope.full_name}.{first}" in self.types:
                return f"{scope.full_name}.{first}{tail}"
            scope = scope.outer
        if first in file.imports:
            return file.imports[first] + tail
        own = ".".join(p for p in (file.package, first) if p)
        if own in self.types:
            return own + tail
        if rest and first.islower():
            return written  # already a full name
        # Two packages with this name would not compile, so one found here is the one.
        inside = {f"{p}.{first}" for p in file.wildcards if f"{p}.{first}" in self.types}
        return inside.pop() + tail if len(inside) == 1 else UNKNOWN

    def could_be(self, file: JavaFile, node: Node, names: frozenset[str], around: JavaType | None = None) -> str:
        """The one of these library names that the node stands for, also through a wildcard import."""
        full = self.full_name(file, node, around)
        if full in names:
            return full
        if full != UNKNOWN and full in self.types:
            return ""
        written = text(split_generic(node)[0])
        if written in file.imports or "." in written:
            return ""
        found = [n for p in file.wildcards if (n := f"{p}.{written}") in names]
        return found[0] if len(found) == 1 else ""


def declared_inside(method: Node) -> tuple[dict[str, list[tuple[Node | None, Node | None]]], set[str]]:
    """(every name declared in a method with the type node and first value of each place,
    names that are given another value later)."""
    changed: set[str] = set()
    found: dict[str, list[tuple[Node | None, Node | None]]] = {}

    def add(name: Node | None, kind: Node | None, value: Node | None = None) -> None:
        if name is not None:
            found.setdefault(text(name), []).append((kind, value))

    for node in walk(method):
        if node.type in ("local_variable_declaration", "field_declaration"):
            for part in named(node):
                if part.type == "variable_declarator":
                    add(child(part, "name"), child(node, "type"), child(part, "value"))
        elif node.type in ("formal_parameter", "enhanced_for_statement", "resource", "instanceof_expression"):
            add(child(node, "name"), child(node, "type"), child(node, "value") if node.type == "resource" else None)
        elif node.type in ("catch_formal_parameter", "type_pattern", "record_pattern_component", "spread_parameter"):
            for part in walk(node):
                if part.type == "identifier":
                    add(part, None)
        elif node.type == "lambda_expression":
            holder = child(node, "parameters")
            if holder is not None and holder.type == "identifier":
                add(holder, None)
            elif holder is not None and holder.type == "inferred_parameters":
                for part in named(holder):
                    add(part, None)
        elif node.type == "assignment_expression" and required(node, "left").type == "identifier":
            changed.add(text(child(node, "left")))
    return found, changed

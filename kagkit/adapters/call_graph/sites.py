"""Definitions and call sites of one file, from its syntax tree. Nothing is resolved here."""

from __future__ import annotations

import ast
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field

from kagkit.adapters.route_map.syntax import Node, ParseFailed, lines, named, parse, text, walk
from kagkit.adapters.route_map.syntax import field as child
from kagkit.domain.code_facts import SymbolFact

ANONYMOUS = "<anonymous>"


@dataclass(frozen=True)
class Definition:
    symbol: SymbolFact
    row: int  # of its name, from 0; columns are UTF-8 bytes, as in `kagkit.ports.lsp.Place`
    column: int
    abstract: bool = False  # declared without a body


@dataclass(frozen=True)
class Site:
    """One call. `form`: bare `f()`, self `this.f()`, new `new F()`, or other `x.f()`."""

    name: str
    row: int
    column: int
    line: int
    line_end: int
    caller: str  # qualified name of the definition around it; "" for the file itself
    owner: str  # qualified name of the class around it
    form: str


@dataclass
class FileCode:
    definitions: list[Definition] = field(default_factory=list)
    sites: list[Site] = field(default_factory=list)
    imported: set[tuple[int, int]] = field(default_factory=set)  # where import statements write names
    aliases: set[str] = field(default_factory=set)  # names that imports give to something else


@dataclass(frozen=True)
class _Around:
    names: tuple[str, ...] = ()
    owner: str = ""
    rebound: bool = False  # inside a plain `function`, whose `this` is another one

    @property
    def caller(self) -> str:
        return ".".join(self.names)

    def inside(self, name: str, *, is_class: bool = False) -> _Around:
        names = (*self.names, name)
        return _Around(names, ".".join(names) if is_class else self.owner, False if is_class else self.rebound)


_FUNCTION_VALUES = ("arrow_function", "function_expression", "generator_function")
_TYPES = frozenset(
    "class_declaration abstract_class_declaration interface_declaration enum_declaration record_declaration "
    "annotation_type_declaration trait_declaration".split())
_ROUTINES = frozenset(
    "function_declaration generator_function_declaration method_definition method_signature "
    "abstract_method_signature method_declaration constructor_declaration compact_constructor_declaration "
    "function_definition".split())
_HOLDERS = ("variable_declarator", "public_field_definition", "field_definition", "pair")


def _unwrap(node: Node) -> Node:
    while node.type in ("parenthesized_expression", "non_null_expression", "await_expression",
                        "as_expression", "satisfies_expression") and named(node):
        node = named(node)[0]
    return node


def _definition(node: Node, around: _Around) -> tuple[Definition, _Around] | None:
    kind, name, abstract = node.type, child(node, "name"), False
    if kind in _HOLDERS:
        value = child(node, "value")
        name = child(node, "key") if kind == "pair" else name or child(node, "property")
        if value is None or value.type not in _FUNCTION_VALUES:
            return None
    elif kind in _ROUTINES:
        abstract = kind.endswith("signature") or (kind == "method_declaration" and child(node, "body") is None)
    elif kind not in _TYPES:
        return None
    if name is None or name.type not in (
            "identifier", "type_identifier", "property_identifier", "private_property_identifier", "name"):
        return None
    inner = around.inside(text(name), is_class=kind in _TYPES)
    first, last = lines(node)
    body = child(node, "body")
    header = max(first, body.start_point.row + 1) if body is not None else first
    symbol = SymbolFact("class" if kind in _TYPES else "function", inner.caller, first, last, signature_end=header)
    return Definition(symbol, *name.start_point, abstract), inner


def _called(node: Node) -> tuple[Node, str] | None:
    """(name node, form) of a call, or None when nothing in it has a name to ask about."""
    kind = node.type
    if kind == "call_expression":
        function = _unwrap(child(node, "function"))
        if function.type == "identifier":
            return function, "bare"
        if function.type == "member_expression":
            holder = child(function, "object")
            return child(function, "property"), "self" if holder.type == "this" else "other"
    elif kind == "new_expression":
        made = child(node, "constructor")
        made = child(made, "property") if made.type == "member_expression" else made
        return (made, "new") if made.type in ("identifier", "property_identifier") else None
    elif kind == "method_invocation":
        holder = child(node, "object")
        return child(node, "name"), "bare" if holder is None else "self" if holder.type == "this" else "other"
    elif kind == "object_creation_expression":
        made = child(node, "type") or next((n for n in named(node) if n.type in ("name", "qualified_name")), None)
        while made is not None and made.type in ("generic_type", "scoped_type_identifier", "qualified_name"):
            parts = [n for n in named(made) if n.type != "type_arguments"]
            made = parts[-1] if parts else None
        return (made, "new") if made is not None and made.type in ("type_identifier", "name") else None
    elif kind in ("member_call_expression", "nullsafe_member_call_expression", "scoped_call_expression"):
        name = child(node, "name")
        holder = text(child(node, "object") or child(node, "scope"))
        return (name, "self" if holder in ("$this", "self", "static") else "other") if name.type == "name" else None
    elif kind == "function_call_expression":
        function = child(node, "function")
        if function.type == "qualified_name":
            function = named(function)[-1]
        return (function, "bare") if function.type == "name" else None
    return None


def syntax_code(root: Node) -> FileCode:
    """Definitions and calls of a TypeScript, JavaScript, Java or PHP tree."""
    code = FileCode()
    stack = [(root, _Around())]
    while stack:
        node, around = stack.pop()
        if node.type in ("import_statement", "namespace_use_declaration"):
            for part in walk(node):
                if part.type in ("identifier", "name"):
                    code.imported.add(tuple(part.start_point))
                    code.aliases.add(text(part))
            continue
        if (called := _called(node)) is not None:
            name, form = called
            first, last = lines(node)
            code.sites.append(Site(
                text(name), *name.start_point, first, last, around.caller, around.owner,
                "other" if form == "self" and around.rebound else form))
        if (found := _definition(node, around)) is not None:
            code.definitions.append(found[0])
            around = found[1]
        elif node.type in ("class_body", "declaration_list") and node.parent.type in (
                "object_creation_expression", "class", "anonymous_class"):
            around = around.inside(ANONYMOUS, is_class=True)
        elif node.type in ("variable_declarator", "pair") and (value := child(node, "value")) is not None:
            label = child(node, "name") or child(node, "key")
            if _unwrap(value).type == "object" and label.type in ("identifier", "property_identifier"):
                around = around.inside(text(label), is_class=True)
        if node.type in ("function_expression", "function_declaration") and around.owner:
            around = _Around(around.names, around.owner, True)
        stack.extend((part, around) for part in reversed(node.named_children))
    return code


def python_code(source: str) -> FileCode:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError) as error:
        raise ParseFailed("syntax error") from error
    rows = source.split("\n")
    code = FileCode()

    def visit(node: ast.AST, around: _Around) -> None:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            code.aliases.update(a.asname for a in node.names if a.asname)
        if isinstance(node, ast.Call) and (site := _python_site(node, around)) is not None:
            code.sites.append(site)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for part in _outside(node):
                visit(part, around)
            is_class = isinstance(node, ast.ClassDef)
            around = around.inside(node.name, is_class=is_class)
            word = {ast.ClassDef: "class", ast.FunctionDef: "def"}.get(type(node), "def")
            head = rows[node.lineno - 1].encode("utf-8")
            column = head.index(node.name.encode("utf-8"), head.index(word.encode(), node.col_offset) + len(word))
            symbol = SymbolFact("class" if is_class else "function", around.caller, node.lineno,
                                node.end_lineno or node.lineno,
                                signature_end=max(node.lineno, node.body[0].lineno - 1))
            code.definitions.append(Definition(symbol, node.lineno - 1, column))
            parts = node.body
        else:
            parts = ast.iter_child_nodes(node)
        for part in parts:
            visit(part, around)

    try:
        visit(tree, _Around())
    except RecursionError as error:
        raise ParseFailed("nested too deeply") from error
    return code


def _outside(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> Iterator[ast.AST]:
    """Decorators, defaults and base classes run in the scope around the definition."""
    yield from node.decorator_list
    if isinstance(node, ast.ClassDef):
        yield from [*node.bases, *node.keywords]
    else:
        yield node.args


def _python_site(call: ast.Call, around: _Around) -> Site | None:
    function, end = call.func, call.end_lineno or call.lineno
    if isinstance(function, ast.Name):
        place = function.id, function.lineno - 1, function.col_offset, "bare"
    elif isinstance(function, ast.Attribute):
        # The attribute ends where the whole expression ends.
        size = len(function.attr.encode("utf-8"))
        place = function.attr, function.end_lineno - 1, function.end_col_offset - size, "other"
    else:
        return None
    return Site(place[0], place[1], place[2], call.lineno, end, around.caller, around.owner, place[3])


def parse_code(name: str, source: str, grammar: str) -> FileCode:
    return python_code(source) if name.endswith(".py") else syntax_code(parse(grammar, source))

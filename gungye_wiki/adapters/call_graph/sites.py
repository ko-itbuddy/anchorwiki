"""Definitions and call sites of one file, from its syntax tree. Nothing is resolved here."""

from __future__ import annotations

import ast
import warnings
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace

from gungye_wiki.adapters.analyzer.python_signature import is_overload, python_signature
from gungye_wiki.adapters.call_graph.java_parameters import java_types
from gungye_wiki.adapters.call_graph.signatures import signature
from gungye_wiki.adapters.call_graph.comments import comment_of, described, first_line, joined
from gungye_wiki.adapters.route_map.react import ReactNames, react_names, wrapped
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, lines, named, parse, point, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.domain.code_facts import USES_COMPONENT, SymbolFact
from gungye_wiki.domain.qualified_name import parts
from gungye_wiki.domain.signs import begins_with, is_word

ANONYMOUS = "<anonymous>"


@dataclass(frozen=True)
class Definition:
    symbol: SymbolFact
    row: int  # of its name, from 0; columns are UTF-8 bytes, as in `gungye_wiki.ports.lsp.Place`
    column: int
    abstract: bool = False  # declared without a body
    top: int = 0  # first line with its decorators and the comments directly above it
    in_object: bool = False  # `{ save: () => {} }`: a value, which its file does not declare


@dataclass(frozen=True)
class Site:
    """One call, or one use of a component. `form`: bare `f()`, self `this.f()`, new `new F()`, or other `x.f()`."""

    name: str
    row: int
    column: int
    line: int
    line_end: int
    caller: str  # qualified name of the definition around it; "" for the file itself
    owner: str  # qualified name of the class around it
    form: str
    unsure: str = ""  # why this is no certain call, whatever the name turns out to be
    rel: str = "calls"  # or USES_COMPONENT
    holder: str = ""  # `<a.b.C/>`: the object the component is taken from, `a.b`
    written: tuple[int, int] | None = None  # row and column where a template writes the name
    nameless: tuple[tuple[int, int], ...] = ()  # as in `RefFact`
    method_reference: bool = False


@dataclass(frozen=True)
class OtherName:
    """A place that stands for a component of another place: `Card` in `const Card = memo(Plain)`."""

    name: str  # "" when nothing is called by it
    row: int
    column: int
    real_row: int  # the name of the component meant
    real_column: int


@dataclass
class FileCode:
    definitions: list[Definition] = field(default_factory=list)
    sites: list[Site] = field(default_factory=list)
    imported: set[tuple[int, int]] = field(default_factory=set)  # where import statements write names
    aliases: set[str] = field(default_factory=set)  # names that imports give to something else
    others: list[OtherName] = field(default_factory=list)
    tags: list[Site] = field(default_factory=list)  # tags of a template that may be components; a server decides


@dataclass(frozen=True)
class _Around:
    names: tuple[str, ...] = ()
    owner: str = ""
    rebound: bool = False  # inside a plain `function`, whose `this` is another one
    nameless: tuple[tuple[int, int], ...] = ()  # where the functions without a name begin, since the last definition

    @property
    def caller(self) -> str:
        return ".".join(self.names)

    def inside(self, name: str, *, is_class: bool = False) -> _Around:
        names = (*self.names, name)
        return _Around(names, ".".join(names) if is_class else self.owner, False if is_class else self.rebound)


_FUNCTION_VALUES = ("arrow_function", "function_expression", "generator_function")
_NAMELESS = (*_FUNCTION_VALUES, "anonymous_function", "anonymous_function_creation_expression")  # the last two of PHP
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


def _runs_here(node: Node) -> bool:
    """`(() => { .. })()`: it runs where it is written."""
    inner, outer = node, node.parent
    while outer is not None and outer.type == "parenthesized_expression":
        inner, outer = outer, outer.parent
    return outer is not None and outer.type in ("call_expression", "function_call_expression") and child(outer, "function") == inner


def nameless_around(node: Node) -> tuple[tuple[int, int], ...]:
    """Where the functions without a name around `node` begin, the outermost first, up to the nearest one that has a name."""
    found, at = [], node.parent
    while at is not None and at.type not in (*_ROUTINES, *_TYPES):
        if at.type in _NAMELESS and not _runs_here(at):
            if at.parent is not None and at.parent.type in _HOLDERS:
                break
            found.append(point(at))
        at = at.parent
    return tuple(reversed(found))


def _definition(
    node: Node, around: _Around, types: Callable[[Node], str] | None = None, grammar: str = ""
) -> tuple[Definition, _Around] | None:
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
    inner = around.inside(text(name) + (types(node) if types and kind in _ROUTINES else ""), is_class=kind in _TYPES)
    first, last = lines(node)
    body = child(node, "body")
    header = max(first, body.start_point.row + 1) if body is not None else first
    routine = None if kind in _TYPES else child(node, "value") if kind in _HOLDERS else node
    symbol = SymbolFact("class" if kind in _TYPES else "function", inner.caller, first, last, comment_of(node), header,
                        signature(routine, grammar) if routine is not None else "", abstract)
    return Definition(symbol, name.start_point.row, name.start_point.column, abstract, first_line(node), node.parent is not None and node.parent.type == "object"), inner


_NAMES = ("identifier", "property_identifier", "private_property_identifier")


def _wrapped(node: Node, around: _Around, react: ReactNames) -> tuple[Definition | None, _Around, list[OtherName]] | None:
    """What `memo` or `forwardRef` makes: a definition by the name others use, or only another name for one."""
    if (found := wrapped(node, react)) is None or (found.name is not None and found.name.type not in _NAMES):
        return None
    name, inside = found.name, found.inside
    is_default = node.type == "export_statement"
    if inside.type == "identifier":
        here = node if is_default or name is None else name
        return None, around, [OtherName("" if is_default else text(name), *here.start_point, *inside.start_point)]
    if inside.type not in _FUNCTION_VALUES or name is None:
        return None
    inner = around.inside(text(name))
    first, last = lines(inside if is_default else node)
    symbol = SymbolFact("function", inner.caller, first, last, comment_of(node),
                        signature_end=max(first, required(inside, "body").start_point.row + 1), signature=signature(inside, "tsx"))
    # A server ends at the statement of a default export, and at the name inside for a call from within.
    places = [("", inside), *([("", node)] if is_default else [])]
    if (own := child(inside, "name")) is not None and not is_default:
        places.append((text(own), own))
    others = [OtherName(known, *place.start_point, *name.start_point) for known, place in places]
    return Definition(symbol, name.start_point.row, name.start_point.column, top=first_line(node)), inner, others


def _assigned(node: Node, around: _Around) -> tuple[Definition, _Around] | None:
    """`this.save = () => {}`, when nothing else in the class gives `save` a meaning."""
    if node.type != "assignment_expression" or not around.owner or around.rebound:
        return None
    left, value = required(node, "left"), required(node, "right")
    if left.type != "member_expression" or value.type not in _FUNCTION_VALUES or required(left, "object").type != "this":
        return None
    body = node.parent
    while body is not None and body.type != "class_body":
        body = body.parent
    name = required(left, "property")
    if body is None or name.type != "property_identifier":
        return None
    members = [text(child(n, "name") or child(n, "property")) for n in named(body)]
    given = [n for n in walk(body) if n.type == "assignment_expression" and text(child(n, "left")) == text(left)]
    if text(name) in members or len(given) != 1:
        return None
    inner = _Around(tuple(parts(around.owner)), around.owner).inside(text(name))
    first, last = lines(node)
    inside = child(value, "body")
    header = max(first, inside.start_point.row + 1) if inside is not None else first
    symbol = SymbolFact("function", inner.caller, first, last, comment_of(node), header, signature(value, "tsx"))
    return Definition(symbol, name.start_point.row, name.start_point.column, top=first_line(node)), inner


def _called(node: Node) -> tuple[Node, str] | None:
    """(name node, form) of a call, or None when nothing in it has a name to ask about."""
    kind = node.type
    if kind == "call_expression":
        function = _unwrap(child(node, "function"))
        if function.type == "identifier":
            return function, "bare"
        if function.type == "member_expression":
            holder = required(function, "object")
            return child(function, "property"), "self" if holder.type == "this" else "other"
    elif kind == "new_expression":
        made = required(node, "constructor")
        made = required(made, "property") if made.type == "member_expression" else made
        return (made, "new") if made.type in ("identifier", "property_identifier") else None
    elif kind == "method_reference":
        parts = [p for p in named(node) if p.type not in ("line_comment", "block_comment", "type_arguments")]
        holder = parts[0]
        if node.children[-1].type == "new":
            while holder.type in ("generic_type", "scoped_type_identifier", "array_type", "field_access"):
                holder = named(holder)[-1 if holder.type in ("scoped_type_identifier", "field_access") else 0]
            return holder, "new"
        return parts[-1], "self" if text(holder) in ("this", "super") else "other"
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
        name = required(node, "name")
        holder = text(child(node, "object") or child(node, "scope"))
        return (name, "self" if holder in ("$this", "self", "static") else "other") if name.type == "name" else None
    elif kind == "function_call_expression":
        function = required(node, "function")
        if function.type == "qualified_name":
            function = named(function)[-1]
        return (function, "bare") if function.type == "name" else None
    return None


HANDED_OVER = "handed to a component"  # which may call it, or never does


def is_handler(attribute: str) -> bool:
    """`onClick`"""
    return attribute != "on" and begins_with(attribute, ("on",)) and is_word(attribute)


def _handlers(node: Node, react: ReactNames) -> Iterator[tuple[Node, str, str]]:
    """(name node, form, why unsure) of the functions named in `onClick={save}` and `onPress={save}`."""
    if node.type != "jsx_attribute" or len(named(node)) != 2 or not is_handler(text(named(node)[0])):
        return
    holder = child(node.parent, "name")
    host = holder is not None and holder.type == "identifier" and (text(holder)[:1].islower() or text(holder) in react.native)
    left = named(named(node)[1]) if named(node)[1].type == "jsx_expression" else []
    while left:
        value = _unwrap(left.pop())
        if value.type == "ternary_expression":
            left += [child(value, "alternative"), child(value, "consequence")]
            continue
        if value.type == "binary_expression" and text(child(value, "operator")) == "&&":
            left.append(child(value, "right"))
            continue
        if value.type == "call_expression":  # `this.save.bind(this)`
            bound = _unwrap(child(value, "function"))
            if bound.type != "member_expression" or text(child(bound, "property")) != "bind":
                continue
            value = _unwrap(child(bound, "object"))
        if value.type == "identifier" and text(value) != "undefined":
            yield value, "bare", "" if host else HANDED_OVER
        elif value.type == "member_expression":
            form = "self" if required(value, "object").type == "this" else "other"
            yield child(value, "property"), form, "" if host else HANDED_OVER


OF_OBJECT = "component of an object"  # `<Menu.Item/>`: what the object holds there is not followed


def _component(node: Node) -> Site | None:
    """The component that an opening tag names, with no caller yet; None for a fragment and for a tag of HTML or SVG."""
    if node.type not in ("jsx_opening_element", "jsx_self_closing_element"):
        return None
    name, holder = child(node, "name"), ""
    if name is None or name.type == "jsx_namespace_name":
        return None
    if name.type == "member_expression":
        name, holder = required(name, "property"), text(child(name, "object"))
    elif text(name)[:1].islower() or "-" in text(name):
        return None
    first, last = lines(node)
    return Site(text(name), name.start_point.row, name.start_point.column, first, last, "", "", "other" if holder else "bare",
                OF_OBJECT if holder else "", USES_COMPONENT, holder)


MOST_NAMES = 100  # names within names: each name holds all around it, so a file with thousands takes minutes


def _callback(node: Node, name: Node, form: str, around: _Around) -> Site | None:
    label = text(name)
    if node.type != "call_expression" or not (
        form == "bare" and label in {"setTimeout", "setInterval"}
        or form == "other" and label in {"map", "filter", "then"}
    ):
        return None
    arguments = child(node, "arguments")
    parts = named(arguments) if arguments is not None else []
    if parts and (first := parts[0]).type == "identifier":
        row, column = first.start_point
        return Site(text(first), row, column, row + 1, row + 1, around.caller, around.owner,
                    "bare", nameless=around.nameless)
    return None


def syntax_code(root: Node, types: Callable[[Node], str] | None = None, grammar: str = "") -> FileCode:
    """Definitions and calls of a TypeScript, JavaScript, Java or PHP tree. `types`: what a routine carries behind its name."""
    code = FileCode()
    react = react_names(root)
    stack = [(root, _Around())]
    while stack:
        node, around = stack.pop()
        if len(around.names) > MOST_NAMES:
            raise ParseFailed("nested too deeply") from RecursionError()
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
                text(name), name.start_point.row, name.start_point.column, first, last, around.caller, around.owner,
                "other" if form == "self" and around.rebound else form, nameless=around.nameless,
                method_reference=node.type == "method_reference"))
            if callback := _callback(node, name, form, around):
                code.sites.append(callback)
        if (used := _component(node)) is not None:
            code.sites.append(replace(used, caller=around.caller, owner=around.owner))
        for name, form, unsure in _handlers(node, react):
            code.sites.append(Site(
                text(name), name.start_point.row, name.start_point.column, name.start_point.row + 1, name.end_point.row + 1, around.caller,
                around.owner, "other" if form == "self" and around.rebound else form, unsure, nameless=around.nameless))
        if (found := _definition(node, around, types, grammar) or _assigned(node, around)) is not None:
            code.definitions.append(found[0])
            around = found[1]
        elif (made := _wrapped(node, around, react)) is not None:
            code.definitions += [made[0]] if made[0] is not None else []
            around = made[1]
            code.others += made[2]
        elif node.type in ("class_body", "declaration_list") and node.parent.type in (
                "object_creation_expression", "class", "anonymous_class"):
            around = around.inside(ANONYMOUS, is_class=True)
        elif node.type in ("variable_declarator", "pair") and (value := child(node, "value")) is not None:
            label = child(node, "name") or required(node, "key")
            if _unwrap(value).type == "object" and label.type in ("identifier", "property_identifier"):
                around = around.inside(text(label), is_class=True)
        if node.type in ("function_expression", "function_declaration") and around.owner:
            around = replace(around, rebound=True)
        if node.type in _NAMELESS and not _runs_here(node):
            around = replace(around, nameless=(*around.nameless, point(node)))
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
            if (isinstance(node.func, ast.Name) and node.func.id in {"map", "filter"}
                    and node.args and isinstance(first := node.args[0], ast.Name)):
                code.sites.append(Site(first.id, first.lineno - 1, first.col_offset, first.lineno, first.lineno,
                                       around.caller, around.owner, "bare", nameless=around.nameless))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for part in _outside(node):
                visit(part, around)
            is_class = isinstance(node, ast.ClassDef)
            around = around.inside(node.name, is_class=is_class)
            word = {ast.ClassDef: "class", ast.FunctionDef: "def"}.get(type(node), "def")
            head = rows[node.lineno - 1].encode("utf-8")
            column = head.index(node.name.encode("utf-8"), head.index(word.encode(), node.col_offset) + len(word))
            symbol = SymbolFact("class" if is_class else "function", around.caller, node.lineno,
                                node.end_lineno or node.lineno, joined([described(ast.get_docstring(node) or "")]),
                                signature_end=max(node.lineno, node.body[0].lineno - 1),
                                signature=python_signature(node), bodyless=is_overload(node))
            code.definitions.append(Definition(symbol, node.lineno - 1, column, top=_python_top(node, rows)))
            parts: Iterable[ast.AST] = node.body
        else:
            if isinstance(node, ast.Lambda):
                around = replace(around, nameless=(*around.nameless, (node.lineno - 1, node.col_offset)))
            parts = ast.iter_child_nodes(node)
        for part in parts:
            visit(part, around)

    try:
        visit(tree, _Around())
    except RecursionError as error:
        raise ParseFailed("nested too deeply") from error
    return code


def _python_top(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, rows: list[str]) -> int:
    top = min([node.lineno, *(d.lineno for d in node.decorator_list)])
    while top > 1 and rows[top - 2].lstrip().startswith("#"):
        top -= 1
    return top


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
        assert function.end_lineno is not None and function.end_col_offset is not None  # the parser gives every node its end
        size = len(function.attr.encode("utf-8"))
        place = function.attr, function.end_lineno - 1, function.end_col_offset - size, "other"
    else:
        return None
    return Site(place[0], place[1], place[2], call.lineno, end, around.caller, around.owner, place[3], nameless=around.nameless)


def parse_code(name: str, source: str, grammar: str) -> FileCode:
    return python_code(source) if name.endswith(".py") else syntax_code(parse(grammar, source), java_types if grammar == "java" else None, grammar)

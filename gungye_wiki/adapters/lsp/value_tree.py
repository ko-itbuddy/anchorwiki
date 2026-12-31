"""Code as a small tree that is the same for every language: only what decides about an empty value.

A piece that means nothing here is `other` and keeps its parts, so nothing of the code is lost.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.route_map.syntax import Node, field, has_syntax_error, named, parse_loosely, required, text

Spot = tuple[int, int]  # row and byte column, both from 0


class Unreadable(ValueError):
    """The code cannot be read as a whole."""


class Piece:
    """`kind` says what it is; `at` holds the parts that have a role, `parts` all of them in the order they run."""

    __slots__ = ("kind", "text", "start", "end", "at", "parts", "parent", "turn", "last")

    def __init__(self, kind: str, said: str, start: Spot, end: Spot, parts: Sequence[Piece] = (), **at: Piece | None) -> None:
        self.kind, self.text, self.start, self.end = kind, said, start, end
        self.at = {role: part for role, part in at.items() if part is not None}
        self.parts = list({id(p): p for p in [*parts, *self.at.values()]}.values())
        self.turn = self.last = 0  # its own place in the order the code runs, and that of the last piece in it
        self.parent: Piece | None = None
        for part in self.parts:
            part.parent = self

    def is_the(self, role: str, *kinds: str) -> bool:
        """It is this part of a parent of one of these kinds."""
        return self.parent is not None and self.parent.kind in kinds and self.parent.at.get(role) is self

    def above(self) -> Iterator[Piece]:
        up = self.parent
        while up is not None:
            yield up
            up = up.parent

    def below(self) -> Iterator[Piece]:
        """Itself and everything in it, in source order."""
        stack = [self]
        while stack:
            current = stack.pop()
            yield current
            stack.extend(reversed(current.parts))


# ---- TypeScript and JavaScript ----------------------------------------------

_TS_PLAIN = {
    "identifier": "name", "this": "name", "property_identifier": "prop", "private_property_identifier": "prop",
    "null": "null", "undefined": "undefined", "string": "literal", "number": "literal", "true": "bool", "false": "bool",
    "statement_block": "block", "expression_statement": "say", "throw_statement": "throw", "continue_statement": "continue",
    "object": "object", "array": "array", "spread_element": "spread", "await_expression": "await",
    "as_expression": "cast", "satisfies_expression": "cast",
    "lexical_declaration": "declaration", "variable_declaration": "declaration",
    "object_pattern": "pattern", "rest_pattern": "rest", "formal_parameters": "params",
    "property_signature": "declares", "public_field_definition": "declares", "method_signature": "declares",
}
_TS_ROLES: dict[str, tuple[str, dict[str, str]]] = {  # node -> kind, {role: name of the field in the grammar}
    "member_expression": ("member", {"object": "object", "property": "property"}),
    "subscript_expression": ("index", {"object": "object", "index": "index"}),
    "call_expression": ("call", {"function": "function", "arguments": "arguments"}),
    "new_expression": ("call", {"function": "constructor", "arguments": "arguments"}),
    "ternary_expression": ("choice", {"test": "condition", "yes": "consequence", "no": "alternative"}),
    "if_statement": ("if", {"test": "condition", "yes": "consequence", "no": "alternative"}),
    "while_statement": ("while", {"test": "condition"}),
    "pair": ("pair", {"key": "key", "value": "value"}),
    "pair_pattern": ("take", {"key": "key", "value": "value"}),
    "variable_declarator": ("let", {"name": "name", "value": "value", "type": "type"}),
    "assignment_expression": ("assign", {"left": "left", "right": "right"}),
    "augmented_assignment_expression": ("assign", {"left": "left", "right": "right"}),
    "for_in_statement": ("loop", {"name": "left", "each": "right", "body": "body"}),
    "for_statement": ("loop", {"body": "body"}),
    **{kind: ("holder", {"name": "name"}) for kind in (
        "interface_declaration", "class_declaration", "abstract_class_declaration", "type_alias_declaration")},
    "try_statement": ("try", {"body": "body"}),
    "required_parameter": ("param", {"name": "pattern", "type": "type"}),
    "optional_parameter": ("param", {"name": "pattern", "type": "type"}),
    **{kind: ("function", {"parameters": "parameters", "parameter": "parameter", "body": "body"}) for kind in (
        "function_declaration", "function_expression", "arrow_function", "method_definition", "generator_function_declaration",
        "generator_function")},
}
_TS_LINKS = {"&&": "and", "||": "or", "??": "or_else", "==": "is", "===": "is", "!=": "is_not", "!==": "is_not"}


def _made(node: Node, kind: str, parts: Sequence[Piece], **at: Piece | None) -> Piece:
    return Piece(kind, text(node), tuple(node.start_point), tuple(node.end_point), parts, **at)


def _ts(node: Node) -> Piece:
    kind = node.type
    inside = named(node)
    if kind in ("parenthesized_expression", "else_clause") and len(inside) == 1:
        return _ts(inside[0])
    if kind == "shorthand_property_identifier":  # `{ name }` sets the field and reads the variable
        return _made(node, "pair", (), key=_made(node, "prop", ()), value=_made(node, "name", ()))
    if kind == "shorthand_property_identifier_pattern":
        return _made(node, "take", (), key=_made(node, "prop", ()), value=_made(node, "name", ()))
    if kind == "string":
        return _made(node, "literal", ())
    parts = {one.id: _ts(one) for one in inside}
    if kind in _TS_ROLES:
        name, roles = _TS_ROLES[kind]
        at = {role: parts.get(one.id) for role, of in roles.items() if (one := field(node, of)) is not None}
        careful = any(one.type in ("optional_chain", "?.") for one in node.children)
        return _made(node, f"{name}?" if careful else name, list(parts.values()), **at)
    if kind == "binary_expression" and (link := _TS_LINKS.get(text(required(node, "operator")))) is not None:
        sides = parts[required(node, "left").id], parts[required(node, "right").id]
        if text(required(node, "operator")) in ("==", "!="):
            for side in sides:
                side.kind = "null" if side.kind == "undefined" else side.kind  # to `==` they are the same
        return _made(node, link, (), left=sides[0], right=sides[1])
    if kind == "unary_expression" and text(required(node, "operator")) == "!":
        return _made(node, "not", (), value=parts.get(required(node, "argument").id))
    if kind in ("return_statement", "non_null_expression"):
        return _made(node, "return" if kind == "return_statement" else "nonnull", list(parts.values()), value=next(iter(parts.values()), None))
    return _made(node, _TS_PLAIN.get(kind, "other"), list(parts.values()))


def _typescript(file: str, code: str) -> Piece:
    grammar = "tsx" if Path(file).suffix in (".tsx", ".jsx", ".js", ".mjs", ".cjs") else "typescript"
    root = parse_loosely(grammar, code.encode("utf-8"))
    if has_syntax_error(grammar, root):
        raise Unreadable(file)
    return _ts(root)


# ---- Java ----------------------------------------------------------------------

_JAVA_PLAIN = {
    "identifier": "name", "this": "name", "null_literal": "null", "string_literal": "literal", "decimal_integer_literal": "literal",
    "decimal_floating_point_literal": "literal", "true": "bool", "false": "bool", "block": "block", "constructor_body": "block",
    "expression_statement": "say", "throw_statement": "throw", "continue_statement": "continue", "array_initializer": "array",
    "local_variable_declaration": "declaration", "formal_parameters": "params", "inferred_parameters": "params",
}
_JAVA_ROLES: dict[str, tuple[str, dict[str, str]]] = {
    "array_access": ("index", {"object": "array", "index": "index"}),
    "object_creation_expression": ("call", {"function": "type", "arguments": "arguments"}),
    "ternary_expression": ("choice", {"test": "condition", "yes": "consequence", "no": "alternative"}),
    "if_statement": ("if", {"test": "condition", "yes": "consequence", "no": "alternative"}),
    "while_statement": ("while", {"test": "condition"}),
    "enhanced_for_statement": ("loop", {"name": "name", "each": "value", "body": "body"}),
    "for_statement": ("loop", {"body": "body"}),
    "try_statement": ("try", {"body": "body"}),
    "try_with_resources_statement": ("try", {"body": "body"}),
    "resource": ("let", {"name": "name", "value": "value"}),
    "assignment_expression": ("assign", {"left": "left", "right": "right"}),
    "cast_expression": ("cast", {}),
    "formal_parameter": ("param", {"name": "name"}),
    "method_declaration": ("function", {"parameters": "parameters", "body": "body"}),
    "constructor_declaration": ("function", {"parameters": "parameters", "body": "body"}),
    "compact_constructor_declaration": ("function", {"body": "body"}),
    "lambda_expression": ("function", {"parameters": "parameters", "body": "body"}),
    "class_declaration": ("holder", {"name": "name"}), "interface_declaration": ("holder", {"name": "name"}),
    "record_declaration": ("holder", {"name": "name", "components": "parameters"}), "enum_declaration": ("holder", {"name": "name"}),
}
_JAVA_LINKS = {"&&": "and", "||": "or", "==": "is", "!=": "is_not"}


def _java(node: Node) -> Piece:
    kind, inside = node.type, named(node)
    if kind == "parenthesized_expression" and len(inside) == 1:
        return _java(inside[0])
    if kind == "field_declaration" or kind == "formal_parameter" and node.parent.parent.type == "record_declaration":
        names = [one.id for one in inside if one.type in ("identifier", "variable_declarator")]
        return _made(node, "declares", [_made(required(one, "name") if one.type == "variable_declarator" else one, "prop", ())
                                        if one.id in names else _java(one) for one in inside]
                     + [_java(value) for one in inside if (value := field(one, "value")) is not None])
    parts = {one.id: _java(one) for one in inside}
    if kind == "field_access":
        name = _made(required(node, "field"), "prop", ())
        return _made(node, "member", (), object=parts[required(node, "object").id], property=name)
    if kind == "method_invocation":
        name, given, of = required(node, "name"), required(node, "arguments"), field(node, "object")
        start = tuple(node.start_point)
        # Without an object it is asked of the object the code stands in.
        whose = parts[of.id] if of is not None else Piece("name", "this", start, start)
        member = Piece("member", f"{whose.text}.{text(name)}", start, tuple(name.end_point), (), object=whose, property=_made(name, "prop", ()))
        return _made(node, "call", (), function=member, arguments=_made(given, "arguments", [_java(one) for one in named(given)]))
    if kind == "variable_declarator":
        value = field(node, "value")
        wide = field(node.parent, "type")
        return _made(node, "let", list(parts.values()), name=parts[required(node, "name").id], value=parts[value.id] if value is not None else None,
                     type=_java(wide) if wide is not None and text(wide) == "Object" else None)
    if kind == "binary_expression" and (link := _JAVA_LINKS.get(text(required(node, "operator")))) is not None:
        return _made(node, link, (), left=parts[required(node, "left").id], right=parts[required(node, "right").id])
    if kind == "unary_expression" and text(required(node, "operator")) == "!":
        return _made(node, "not", (), value=parts[required(node, "operand").id])
    if kind == "return_statement":
        return _made(node, "return", list(parts.values()), value=next(iter(parts.values()), None))
    if kind == "method_reference":
        return _made(node, "reference", [*list(parts.values())[:-1], _made(inside[-1], "prop", ())])
    name_of, roles = _JAVA_ROLES.get(kind, (_JAVA_PLAIN.get(kind, "other"), {}))
    at = {role: parts.get(one.id) for role, of_ in roles.items() if (one := field(node, of_)) is not None}
    return _made(node, name_of, list(parts.values()), **at)


def _java_file(file: str, code: str) -> Piece:
    root = parse_loosely("java", code.encode("utf-8"))
    if root.has_error:
        raise Unreadable(file)
    return _java(root)


# ---- Python -------------------------------------------------------------------

_PY_ROLES: dict[type[ast.AST], tuple[str, dict[str, str]]] = {  # node -> kind, {role: its attribute}, in the order they run
    ast.Subscript: ("index", {"object": "value", "index": "slice"}),
    ast.IfExp: ("choice", {"test": "test", "yes": "body", "no": "orelse"}),
    ast.If: ("if", {"test": "test", "yes": "body", "no": "orelse"}),
    ast.While: ("while", {"test": "test", "body": "body", "no": "orelse"}),
    ast.For: ("loop", {"each": "iter", "name": "target", "body": "body", "no": "orelse"}),
    ast.AsyncFor: ("loop", {"each": "iter", "name": "target", "body": "body", "no": "orelse"}),
    ast.Try: ("try", {"body": "body"}),
    ast.TryStar: ("try", {"body": "body"}),
    ast.Return: ("return", {"value": "value"}),
    ast.NamedExpr: ("assign", {"right": "value", "left": "target"}),
    ast.AugAssign: ("assign", {"right": "value", "left": "target"}),
    ast.Lambda: ("function", {"parameters": "args", "body": "body"}),
    ast.FunctionDef: ("function", {"parameters": "args", "body": "body"}),
    ast.AsyncFunctionDef: ("function", {"parameters": "args", "body": "body"}),
}
_PY_PLAIN: dict[type[ast.AST], str] = {
    ast.Raise: "throw", ast.Continue: "continue", ast.Expr: "say", ast.List: "array", ast.Tuple: "array", ast.Set: "array",
    ast.Starred: "spread", ast.Await: "await", ast.arguments: "params", ast.ListComp: "listed", ast.SetComp: "listed",
    ast.GeneratorExp: "listed", ast.DictComp: "listed",
}


class _Python:
    def __init__(self, code: str) -> None:
        self._lines = code.encode("utf-8").splitlines(keepends=True) or [b""]
        self._given: list[Counter[str]] = [Counter()]  # for each function around: how often a name is given a value

    def _text(self, start: Spot, end: Spot) -> str:
        lines = self._lines[start[0]:end[0] + 1]
        if not lines:
            return ""
        lines = [*lines[:-1], lines[-1][:end[1]]] if len(self._lines) > end[0] else lines
        return b"".join([lines[0][start[1]:], *lines[1:]]).decode("utf-8", "replace")

    def _made(self, kind: str, start: Spot, end: Spot, parts: Sequence[Piece] = (), **at: Piece | None) -> Piece:
        return Piece(kind, self._text(start, end), start, end, parts, **at)

    @staticmethod
    def _span(node: Any) -> tuple[Spot, Spot]:
        return (node.lineno - 1, node.col_offset), (node.end_lineno - 1, node.end_col_offset)

    def _block(self, steps: Sequence[ast.AST], holder: bool = False) -> Piece | None:
        parts = [self.read(step, holder) for step in steps]
        return self._made("block", parts[0].start, parts[-1].end, parts) if parts else None

    def read(self, node: Any, in_class: bool = False) -> Piece:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            taken = [n.arg for n in ast.walk(node.args) if isinstance(n, ast.arg)]
            stored = [n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]
            self._given.append(Counter([*taken, *stored]))
            try:
                return self._role(node)
            finally:
                self._given.pop()
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            return self._assigned(node, in_class)
        special = getattr(self, f"_{type(node).__name__.lower()}", None)
        if special is not None:
            made: Piece = special(node)
            return made
        return self._role(node)

    def _role(self, node: Any) -> Piece:
        kind, roles = _PY_ROLES.get(type(node), (_PY_PLAIN.get(type(node), "other"), {}))
        at: dict[str, Piece | None] = {}
        for role, name in roles.items():
            part = getattr(node, name)
            at[role] = self._block(part) if isinstance(part, list) else self.read(part) if part is not None else None
        done = {id(getattr(node, name)) for name in roles.values()}
        rest = [self.read(one) for name, value in ast.iter_fields(node) if id(value) not in done
                for one in (value if isinstance(value, list) else [value])
                if isinstance(one, ast.AST) and not isinstance(one, (ast.expr_context, ast.operator, ast.unaryop, ast.cmpop, ast.boolop))]
        parts = [p for p in at.values() if p is not None]
        if hasattr(node, "lineno"):
            start, end = self._span(node)
        else:
            start = min((p.start for p in [*parts, *rest]), default=(0, 0))
            end = max((p.end for p in [*parts, *rest]), default=start)
        return self._made(kind, start, end, [*parts, *rest], **at)

    # ---- what needs more than a list of roles; each is found by the name of its node ----

    def _module(self, node: ast.Module) -> Piece:
        return self._made("other", (0, 0), (len(self._lines), 0), [self.read(step) for step in node.body])

    def _name(self, node: ast.Name) -> Piece:
        return self._made("name", *self._span(node))

    def _constant(self, node: ast.Constant) -> Piece:
        value = node.value
        kind = "null" if value is None else "bool" if isinstance(value, bool) else "literal" if isinstance(value, (str, int, float)) else "other"
        return Piece(kind, f'"{value}"' if isinstance(value, str) else str(value), *self._span(node))

    def _joinedstr(self, node: ast.JoinedStr) -> Piece:
        """Where things stand inside an f-string is not the same in every Python, so they are kept without a place."""
        start, end = self._span(node)
        inside = [Piece("name", one.id, start, start) if isinstance(one, ast.Name) else Piece("prop", one.attr, start, start)
                  for one in ast.walk(node) if isinstance(one, (ast.Name, ast.Attribute))]
        return self._made("other", start, end, inside)

    def _attribute(self, node: ast.Attribute) -> Piece:
        start, end = self._span(node)
        name = self._made("prop", (end[0], end[1] - len(node.attr.encode("utf-8"))), end)
        return self._made("member", start, end, (), object=self.read(node.value), property=name)

    def _keyword(self, node: ast.keyword) -> Piece:
        start, end = self._span(node)
        value = self.read(node.value)
        if node.arg is None:
            return self._made("spread", start, end, [value])
        key = self._made("prop", start, (start[0], start[1] + len(node.arg.encode("utf-8"))))
        return self._made("pair", start, end, (), key=key, value=value)

    def _call(self, node: ast.Call) -> Piece:
        start, end = self._span(node)
        function = self.read(node.func)
        given = sorted([self.read(one) for one in [*node.args, *node.keywords]], key=lambda p: p.start)
        return self._made("call", start, end, (), function=function, arguments=self._made("arguments", function.end, end, given))

    def _dict(self, node: ast.Dict) -> Piece:
        parts = []
        for key, value in zip(node.keys, node.values, strict=True):
            held = self.read(value)
            if key is None:
                parts.append(self._made("spread", held.start, held.end, [held]))
            else:
                named = self.read(key)
                parts.append(self._made("pair", named.start, held.end, (), key=named, value=held))
        return self._made("object", *self._span(node), parts)

    def _boolop(self, node: ast.BoolOp) -> Piece:
        link = "or" if isinstance(node.op, ast.Or) else "and"
        left = self.read(node.values[0])
        for value in node.values[1:]:
            right = self.read(value)
            left = self._made(link, left.start, right.end, (), left=left, right=right)
        return left

    def _compare(self, node: ast.Compare) -> Piece:
        link = {ast.Is: "is", ast.Eq: "is", ast.IsNot: "is_not", ast.NotEq: "is_not"}.get(type(node.ops[0]))
        sides = [self.read(one) for one in [node.left, *node.comparators]]
        if link is None or len(sides) != 2:
            return self._made("other", *self._span(node), sides)
        return self._made(link, *self._span(node), (), left=sides[0], right=sides[1])

    def _unaryop(self, node: ast.UnaryOp) -> Piece:
        inner = self.read(node.operand)
        if isinstance(node.op, ast.Not):
            return self._made("not", *self._span(node), (), value=inner)
        return self._made("other", *self._span(node), [inner])

    def _comprehension(self, node: ast.comprehension) -> Piece:
        each, name = self.read(node.iter), self.read(node.target)
        tests = [self.read(one) for one in node.ifs]
        end = tests[-1].end if tests else each.end
        sieves = [self._made("sieve", one.start, one.end, (), test=one) for one in tests]
        return self._made("each", name.start, end, [each, name, *sieves], each=each, name=name)

    def _listcomp(self, node: Any) -> Piece:
        """Its conditions run before what it gives."""
        given = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
        return self._made("listed", *self._span(node), [self.read(one) for one in [*node.generators, *given]])

    _setcomp = _generatorexp = _dictcomp = _listcomp

    def _with(self, node: ast.With | ast.AsyncWith) -> Piece:
        """`with suppress(..)` ends an error as `try` does, and any other may do so too."""
        items = [self.read(part) for item in node.items for part in (item.context_expr, item.optional_vars) if part is not None]
        return self._made("try", *self._span(node), items, body=self._block(node.body))

    _asyncwith = _with

    def _arg(self, node: ast.arg) -> Piece:
        start, end = self._span(node)
        name = self._made("name", start, (start[0], start[1] + len(node.arg.encode("utf-8"))))
        return self._made("param", start, end, (), name=name, type=self.read(node.annotation) if node.annotation else None)

    def _classdef(self, node: ast.ClassDef) -> Piece:
        start, end = self._span(node)
        at = self._lines[start[0]].index(node.name.encode("utf-8"), start[1] + 5)
        name = self._made("name", (start[0], at), (start[0], at + len(node.name.encode("utf-8"))))
        above = [self.read(one) for one in [*node.bases, *node.keywords, *node.decorator_list]]
        return self._made("holder", start, end, [*above, *[self.read(step, True) for step in node.body]], name=name)

    def _assigned(self, node: ast.Assign | ast.AnnAssign, in_class: bool) -> Piece:
        start, end = self._span(node)
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        kind = self.read(node.annotation) if isinstance(node, ast.AnnAssign) else None
        value = self.read(node.value) if node.value is not None else None
        rest = [p for p in (value, kind) if p is not None]
        if in_class and len(targets) == 1 and isinstance(targets[0], ast.Name):
            return self._made("declares", start, end, [self._made("prop", *self._span(targets[0])), *rest])
        left = [self.read(one) for one in targets]
        if len(left) == 1 and left[0].kind == "name" and self._given[-1][left[0].text] == 1:
            return self._made("declaration", start, end, [self._made("let", start, end, rest, name=left[0], value=value, type=kind)])
        if len(left) == 1:
            return self._made("assign", start, end, rest, left=left[0], right=value)
        return self._made("other", start, end, [*rest, *(self._made("assign", one.start, one.end, (), left=one) for one in left)])


def _python(file: str, code: str) -> Piece:
    return _Python(code).read(ast.parse(code))


_READERS: dict[str, Callable[[str, str], Piece]] = {"typescript": _typescript, "python": _python, "java": _java_file}


def tree_of(language: str, file: str, code: str) -> Piece:
    """The whole file; raises Unreadable, also for code nested too deeply to be followed."""
    try:
        root = _READERS[language](file, code)
    except (RecursionError, SyntaxError, ValueError) as error:
        raise Unreadable(file) from error
    pieces = list(root.below())
    for turn, piece in enumerate(pieces):
        piece.turn = piece.last = turn
    for piece in reversed(pieces):
        piece.last = piece.parts[-1].last if piece.parts else piece.turn
    return root


def leaf_at(root: Piece, start: Spot, end: Spot) -> Piece | None:
    """The first smallest piece that covers this place."""
    if not root.start <= start or not end <= root.end:
        return None
    current = root
    while inner := next((p for p in current.parts if p.start <= start and end <= p.end), None):
        current = inner
    return current

"""Code as a small tree that is the same for every language: only what decides about an empty value.

A piece that means nothing here is `other` and keeps its parts, so nothing of the code is lost.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

from kagkit.adapters.route_map.syntax import Node, field, named, parse_loosely, required, text

Spot = tuple[int, int]  # row and byte column, both from 0


class Unreadable(ValueError):
    """The code cannot be read as a whole."""


class Piece:
    """`kind` says what it is; `at` holds the parts that have a role, `parts` all of them in order."""

    __slots__ = ("kind", "text", "start", "end", "at", "parts", "parent")

    def __init__(self, kind: str, said: str, start: Spot, end: Spot, parts: Sequence[Piece] = (), **at: Piece | None) -> None:
        self.kind, self.text, self.start, self.end = kind, said, start, end
        self.at = {role: part for role, part in at.items() if part is not None}
        self.parts = sorted({id(p): p for p in [*self.at.values(), *parts]}.values(), key=lambda p: p.start)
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
    if root.has_error:
        raise Unreadable(file)
    return _ts(root)


_READERS: dict[str, Callable[[str, str], Piece]] = {"typescript": _typescript}


def tree_of(language: str, file: str, code: str) -> Piece:
    """The whole file; raises Unreadable, also for code nested too deeply to be followed."""
    try:
        return _READERS[language](file, code)
    except (RecursionError, SyntaxError, ValueError) as error:
        raise Unreadable(file) from error


def leaf_at(root: Piece, start: Spot, end: Spot) -> Piece | None:
    """The first smallest piece that covers this place."""
    if not root.start <= start or not end <= root.end:
        return None
    current = root
    while inner := next((p for p in current.parts if p.start <= start and end <= p.end), None):
        current = inner
    return current

"""The signature of a TypeScript, JavaScript, Java or PHP function, from its syntax tree.

Only names and types are taken: what stands behind `=` is never looked at, and annotations and comments are cut out."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, named, parse, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.domain.signatures import encode, param

_NOT_PART = frozenset({"comment", "line_comment", "block_comment", "marker_annotation", "annotation", "attribute_list", "decorator"})
_PATTERNS = frozenset({"object_pattern", "array_pattern"})


def _written(node: Node | None) -> str:
    """The text as it stands, without comments and annotations and on one line."""
    if node is None:
        return ""
    whole, start = node.text, node.start_byte
    kept, at = [], start
    for part in walk(node):
        if part.type in _NOT_PART and part.start_byte >= at:
            kept.append(whole[at - start:part.start_byte - start])
            at = part.end_byte
    kept.append(whole[at - start:])
    return " ".join(b"".join(kept).decode("utf-8", "replace").split()).replace("< ", "<")


def _typed(node: Node | None) -> str:
    """A type of TypeScript, without the colon before it."""
    return _written(node).removeprefix(":").strip()


def _bound(node: Node) -> Iterator[str]:
    """The names a pattern gives, without any default."""
    if node.type in ("identifier", "shorthand_property_identifier_pattern"):
        yield text(node)
    elif node.type in ("assignment_pattern", "object_assignment_pattern"):
        yield from _bound(child(node, "left"))
    elif node.type == "pair_pattern":
        yield from _bound(child(node, "value"))
    else:
        for part in named(node):
            yield from _bound(part)


def _pattern(node: Node) -> str:
    """`{id, text}`: of a pattern its names alone."""
    if node.type not in _PATTERNS:
        return next(_bound(node), "")
    opened, closed = "{}" if node.type == "object_pattern" else "[]"
    return opened + ", ".join(_bound(node)) + closed


def _script_param(node: Node) -> dict[str, Any] | None:
    value, optional, kind = None, node.type == "optional_parameter", ""
    if node.type in ("required_parameter", "optional_parameter"):
        value, kind = child(node, "value"), _typed(child(node, "type"))
        node = child(node, "pattern")
    elif node.type == "assignment_pattern":
        value, node = child(node, "right"), child(node, "left")
    if node is None or node.type == "this":
        return None
    variadic = node.type == "rest_pattern"
    if variadic:
        node = named(node)[0]
    name = _pattern(node)
    return param(name, kind, optional=optional or value is not None, variadic=variadic) if name else None


def _script(node: Node) -> tuple[list[dict[str, Any]], str] | None:
    listed, alone = child(node, "parameters"), child(node, "parameter")
    if listed is not None:
        items = named(listed)
    elif alone is not None:
        items = [alone]
    else:
        return None
    params = [p for item in items if item.type not in _NOT_PART and (p := _script_param(item))]
    return params, _typed(child(node, "return_type"))


def _java(node: Node) -> tuple[list[dict[str, Any]], str] | None:
    holder = node
    if node.type == "compact_constructor_declaration":
        while holder is not None and holder.type != "record_declaration":
            holder = holder.parent
    listed = child(holder, "parameters") if holder is not None else None
    if listed is None:
        return None
    params = []
    for item in named(listed):
        if item.type == "formal_parameter":
            dimensions = _written(child(item, "dimensions"))
            params.append(param(text(child(item, "name")), _written(child(item, "type")) + dimensions))
        elif item.type == "spread_parameter":
            kind = next(n for n in named(item) if n.type not in ("modifiers", "variable_declarator"))
            name = next(n for n in named(item) if n.type == "variable_declarator")
            params.append(param(text(child(name, "name")), _written(kind), variadic=True))
    returns = _written(child(node, "type")) + _written(child(node, "dimensions")) if node.type == "method_declaration" else ""
    return params, returns


def _php(node: Node) -> tuple[list[dict[str, Any]], str] | None:
    listed = child(node, "parameters")
    if listed is None:
        return None
    params = []
    for item in named(listed):
        if item.type not in ("simple_parameter", "variadic_parameter", "property_promotion_parameter"):
            continue
        name = next((n for n in walk(child(item, "name")) if n.type == "variable_name"), None)
        if name is not None:
            params.append(param(text(name), _written(child(item, "type")), optional=child(item, "default_value") is not None,
                                variadic=item.type == "variadic_parameter"))
    return params, _written(child(node, "return_type"))


def _said_in_script(said: str, name: str) -> tuple[list[dict[str, Any]], str] | None:
    """`(method) Box<T>.get(k: string): T`, `const twice: (n: number) => number`, `(getter) Box<T>.size: number`."""
    after = [at + len(name) for mark in "(<:" if (at := said.find(name + mark)) > 0 and said[at - 1] in " ."]
    if not after:
        return None
    rest = said[min(after):]
    is_value = rest.startswith(":")
    found = named(parse("typescript", f"declare {'let' if is_value else 'function'} f{rest}"))
    if len(found) != 1:
        return None
    if not is_value:
        node = next((n for n in walk(found[0]) if n.type == "function_signature"), None)
        return _script(node) if node is not None else None
    kind = next(n for n in walk(found[0]) if n.type == "type_annotation")
    if said.startswith("(getter) "):
        return [], _typed(kind)
    return _script(named(kind)[0]) if named(kind)[0].type == "function_type" else None


_MARKS = "ⒸⒾⓉⒺⓘ⚠"  # Phpactor shows with them what a type or a method is


def _said_in_php(said: str, name: str) -> tuple[list[dict[str, Any]], str] | None:
    """`public function of(int $cents, Ⓒ Price $price): Price`"""
    for mark in _MARKS:
        said = said.replace(f"{mark} ", "")
    root = parse("php", f"<?php class C {{ {said.removeprefix('<?php')} {{ }} }}")
    methods = [n for n in walk(root) if n.type == "method_declaration"]
    return _php(methods[0]) if len(methods) == 1 and text(child(methods[0], "name")) == name else None


def said_of(said: str, name: str, grammar: str) -> tuple[list[dict[str, Any]], str] | None:
    """(parameters, type it gives back) of a declaration in the words of a language server; None when it is no whole declaration."""
    try:
        return _said_in_php(said, name) if grammar == "php" else _said_in_script(said, name)
    except ParseFailed:
        return None


def is_known(kind: str) -> bool:
    """Whether a type of TypeScript that the text does not write may be kept. Not `any`, which says that the server does not
    know, and no type that repeats a value of the code (`"red" | "blue"`)."""
    try:
        parts = list(walk(parse("typescript", f"type T = {kind};")))
    except ParseFailed:
        return False
    return not any(p.type in ("string", "template_string", "number") or p.type == "predefined_type" and text(p) == "any" for p in parts)


def signature(node: Node, grammar: str) -> str:
    """"" when the function has no list of parameters that could be read. A file with a syntax error is not read at all."""
    read = _java if grammar == "java" else _php if grammar == "php" else _script
    found = read(node)
    return encode(*found) if found is not None else ""

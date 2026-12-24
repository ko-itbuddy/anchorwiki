"""The description that stands directly above a definition: a doc comment, and in Java the summary of `@Operation`."""

from __future__ import annotations

import json

from kagkit.adapters.route_map.syntax import Node, named, text
from kagkit.adapters.route_map.syntax import field as child
from kagkit.domain.definition_text import described, joined

_COMMENTS = ("comment", "block_comment", "line_comment")
# What a definition may be the first part of, with the comment above the whole.
_AROUND = ("variable_declaration", "lexical_declaration", "export_statement", "expression_statement")


def comment_of(node: Node) -> str:
    return joined([_operation(node), described(_above(node))])


def _above(node: Node) -> str:
    while node.parent is not None and node.parent.type in _AROUND:
        first = next((n for n in named(node.parent) if n.type not in (*_COMMENTS, "decorator")), None)
        if first is None or first.start_byte != node.start_byte:
            return ""  # the second name of `const a = …, b = …`
        node = node.parent
    top, before = node.start_point.row, node.prev_sibling
    while before is not None and before.type in (*_COMMENTS, "decorator") and before.end_point.row >= top - 1:
        if before.type != "decorator" and (said := text(before)).startswith("/**"):
            return said
        top, before = before.start_point.row, before.prev_sibling
    return ""


def _operation(node: Node) -> str:
    for modifiers in (n for n in named(node) if n.type == "modifiers"):
        for mark in named(modifiers):
            if mark.type != "annotation" or text(child(mark, "name")).rpartition(".")[2] != "Operation":
                continue
            for pair in named(child(mark, "arguments")):
                value = child(pair, "value") if pair.type == "element_value_pair" else None
                if value is not None and value.type == "string_literal" and text(child(pair, "key")) == "summary":
                    return described(_string(text(value)))
    return ""


def _string(literal: str) -> str:
    """What a Java string says; its escapes are those of JSON, and one with others is not read."""
    try:
        return str(json.loads(literal, strict=False))
    except ValueError:
        return ""

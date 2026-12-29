"""Pinned tree-sitter grammars (extra `map`). Only the route map adapters import this."""

from __future__ import annotations

import functools
from collections.abc import Collection, Iterator
from importlib import metadata
from typing import Any

Node = Any  # tree_sitter.Node


class MissingParsers(RuntimeError):
    pass


class ParseFailed(ValueError):
    pass


@functools.cache
def _parser(grammar: str) -> Any:
    try:
        import tree_sitter
        import tree_sitter_c_sharp
        import tree_sitter_html
        import tree_sitter_java
        import tree_sitter_php
        import tree_sitter_typescript
    except ImportError as error:
        raise MissingParsers(f"parsers are not installed ({error.name}); run with `uv run --extra map`") from error
    language = {
        "csharp": tree_sitter_c_sharp.language,
        "html": tree_sitter_html.language,
        "java": tree_sitter_java.language,
        "php": tree_sitter_php.language_php,
        "typescript": tree_sitter_typescript.language_typescript,
        "tsx": tree_sitter_typescript.language_tsx,
    }[grammar]
    return tree_sitter.Parser(tree_sitter.Language(language()))


def grammar_version(package: str) -> str:
    """Version of an installed grammar, for the record of who read a source."""
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "missing"


def require_parsers() -> None:
    _parser("java")
    try:
        import yaml  # noqa: F401
    except ImportError as error:
        raise MissingParsers(f"parsers are not installed ({error.name}); run with `uv run --extra map`") from error


def _missing_tag_bang(node: Node) -> bool:
    # The TS grammars insert a non-null assertion between an object type and a template.
    parent = node.parent
    if node.type != "!" or parent is None or parent.type != "non_null_expression" or parent.child_count != 2:
        return False
    if not any(c != node and c.type == "instantiation_expression" for c in parent.children):
        return False
    call = parent.parent
    if call is None or call.type != "call_expression" or call.child_by_field_name("function") != parent:
        return False
    args = call.child_by_field_name("arguments")
    return args is not None and args.type == "template_string"


def has_syntax_error(grammar: str, root: Node) -> bool:
    if not root.has_error:
        return False
    if grammar not in ("tsx", "typescript"):
        return True
    found = False
    stack = [root]
    while stack:
        node = stack.pop()
        if node.is_error:
            return True
        if node.is_missing:
            if not _missing_tag_bang(node):
                return True
            found = True
        stack.extend(c for c in node.children if c.has_error or c.is_missing or c.is_error)
    return not found


def parse(grammar: str, text: str) -> Node:
    """Root node; a file with any syntax error is not read at all."""
    root = _parser(grammar).parse(text.encode("utf-8")).root_node
    if has_syntax_error(grammar, root):
        raise ParseFailed("syntax error")
    return root


def parse_loosely(grammar: str, data: bytes) -> Node:
    """Root node, errors and all: `has_syntax_error` says whether the text was read whole."""
    return _parser(grammar).parse(data).root_node


_STATEMENT_LISTS = {"program", "statement_block"}


def _broken_statements(root: Node) -> Iterator[tuple[Node, Node]]:
    stack = list(reversed(named(root)))
    while stack:
        node = stack.pop()
        if not has_syntax_error("typescript", node):
            continue
        blocks = []
        pending = [node]
        while pending:
            part = pending.pop()
            if part != node and part.type == "statement_block" and has_syntax_error("typescript", part):
                if any(c.is_missing or c.is_error for c in part.children if not c.is_named):
                    break
                blocks.append(part)
            elif part.is_error or (part.is_missing and not _missing_tag_bang(part)):
                break
            else:
                pending.extend(c for c in part.children if c.has_error or c.is_error or c.is_missing)
        else:
            if blocks:
                stack.extend(reversed([c for block in sorted(blocks, key=lambda b: b.start_byte) for c in named(block)]))
                continue
        end = node
        # An ERROR can be followed by fragments of the same statement (e.g. `const = 3;`).
        if node.is_error and node.parent != None and node.parent.type in _STATEMENT_LISTS:
            for sibling in _same_line_tail(node):
                end = sibling
                if sibling.type == "empty_statement" or sibling.text.rstrip().endswith(b";"):
                    break
        yield node, end


def _same_line_tail(node: Node) -> Iterator[Node]:
    while not node.text.rstrip().endswith(b";"):
        sibling = node.next_named_sibling
        if sibling == None or sibling.start_point.row != node.end_point.row:
            return
        yield sibling
        node = sibling


def recover_ts(grammar: str, source: str) -> tuple[Node, tuple[tuple[int, int], ...]]:
    """Read intact statements and report broken spans, preserving UTF-8 positions."""
    original = source.encode("utf-8")
    root = parse_loosely(grammar, original)
    if not has_syntax_error(grammar, root):
        return root, ()
    masked = bytearray(original)
    spans: list[tuple[int, int]] = []
    until = 0
    for start, end in _broken_statements(root):
        if start.start_byte < until:
            continue
        begin, until = start.start_byte, end.end_byte
        spans.append((line(start), lines(end)[1]))
        masked[begin:until] = bytes(c if c in (10, 13) else 32 for c in original[begin:until])
        if begin < until:
            masked[begin] = ord(";")
    root = parse_loosely(grammar, bytes(masked))
    if has_syntax_error(grammar, root):
        raise ParseFailed("syntax error")
    return root, tuple(spans)


def walk(node: Node) -> Iterator[Node]:
    """`node` and every named node below it, in source order."""
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.named_children))


def text(node: Node) -> str:
    return node.text.decode("utf-8", "replace")


def line(node: Node) -> int:
    return node.start_point.row + 1


def outermost(node: Node, kinds: Collection[str]) -> Iterator[Node]:
    """The nodes of these kinds in `node`, itself among them, without those inside another one."""
    if node.type in kinds:
        yield node
        return
    for part in named(node):
        yield from outermost(part, kinds)


def registration(call: Node, function: Node | None, kinds: Collection[str]) -> str:
    """The code of `call` up to the body of `function`, else to its end, without the bodies of the functions (`kinds`) before that."""
    whole, start, at, out = call.text, call.start_byte, 0, []
    for one in outermost(call, kinds):
        if (body := field(one, "body")) is None:
            continue
        out.append(whole[at:body.start_byte - start])
        if one == function:
            return b"".join(out).decode("utf-8")
        out.append(b"{}")
        at = body.end_byte - start
    return b"".join([*out, whole[at:]]).decode("utf-8")


def lines(node: Node) -> tuple[int, int]:
    return node.start_point.row + 1, node.end_point.row + 1


def field(node: Node, name: str) -> Node | None:
    return node.child_by_field_name(name)


def required(node: Node, name: str) -> Node:
    """A field that every node of its type has; in a tree where it is not there the file is not read."""
    if (found := node.child_by_field_name(name)) is None:
        raise ParseFailed(f"{node.type} without {name} in line {line(node)}")
    return found


def point(node: Node) -> tuple[int, int]:
    """(row, column) where `node` begins, both from 0."""
    row, column = node.start_point
    return row, column


def named(node: Node) -> list[Node]:
    return [child for child in node.named_children if child.type != "comment"]

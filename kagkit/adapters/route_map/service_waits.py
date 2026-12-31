"""Classify waiting at an already resolved service call site."""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import replace

from kagkit.adapters.route_map.java_code import REST_TEMPLATE, JavaCode, invocations
from kagkit.adapters.route_map.middleware_chain import UNKNOWN
from kagkit.adapters.route_map.syntax import Node, field, parse_loosely, walk
from kagkit.domain.route_map import Call

_Span = tuple[int, int | None, int, bool | str]
_GRAMMARS = {"ts": "typescript", "js": "typescript", "tsx": "tsx", "java": "java"}


def _method(node: ast.expr) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _python(data: str) -> dict[int, list[tuple[int, int, bool | str]]]:
    try:
        tree = ast.parse(data)
    except (ValueError, SyntaxError, RecursionError):
        return {}
    imports = {alias.asname or alias.name for item in tree.body if isinstance(item, ast.Import)
               for alias in item.names if alias.name == "requests"}
    asyncio = {alias.asname or alias.name for item in tree.body if isinstance(item, ast.Import)
               for alias in item.names if alias.name == "asyncio"}
    nodes = list(ast.walk(tree))
    awaited = {node.value for node in nodes if isinstance(node, ast.Await)}
    detached = {arg for node in nodes if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "create_task" and isinstance(node.func.value, ast.Name)
                and node.func.value.id in asyncio for arg in node.args}
    result: dict[int, list[tuple[int, int, bool | str]]] = defaultdict(list)
    for node in nodes:
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        sync = isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) and fn.value.id in imports
        if node in awaited or node in detached or _method(fn) in {
            "request", "stream", "get", "post", "put", "patch", "delete", "head", "options", "send",
        }:
            value = True if node in awaited or sync else False if node in detached else UNKNOWN
            result[node.lineno].append((node.col_offset, node.end_lineno or node.lineno, value))
    return {line: sorted(spans) for line, spans in result.items()}


def _python_calls(calls: Sequence[Call], data: str) -> dict[int, Call]:
    parsed = _python(data)
    groups: dict[tuple[int, int], list[int]] = defaultdict(list)
    for index, call in enumerate(calls):
        groups[call.line, call.line_end or call.line].append(index)
    result = {}
    for (line, end), indexes in groups.items():
        spans = [(col, value) for col, last, value in parsed.get(line, ()) if last == end]
        by_column = dict(spans)
        for position, index in enumerate(indexes):
            call = calls[index]
            if call.column is not None:
                result[index] = replace(call, waits=by_column.get(call.column, UNKNOWN))
            elif len(spans) == len(indexes):
                column, value = spans[position]
                result[index] = replace(call, column=column, waits=value)
            else:
                result[index] = replace(call, waits=UNKNOWN)
    return result


def _syntax_wait(node: Node) -> bool | str:
    parent = node.parent
    if parent is None:
        return UNKNOWN
    first = parent.child(0)
    word = first.type if first is not None else ""
    if parent.type == "await_expression" or word == "await":
        return True
    return False if parent.type == "unary_expression" and word == "void" else UNKNOWN


def _syntax(root: Node) -> dict[int, list[_Span]]:
    spans: dict[int, list[_Span]] = defaultdict(list)
    for node in walk(root):
        if node.type != "call_expression":
            continue
        fn = field(node, "function")
        prop = field(fn, "property") if fn is not None else None
        line, column = node.start_point
        spans[line + 1].append((column, prop.start_point.column if prop is not None else None,
                                node.end_point.row + 1, _syntax_wait(node)))
    return spans


def _java(java: JavaCode, root: Node, path: str) -> dict[int, list[_Span]]:
    spans: dict[int, list[_Span]] = defaultdict(list)
    for node in invocations(root):
        name = field(node, "name")
        if name is None:
            continue
        obj = field(node, "object")
        value = True if obj is not None and java.kind(path, obj, (REST_TEMPLATE,)) else UNKNOWN
        line = name.start_point.row + 1
        spans[line].append((node.start_point.column, name.start_point.column, line, value))
    return spans


def _indexed_calls(
    result: list[Call], indexes: list[int], parsed: Mapping[int, list[_Span]], *, name_line: bool,
) -> None:
    groups: dict[tuple[int, int], list[int]] = defaultdict(list)
    for index in indexes:
        call = result[index]
        end = call.line if name_line else call.line_end or call.line
        groups[call.line, end].append(index)

    by_span: dict[tuple[int, int], list[_Span]] = defaultdict(list)
    for line, spans in parsed.items():
        for span in sorted(spans, key=lambda item: item[0]):
            by_span[line, span[2]].append(span)
    for key, selected in groups.items():
        spans = by_span[key]
        by_column: dict[int, bool | str] = {}
        for start, alias, _, waits_value in spans:
            for column in (start, alias):
                if column is not None:
                    by_column[column] = waits_value if by_column.get(column, waits_value) == waits_value else UNKNOWN
        for position, index in enumerate(selected):
            call = result[index]
            value: bool | str = UNKNOWN
            if call.column is not None:
                value = by_column.get(call.column, UNKNOWN)
            elif len(spans) == 1:
                value = spans[0][3]
            elif len(spans) == len(selected):
                value = spans[position][3]
            result[index] = replace(call, waits=value)


def waiting_calls(calls: Sequence[Call], files: Mapping[str, str]) -> list[Call]:
    result = list(calls)
    by_file: dict[str, list[int]] = defaultdict(list)
    for index, call in enumerate(calls):
        by_file[call.file].append(index)
    java = JavaCode(None)
    for path, indexes in by_file.items():
        data = files.get(path, "")
        ext = path.rsplit(".", 1)[-1]
        if ext == "py":
            selected = _python_calls([calls[index] for index in indexes], data)
            for position, call in selected.items():
                result[indexes[position]] = call
        elif data and (grammar := _GRAMMARS.get(ext)):
            root = parse_loosely(grammar, data.encode())
            if ext == "java":
                java.load(path, root)
            parsed = _java(java, root, path) if ext == "java" else _syntax(root)
            _indexed_calls(result, indexes, parsed, name_line=ext == "java")
    return result


def waits(calls: Sequence[Call], files: Mapping[str, str]) -> dict[tuple[str, str, int, int | None, int], bool | str]:
    return {(call.repo, call.file, call.line, call.column, index): call.waits if call.waits is not None else UNKNOWN
            for index, call in enumerate(waiting_calls(calls, files))}

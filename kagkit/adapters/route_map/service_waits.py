"""Classify waiting at an already resolved service call site."""

from __future__ import annotations

import ast
from collections import defaultdict
from dataclasses import replace
from collections.abc import Mapping, Sequence

from kagkit.adapters.route_map.java_code import REST_TEMPLATE, JavaCode, invocations
from kagkit.adapters.route_map.middleware_chain import UNKNOWN
from kagkit.adapters.route_map.syntax import Node, field, parse_loosely, text, walk
from kagkit.domain.route_map import Call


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


def _syntax(root: Node, line: int) -> bool | str:
    calls = [node for node in walk(root) if node.start_point.row + 1 == line and node.type == "call_expression"]
    if len(calls) != 1 or (parent := calls[0].parent) is None or not parent.children:
        return UNKNOWN
    word = text(parent.children[0])
    return (word == "await") if word in {"await", "void"} else UNKNOWN


def _java(java: JavaCode, root: Node, path: str, line: int) -> bool | str:
    calls = [node for node in invocations(root) if (name := field(node, "name")) is not None
             and name.start_point.row + 1 == line]
    if len(calls) == 1 and (obj := field(calls[0], "object")) is not None and java.kind(path, obj, (REST_TEMPLATE,)):
        return True
    return UNKNOWN


def waiting_calls(calls: Sequence[Call], files: Mapping[str, str]) -> list[Call]:
    result = list(calls)
    by_file: dict[str, list[int]] = defaultdict(list)
    for index, call in enumerate(calls):
        by_file[call.file].append(index)
    java = JavaCode(None)
    for path, indexes in by_file.items():
        data = files.get(path, "")
        ext = path.rsplit(".", 1)[-1]
        grammar = {"ts": "typescript", "js": "javascript", "tsx": "tsx", "java": "java"}.get(ext, "")
        if ext == "py":
            selected = _python_calls([calls[index] for index in indexes], data)
            for position, call in selected.items():
                result[indexes[position]] = call
        elif grammar and data:
            root = parse_loosely(grammar, data.encode())
            if ext == "java":
                java.load(path, root)
            for index in indexes:
                call = calls[index]
                value = _java(java, root, path, call.line) if ext == "java" else _syntax(root, call.line)
                result[index] = replace(call, waits=value)
    return result


def waits(calls: Sequence[Call], files: Mapping[str, str]) -> dict[tuple[str, str, int, int | None, int], bool | str]:
    return {(call.repo, call.file, call.line, call.column, index): call.waits if call.waits is not None else UNKNOWN
            for index, call in enumerate(waiting_calls(calls, files))}

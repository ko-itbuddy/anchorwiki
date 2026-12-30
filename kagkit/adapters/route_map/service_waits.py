"""Classify waiting at an already resolved service call site."""

from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence

from kagkit.adapters.route_map.java_code import REST_TEMPLATE, JavaCode, invocations
from kagkit.adapters.route_map.middleware_chain import UNKNOWN
from kagkit.adapters.route_map.syntax import Node, field, parse_loosely, text, walk
from kagkit.domain.route_map import Call


def _python(data: str, line: int) -> bool | str:
    try:
        tree = ast.parse(data)
    except (ValueError, SyntaxError, RecursionError):
        return UNKNOWN
    calls = {node for node in ast.walk(tree) if isinstance(node, ast.Call) and node.lineno == line}
    if len(calls) == 1:
        call = next(iter(calls))
        if any(isinstance(node, ast.Await) and node.value is call for node in ast.walk(tree)):
            return True
        imports = {alias.asname or alias.name for item in tree.body if isinstance(item, ast.Import)
                   for alias in item.names if alias.name == "requests"}
        if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) and call.func.value.id in imports:
            return True
    if len(calls) != 2:
        return UNKNOWN
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and node in calls and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "asyncio" and node.func.attr == "create_task":
                if any(arg in calls for arg in node.args):
                    return False
    return UNKNOWN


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


def waits(calls: Sequence[Call], files: Mapping[str, str]) -> dict[tuple[str, str, int], bool | str]:
    result: dict[tuple[str, str, int], bool | str] = {}
    roots: dict[str, Node] = {}
    java = JavaCode(None)
    for call in calls:
        path, line = call.file, call.line
        data = files.get(path, "")
        ext = path.rsplit(".", 1)[-1]
        grammar = {"ts": "typescript", "js": "javascript", "tsx": "tsx", "java": "java"}.get(ext, "")
        value: bool | str = UNKNOWN
        if ext == "py":
            value = _python(data, line)
        elif grammar and data:
            if path not in roots:
                roots[path] = parse_loosely(grammar, data.encode())
                if ext == "java":
                    java.load(path, roots[path])
            value = _java(java, roots[path], path, line) if ext == "java" else _syntax(roots[path], line)
        result[call.repo, path, line] = value
    return result

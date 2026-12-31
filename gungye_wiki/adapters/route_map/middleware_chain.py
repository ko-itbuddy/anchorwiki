"""Collect statically named middleware and mark unresolved registration sites."""

from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence
from dataclasses import replace

from gungye_wiki.adapters.route_map.syntax import Node, field, parse_loosely, text, walk
from gungye_wiki.domain.route_map import Before, Gap, Route, show_path

UNKNOWN = "확인하지 못함"


def _named_route(route: Route, name: str, definitions: Mapping[str, tuple[int, int]]) -> Before:
    return Before(name, route.file, definitions[name]) if name in definitions else Before(UNKNOWN)


def _python_tree(data: str) -> ast.Module | None:
    try:
        tree = ast.parse(data)
    except (ValueError, SyntaxError, RecursionError):
        return None
    return tree


def _fastapi(route: Route, tree: ast.Module | None) -> tuple[Before, ...]:
    if tree is None:
        return ()
    modules = {a.asname or a.name for item in tree.body if isinstance(item, ast.Import)
               for a in item.names if a.name == "fastapi"}
    depends = {a.asname or a.name for item in tree.body if isinstance(item, ast.ImportFrom)
               and item.level == 0 and item.module == "fastapi" for a in item.names if a.name in {"Depends", "Security"}}
    functions = {one.name: one for one in tree.body if isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef))}
    chosen = functions.get(route.handler)
    if chosen is None:
        return ()
    definitions = {name: (one.lineno, one.end_lineno or one.lineno) for name, one in functions.items()}
    arguments = [*chosen.args.defaults, *(a for a in chosen.args.kw_defaults if a is not None),
                 *(a.annotation for a in (*chosen.args.posonlyargs, *chosen.args.args, *chosen.args.kwonlyargs)
                   if a.annotation is not None)]
    result: list[Before] = []
    for expression in [*chosen.decorator_list, *arguments]:
        for dep in ast.walk(expression):
            if not isinstance(dep, ast.Call):
                continue
            fn = dep.func
            named = isinstance(fn, ast.Name) and fn.id in depends
            qualified = (isinstance(fn, ast.Attribute) and fn.attr in {"Depends", "Security"}
                         and isinstance(fn.value, ast.Name) and fn.value.id in modules)
            if named or qualified:
                target = dep.args[0] if dep.args else None
                result.append(_named_route(route, target.id if isinstance(target, ast.Name) else "", definitions))
    return tuple(result)


def _declarations(root: Node) -> dict[str, tuple[int, int]]:
    declarations = {}
    for node in root.named_children:
        if node.type == "export_statement":
            node = field(node, "declaration") or node
        if node.type in {"function_declaration", "class_declaration"} and (name := field(node, "name")) is not None:
            declarations[text(name)] = (node.start_point.row + 1, node.end_point.row + 1)
    return declarations


def _inside(node: Node, route: Route) -> bool:
    row = (route.handler_lines[0] or route.line) - 1
    return node.start_point.row <= row <= node.end_point.row


def _nest(route: Route, data: str, root: Node) -> tuple[Before, ...]:
    if "@nestjs/common" not in data or "UseGuards" not in data:
        return ()
    if not any(n.type == "import_statement" and "@nestjs/common" in text(n) and "UseGuards" in text(n)
               for n in root.named_children):
        return ()
    result: list[Before] = []
    definitions = _declarations(root)
    for node in walk(root):
        if node.type != "decorator" or node.parent is None or not _inside(node.parent, route):
            continue
        for call in node.named_children:
            fn, args = field(call, "function"), field(call, "arguments")
            if fn is not None and fn.type == "identifier" and text(fn) == "UseGuards" and args is not None:
                result.extend(_named_route(route, text(a) if a.type == "identifier" else "", definitions)
                              for a in args.named_children)
    return tuple(result)


def _express(route: Route, data: str, root: Node) -> tuple[Before, ...]:
    if "express" not in data or ".use(" not in data:
        return ()
    calls = [n for n in walk(root) if n.type == "call_expression" and n.start_point.row + 1 == route.line]
    holders = {text(obj) for n in calls if (fn := field(n, "function")) is not None
               and (p := field(fn, "property")) is not None and text(p).upper() == route.verb
               and (obj := field(fn, "object")) is not None and obj.type == "identifier"}
    definitions = _declarations(root)
    result: list[Before] = []
    for expression in root.named_children:
        if expression.type != "expression_statement" or expression.start_point.row + 1 >= route.line:
            continue
        for call in expression.named_children:
            fn, args = field(call, "function"), field(call, "arguments")
            if fn is None or args is None or (p := field(fn, "property")) is None or text(p) != "use":
                continue
            obj = field(fn, "object")
            if obj is None or text(obj) not in holders:
                continue
            arguments = [a for a in args.named_children if a.type != "comment"]
            if arguments and arguments[0].type == "string":
                prefix = text(arguments.pop(0))[1:-1].rstrip("/")
                path = show_path(route.path)
                if prefix and path != prefix and not path.startswith(prefix + "/"):
                    continue
            result.extend(_named_route(route, text(a) if a.type == "identifier" else "", definitions) for a in arguments)
    for call in walk(root):
        if call.type != "call_expression" or call.parent is None or call.parent.parent == root:
            continue
        fn = field(call, "function")
        if fn is None or text(field(fn, "property")) != "use" or text(field(fn, "object")) not in holders:
            continue
        if call.start_point.row + 1 <= route.line:
            result.append(Before(UNKNOWN))
    return tuple(result)


def _annotations(node: Node) -> list[str]:
    return [text(attr) for part in node.named_children if part.type == "modifiers"
            for attr in part.named_children if attr.type in {"annotation", "marker_annotation"}]


def _spring(route: Route, data: str, root: Node) -> tuple[Before, ...]:
    if "org.springframework.security." not in data:
        return ()
    beans: dict[str, list[Before]] = {}
    if "import org.springframework.stereotype.Component;" in data:
        for cls in root.named_children:
            if cls.type != "class_declaration" or (body := field(cls, "body")) is None or (name := field(cls, "name")) is None:
                continue
            for annotation in _annotations(cls):
                if not (annotation.startswith('@Component("') and annotation.endswith('")')):
                    continue
                bean = annotation[len('@Component("'):-2]
                for method in body.named_children:
                    if method.type == "method_declaration" and (member := field(method, "name")) is not None:
                        label = text(name) + "." + text(member)
                        lines = (method.start_point.row + 1, method.end_point.row + 1)
                        beans.setdefault(bean + "." + text(member), []).append(Before(label, route.file, lines))
    result = []
    for node in walk(root):
        if node.type not in {"method_declaration", "class_declaration"} or not _inside(node, route):
            continue
        for annotation in _annotations(node):
            if annotation.partition("(")[0] not in {"@PreAuthorize", "@Secured", "@RolesAllowed"}:
                continue
            target = annotation.removeprefix('@PreAuthorize("@').partition("(")[0]
            matches = beans.get(target, [])
            result.append(matches[0] if len(matches) == 1 else Before(UNKNOWN))
    return tuple(result)


def _laravel(route: Route, data: str, root: Node) -> tuple[Before, ...]:
    if "Illuminate\\Support\\Facades\\Route" not in data:
        return ()
    nodes = list(walk(root))
    definitions = {text(name): (node.start_point.row + 1, node.end_point.row + 1)
                   for node in nodes if node.type == "class_declaration" and (name := field(node, "name")) is not None}
    result = []
    for node in nodes:
        if node.type != "member_call_expression" or not node.start_point.row + 1 <= route.line <= node.end_point.row + 1:
            continue
        name, args = field(node, "name"), field(node, "arguments")
        if name is None or text(name) != "middleware" or args is None:
            continue
        for arg in args.named_children:
            target, sep, _ = text(arg).rpartition("::class")
            result.append(_named_route(route, target if sep and target.isidentifier() else "", definitions))
    return tuple(result)


def middleware(
    routes: Sequence[Route], files: Mapping[str, str],
) -> tuple[list[Route], list[Gap]]:
    result, gaps = [], []
    roots: dict[str, Node] = {}
    python: dict[str, ast.Module | None] = {}
    for route in routes:
        path = route.file
        data = files.get(path, "")
        ext = path.rsplit(".", 1)[-1]
        grammar = {"ts": "typescript", "tsx": "tsx", "js": "javascript", "java": "java", "php": "php"}.get(ext, "")
        before: tuple[Before, ...] = ()
        if ext == "py" and "fastapi" in data:
            if path not in python:
                python[path] = _python_tree(data)
            before = _fastapi(route, python[path])
        elif grammar and any(word in data for word in ("UseGuards", ".use(", "org.springframework.security", "middleware")):
            if path not in roots:
                roots[path] = parse_loosely(grammar, data.encode())
            root = roots[path]
            if ext == "java":
                before = _spring(route, data, root)
            elif ext == "php":
                before = _laravel(route, data, root)
            else:
                before = _nest(route, data, root) + _express(route, data, root)
        if any(not item.file for item in (*route.before, *before)):
            gaps.append(Gap("route", "middleware-unresolved", route.repo, path, route.line, route.verb,
                            show_path(route.path), UNKNOWN, rel="guards"))
        result.append(replace(route, before=tuple(dict.fromkeys((*route.before, *(item for item in before if item.file))))))
    return result, gaps

"""Classify waiting at an already resolved service call site."""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from kagkit.adapters.route_map.java_code import REST_TEMPLATE
from kagkit.adapters.route_map.middleware_chain import UNKNOWN
from kagkit.adapters.route_map.syntax import Node, field, parse_loosely, text, walk
from kagkit.adapters.route_map.ts_calls import _site_property
from kagkit.domain.route_map import Call

_GRAMMARS = {
    "ts": "typescript", "mts": "typescript", "cts": "typescript", "js": "typescript",
    "tsx": "tsx", "jsx": "tsx", "mjs": "tsx", "cjs": "tsx", "java": "java",
}


@dataclass(frozen=True)
class _Site:
    expr_line: int
    expr_col: int
    name_line: int
    name_col: int
    end_line: int
    waits: bool | str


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
    tasks = {alias.asname or alias.name for item in tree.body
             if isinstance(item, ast.ImportFrom) and item.level == 0 and item.module == "asyncio"
             for alias in item.names if alias.name == "create_task"}
    nodes = list(ast.walk(tree))
    awaited = {node.value for node in nodes if isinstance(node, ast.Await)}
    detached = {arg for node in nodes if isinstance(node, ast.Call)
                and _create_task(node.func, asyncio, tasks) for arg in node.args}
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
    return {line: sorted(spans, key=lambda item: (item[0], item[1])) for line, spans in result.items()}


def _create_task(fn: ast.expr, modules: set[str], tasks: set[str]) -> bool:
    if isinstance(fn, ast.Name):
        return fn.id in tasks
    return (isinstance(fn, ast.Attribute) and fn.attr == "create_task"
            and isinstance(fn.value, ast.Name) and fn.value.id in modules)


def _python_calls(calls: Sequence[Call], data: str) -> dict[int, Call]:
    parsed = _python(data)
    groups: dict[tuple[int, int], list[int]] = defaultdict(list)
    for index, call in enumerate(calls):
        groups[call.line, call.line_end or call.line].append(index)
    result = {}
    for (line, end), indexes in groups.items():
        spans = [(col, value) for col, last, value in parsed.get(line, ()) if last == end]
        by_column: dict[int, bool | str] = {}
        for column, value in spans:
            by_column[column] = value if by_column.get(column, value) == value else UNKNOWN
        for position, index in enumerate(indexes):
            call = calls[index]
            if call.column is not None:
                result[index] = replace(call, waits=by_column.get(call.column, UNKNOWN))
            elif len(spans) == len(indexes):
                column, _ = spans[position]
                result[index] = replace(call, column=column, waits=by_column[column])
            else:
                result[index] = replace(call, waits=UNKNOWN)
    return result


def _syntax_wait(node: Node) -> bool | str:
    parent = node.parent
    while parent is not None and parent.type == "parenthesized_expression":
        parent = parent.parent
    if parent is None:
        return UNKNOWN
    first = parent.child(0)
    word = first.type if first is not None else ""
    if parent.type == "await_expression" or word == "await":
        return True
    return False if parent.type == "unary_expression" and word == "void" else UNKNOWN


def _syntax(root: Node) -> list[_Site]:
    sites: list[_Site] = []
    for node in walk(root):
        if node.type != "call_expression":
            continue
        prop = _site_property(node)
        expr_row, expr_col = node.start_point
        name_row, name_col = prop.start_point if prop is not None else node.start_point
        sites.append(_Site(expr_row + 1, expr_col, name_row + 1, name_col,
                           node.end_point.row + 1, _syntax_wait(node)))
    return sites


_JAVA_TYPES = {
    REST_TEMPLATE: "template",
    "org.springframework.boot.web.client.RestTemplateBuilder": "builder",
    "org.springframework.boot.restclient.RestTemplateBuilder": "builder",
}
_JAVA_CLASSES = {"class_declaration", "enum_declaration", "interface_declaration", "record_declaration",
                 "annotation_type_declaration"}
_JAVA_BODIES = {"class_body", "enum_body", "interface_body"}
_JAVA_SCOPES = {
    "method_declaration", "constructor_declaration", "compact_constructor_declaration", "lambda_expression",
    "block", "constructor_body", "for_statement", "enhanced_for_statement", "catch_clause",
    "try_with_resources_statement", "switch_block_statement_group", "record_declaration",
}


def _java_text(node: Node, key: str) -> str:
    target = field(node, key)
    return text(target) if target is not None else ""


def _java_type_names(children: list[Node]) -> dict[str, str]:
    return {"type:" + _java_text(node, "name"): "" for node in children if node.type in _JAVA_CLASSES}


class _JavaScopes:
    def __init__(self, children: list[Node]) -> None:
        self.scopes: list[dict[str, str]] = [{}]
        self.visible: dict[str, list[str]] = defaultdict(list)
        self.fields: list[dict[str, str]] = []
        self.methods: list[dict[str, list[tuple[int, bool, str]]]] = []
        self.has_super: list[bool] = []
        self.single_imports: dict[str, str] = {}
        self.wild_imports: set[str] = set()
        self.package = ""
        for written, kind in _java_type_names(children).items():
            self.bind(written, kind)
        for node in children:
            if node.type not in {"package_declaration", "import_declaration"}:
                continue
            parts = {part.type: part for part in node.children}
            name = parts.get("scoped_identifier", parts.get("identifier"))
            if name is None or "static" in parts:
                continue
            full = text(name)
            if node.type == "package_declaration":
                self.package = full
            elif "asterisk" in parts:
                self.wild_imports.add(full)
            else:
                self.single_imports[full.rpartition(".")[2]] = full

    def bind(self, name: str, kind: str) -> None:
        if not name:
            return
        bindings = self.visible[name]
        if name in self.scopes[-1]:
            bindings[-1] = kind
        else:
            bindings.append(kind)
        self.scopes[-1][name] = kind

    def clear(self) -> None:
        for name in self.scopes[-1]:
            bindings = self.visible[name]
            bindings.pop()
            if not bindings:
                del self.visible[name]
        self.scopes[-1].clear()

    def lookup(self, name: str) -> str:
        bindings = self.visible.get(name)
        return bindings[-1] if bindings else ""

    def kind(self, written: str) -> str:
        written = written.partition("<")[0].strip()
        if written in _JAVA_TYPES:
            return _JAVA_TYPES[written]
        head, _, rest = written.partition(".")
        tail = f".{rest}" if rest else ""
        local = f"{self.package}.{head}{tail}"
        if "type:" + head in self.visible:
            return _JAVA_TYPES.get(local, "")
        if head in self.single_imports:
            return _JAVA_TYPES.get(self.single_imports[head] + tail, "")
        if local in _JAVA_TYPES:
            return _JAVA_TYPES[local]
        return next((_JAVA_TYPES[full] for package in self.wild_imports
                     if (full := f"{package}.{head}{tail}") in _JAVA_TYPES), "")


def _java_arity(parameters: Node | None) -> tuple[int, bool]:
    if parameters is None:
        return 0, False
    items = [item for item in parameters.named_children if not item.is_extra and item.type != "receiver_parameter"]
    if items and items[-1].type == "spread_parameter":
        return len(items) - 1, True
    return len(items), False


def _java_class(
    context: _JavaScopes, children: list[Node], record_fields: dict[str, str], *, has_super: bool,
) -> None:
    fields = record_fields.copy()
    methods: dict[str, list[tuple[int, bool, str]]] = defaultdict(list)
    for name, kind in _java_type_names(children).items():
        context.bind(name, kind)
    for child in children:
        if child.type == "field_declaration":
            kind = context.kind(_java_text(child, "type"))
            for declared in child.children_by_field_name("declarator"):
                fields[_java_text(declared, "name")] = kind
        elif child.type == "method_declaration":
            arity, varargs = _java_arity(field(child, "parameters"))
            methods[_java_text(child, "name")].append((arity, varargs, context.kind(_java_text(child, "type"))))
    if has_super:
        for outer in context.fields:
            for name in outer.keys() - fields.keys():
                context.bind(name, "")
    for name, kind in fields.items():
        context.bind(name, kind)
    context.fields.append(fields)
    context.methods.append(methods)
    context.has_super.append(has_super)


def _java_factory(context: _JavaScopes, method: str, argc: int, *, explicit_this: bool) -> str:
    for methods, has_super in zip(reversed(context.methods), reversed(context.has_super)):
        if decls := methods.get(method):
            matched = [kind for arity, varargs, kind in decls if not varargs and arity == argc]
            if not matched:
                matched = [kind for arity, varargs, kind in decls if varargs and argc >= arity]
            return matched[0] if len(set(matched)) == 1 else ""
        if explicit_this or has_super:
            break
    return ""


def _java_receiver(context: _JavaScopes, expressions: dict[Node, str], node: Node | None) -> str:
    if node is None:
        return ""
    if node.type == "identifier":
        return context.lookup(text(node))
    if node.type == "field_access":
        obj = field(node, "object")
        if obj is not None and obj.type == "this" and context.fields:
            return context.fields[-1].get(_java_text(node, "field"), "")
    if node.type in {"object_creation_expression", "cast_expression"}:
        return context.kind(_java_text(node, "type"))
    return expressions.get(node, "")


def _java_invocation(
    context: _JavaScopes, expressions: dict[Node, str], sites: list[_Site], node: Node,
) -> None:
    name = field(node, "name")
    if name is None:
        return
    obj = field(node, "object")
    receiver = _java_receiver(context, expressions, obj)
    expr_row, expr_col = node.start_point
    name_row, name_col = name.start_point
    sites.append(_Site(expr_row + 1, expr_col, name_row + 1, name_col, node.end_point.row + 1,
                       True if receiver == "template" else UNKNOWN))
    method = text(name)
    if receiver == "builder":
        expressions[node] = "template" if method == "build" else "builder"
    elif context.methods and (obj is None or obj.type == "this"):
        args = field(node, "arguments")
        argc = sum(not arg.is_extra for arg in args.named_children) if args is not None else 0
        kind = _java_factory(context, method, argc, explicit_this=obj is not None)
        if kind:
            expressions[node] = kind


def _java_enter(context: _JavaScopes, node: Node, children: list[Node], parent: Node | None) -> None:
    kind = node.type
    if kind in _JAVA_CLASSES:
        context.bind("type:" + _java_text(node, "name"), "")
    if kind in _JAVA_BODIES:
        record_fields = context.scopes[-1] if parent is not None and parent.type == "record_declaration" else {}
        context.scopes.append({})
        has_super = parent is not None and field(parent, "superclass") is not None
        _java_class(context, children, record_fields, has_super=has_super)
    elif kind in _JAVA_SCOPES:
        context.scopes.append({})
    if kind == "lambda_expression":
        given = field(node, "parameters")
        if given is not None and given.type == "identifier":
            context.bind(text(given), "")
    elif kind == "identifier" and parent is not None and parent.type == "inferred_parameters":
        context.bind(text(node), "")
    elif kind in {"formal_parameter", "catch_formal_parameter", "resource"}:
        context.bind(_java_text(node, "name"), context.kind(_java_text(node, "type")))
    elif kind == "variable_declarator" and parent is not None:
        if parent.type == "local_variable_declaration":
            context.bind(_java_text(node, "name"), context.kind(_java_text(parent, "type")))
        elif parent.type == "spread_parameter":
            context.bind(_java_text(node, "name"), "")


def _java_leave(
    context: _JavaScopes, expressions: dict[Node, str], sites: list[_Site],
    node: Node, children: list[Node], parent: Node | None,
) -> None:
    kind = node.type
    if kind == "method_invocation":
        _java_invocation(context, expressions, sites, node)
    elif kind == "parenthesized_expression":
        inner = next((child for child in children if not child.is_extra), None)
        expressions[node] = _java_receiver(context, expressions, inner)
    elif kind == "variable_declarator" and parent is not None and parent.type == "local_variable_declaration":
        if _java_text(parent, "type") == "var":
            context.bind(_java_text(node, "name"), _java_receiver(context, expressions, field(node, "value")))
    elif kind == "resource" and _java_text(node, "type") == "var":
        context.bind(_java_text(node, "name"), _java_receiver(context, expressions, field(node, "value")))
    if kind in _JAVA_BODIES or kind in _JAVA_SCOPES:
        context.clear()
        context.scopes.pop()
    if kind in _JAVA_BODIES:
        context.fields.pop()
        context.methods.pop()
        context.has_super.pop()


def _java(root: Node) -> list[_Site]:
    sites: list[_Site] = []
    expressions: dict[Node, str] = {}
    top = root.named_children
    context = _JavaScopes(top)
    # A saved child list marks an exit. Visit children in source order so bindings take effect at their declaration.
    stack: list[tuple[Node, Node | None, list[Node] | None]] = [(root, None, None)]
    while stack:
        node, parent, children = stack.pop()
        if children is not None:
            _java_leave(context, expressions, sites, node, children, parent)
            if parent is not None and parent.type == "try_with_resources_statement" and node == field(parent, "body"):
                context.clear()
            continue
        children = top if parent is None else node.named_children
        if parent is not None and parent.type == "enhanced_for_statement" and node == field(parent, "body"):
            context.bind(_java_text(parent, "name"), context.kind(_java_text(parent, "type")))
        _java_enter(context, node, children, parent)
        stack.append((node, parent, children))
        stack.extend((child, node, None) for child in reversed(children))
    return sites


def _merge_waits(candidates: Sequence[_Site], line_end: int | None, *, check_end: bool) -> bool | str:
    if check_end and line_end is not None:
        candidates = [site for site in candidates if site.end_line == line_end] or candidates
    values = {site.waits for site in candidates}
    return next(iter(values)) if len(values) == 1 else UNKNOWN


def _resolve_sites(
    result: list[Call], indexes: list[int], sites: Sequence[_Site], *, is_java: bool,
) -> None:
    by_name: dict[tuple[int, int], list[_Site]] = defaultdict(list)
    by_expr: dict[tuple[int, int], list[_Site]] = defaultdict(list)
    by_span: dict[tuple[int, int], list[tuple[int, _Site]]] = defaultdict(list)
    for site in sites:
        by_name[site.name_line, site.name_col].append(site)
        by_expr[site.expr_line, site.expr_col].append(site)
        if is_java:
            by_span[site.name_line, site.name_line].append((site.name_col, site))
        else:
            by_span[site.expr_line, site.end_line].append((site.expr_col, site))
            if site.name_line != site.expr_line:
                by_span[site.name_line, site.end_line].append((site.name_col, site))

    groups: dict[tuple[int, int], list[int]] = defaultdict(list)
    for index in indexes:
        call = result[index]
        end = call.line if is_java else (call.line_end or call.line)
        groups[call.line, end].append(index)
        if call.column is None:
            continue
        key = (call.line, call.column)
        candidates = by_name.get(key) or by_expr.get(key) or ()
        value = _merge_waits(candidates, call.line_end, check_end=not is_java)
        result[index] = replace(call, waits=value)

    for span, selected in groups.items():
        spans = sorted(by_span[span], key=lambda entry: entry[0])
        for position, index in enumerate(selected):
            call = result[index]
            if call.column is not None:
                continue
            value = UNKNOWN
            if len(spans) == 1:
                value = spans[0][1].waits
            elif len(spans) == len(selected):
                value = spans[position][1].waits
            result[index] = replace(call, waits=value)


def waiting_calls(calls: Sequence[Call], files: Mapping[str, str]) -> list[Call]:
    result = list(calls)
    by_file: dict[str, list[int]] = defaultdict(list)
    for index, call in enumerate(calls):
        by_file[call.file].append(index)
    for path, indexes in by_file.items():
        data = files.get(path, "")
        ext = path.rsplit(".", 1)[-1]
        if ext == "py":
            selected = _python_calls([calls[index] for index in indexes], data)
            for position, call in selected.items():
                result[indexes[position]] = call
        elif data and (grammar := _GRAMMARS.get(ext)):
            root = parse_loosely(grammar, data.encode())
            sites = _java(root) if ext == "java" else _syntax(root)
            _resolve_sites(result, indexes, sites, is_java=ext == "java")
    return result


def waits(calls: Sequence[Call], files: Mapping[str, str]) -> dict[tuple[str, str, int, int | None, int], bool | str]:
    return {(call.repo, call.file, call.line, call.column, index): call.waits if call.waits is not None else UNKNOWN
            for index, call in enumerate(waiting_calls(calls, files))}

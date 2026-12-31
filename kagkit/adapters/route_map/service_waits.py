"""Classify waiting at an already resolved service call site."""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import replace

from kagkit.adapters.route_map.java_code import REST_TEMPLATE
from kagkit.adapters.route_map.middleware_chain import UNKNOWN
from kagkit.adapters.route_map.syntax import Node, field, parse_loosely, text, walk
from kagkit.adapters.route_map.ts_calls import _site_property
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
        prop = _site_property(node)
        line, column = node.start_point
        end, value = node.end_point.row + 1, _syntax_wait(node)
        alias = None
        if prop is not None:
            row, col = prop.start_point
            if row == line:
                alias = col
            else:
                spans[row + 1].append((col, None, end, value))
        spans[line + 1].append((column, alias, end, value))
    return spans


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
        self.methods: list[dict[str, str]] = []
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
        if "." in written:
            return _JAVA_TYPES.get(written, "")
        local = f"{self.package}.{written}"
        if "type:" + written in self.visible:
            return _JAVA_TYPES.get(local, "")
        if written in self.single_imports:
            return _JAVA_TYPES.get(self.single_imports[written], "")
        if local in _JAVA_TYPES:
            return _JAVA_TYPES[local]
        return next((kind for full, kind in _JAVA_TYPES.items()
                     if full.endswith("." + written) and full.rpartition(".")[0] in self.wild_imports), "")


def _java_zero_args(node: Node | None) -> bool:
    return node is not None and all(node.named_child(i).is_extra for i in range(node.named_child_count))


def _java_class(
    context: _JavaScopes, children: list[Node], record_fields: dict[str, str],
) -> None:
    fields = record_fields.copy()
    methods: dict[str, str] = {}
    for name, kind in _java_type_names(children).items():
        context.bind(name, kind)
    for child in children:
        if child.type == "field_declaration":
            kind = context.kind(_java_text(child, "type"))
            for declared in child.children_by_field_name("declarator"):
                fields[_java_text(declared, "name")] = kind
        elif child.type == "method_declaration" and _java_zero_args(field(child, "parameters")):
            methods[_java_text(child, "name")] = context.kind(_java_text(child, "type"))
    for name, kind in fields.items():
        context.bind(name, kind)
    context.fields.append(fields)
    context.methods.append(methods)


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
    context: _JavaScopes, expressions: dict[Node, str], spans: dict[int, list[_Span]], node: Node,
) -> None:
    name = field(node, "name")
    if name is None:
        return
    obj = field(node, "object")
    receiver = _java_receiver(context, expressions, obj)
    line = name.start_point.row + 1
    value = True if receiver == "template" else UNKNOWN
    spans[line].append((node.start_point.column, name.start_point.column, line, value))
    method = text(name)
    if receiver == "builder":
        expressions[node] = "template" if method == "build" else "builder"
    elif context.methods and (obj is None or obj.type == "this") and _java_zero_args(field(node, "arguments")):
        kind = context.methods[-1].get(method, "")
        if kind:
            expressions[node] = kind


def _java_enter(context: _JavaScopes, node: Node, children: list[Node], parent: Node | None) -> None:
    kind = node.type
    if kind in _JAVA_CLASSES:
        context.bind("type:" + _java_text(node, "name"), "")
    if kind in _JAVA_BODIES:
        record_fields = context.scopes[-1] if parent is not None and parent.type == "record_declaration" else {}
        context.scopes.append({})
        _java_class(context, children, record_fields)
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
    context: _JavaScopes, expressions: dict[Node, str], spans: dict[int, list[_Span]],
    node: Node, children: list[Node], parent: Node | None,
) -> None:
    kind = node.type
    if kind == "method_invocation":
        _java_invocation(context, expressions, spans, node)
    elif kind == "parenthesized_expression" and children:
        expressions[node] = _java_receiver(context, expressions, children[0])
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


def _java(root: Node) -> dict[int, list[_Span]]:
    spans: dict[int, list[_Span]] = defaultdict(list)
    expressions: dict[Node, str] = {}
    top = root.named_children
    context = _JavaScopes(top)
    # A saved child list marks an exit. Visit children in source order so bindings take effect at their declaration.
    stack: list[tuple[Node, Node | None, list[Node] | None]] = [(root, None, None)]
    while stack:
        node, parent, children = stack.pop()
        if children is not None:
            _java_leave(context, expressions, spans, node, children, parent)
            if parent is not None and parent.type == "try_with_resources_statement" and node == field(parent, "body"):
                context.clear()
            continue
        children = top if parent is None else node.named_children
        if parent is not None and parent.type == "enhanced_for_statement" and node == field(parent, "body"):
            context.bind(_java_text(parent, "name"), context.kind(_java_text(parent, "type")))
        _java_enter(context, node, children, parent)
        stack.append((node, parent, children))
        stack.extend((child, node, None) for child in reversed(children))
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
    for path, indexes in by_file.items():
        data = files.get(path, "")
        ext = path.rsplit(".", 1)[-1]
        if ext == "py":
            selected = _python_calls([calls[index] for index in indexes], data)
            for position, call in selected.items():
                result[indexes[position]] = call
        elif data and (grammar := _GRAMMARS.get(ext)):
            root = parse_loosely(grammar, data.encode())
            parsed = _java(root) if ext == "java" else _syntax(root)
            _indexed_calls(result, indexes, parsed, name_line=ext == "java")
    return result


def waits(calls: Sequence[Call], files: Mapping[str, str]) -> dict[tuple[str, str, int, int | None, int], bool | str]:
    return {(call.repo, call.file, call.line, call.column, index): call.waits if call.waits is not None else UNKNOWN
            for index, call in enumerate(waiting_calls(calls, files))}

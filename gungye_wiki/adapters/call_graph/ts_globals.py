"""Functions installed on the JavaScript global object by a visible bundle copy."""

from __future__ import annotations

from collections.abc import Iterator

from gungye_wiki.adapters.route_map.syntax import Node, named, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import Project, Ref, Symbol

_GLOBALS = frozenset(("global", "window", "globalThis"))


def _member(node: Node | None) -> tuple[Node, str] | None:
    if node == None or node.type != "member_expression":
        return None
    owner, prop = child(node, "object"), child(node, "property")
    return (owner, text(prop)) if owner != None and prop != None and prop.type == "property_identifier" else None


def _args(node: Node | None) -> list[Node]:
    if node == None or node.type != "call_expression":
        return []
    arguments = child(node, "arguments")
    return named(arguments) if arguments != None else []


def _builtin(project: Project, at: Ref, node: Node, names: frozenset[str]) -> bool:
    return node.type == "identifier" and text(node) in names and project.lookup(text(node), at.at(node)) is None


def _object_call(project: Project, at: Ref, node: Node | None, method: str) -> list[Node]:
    if node == None or node.type != "call_expression":
        return []
    callee = _member(child(node, "function"))
    if callee and callee[1] == method and _builtin(project, at, callee[0], frozenset(("Object",))):
        return _args(node)
    return []


def _descriptors(project: Project, at: Ref, entries: Node, callback: Node) -> Node | None:
    """The bundle in entries(getOwnPropertyDescriptors(bundle)).forEach(([k, d]) => ...)."""
    outer = _object_call(project, at, entries, "entries")
    inner = _object_call(project, at, outer[0], "getOwnPropertyDescriptors") if len(outer) == 1 else []
    if len(inner) != 1 or callback.type not in ("arrow_function", "function_expression"):
        return None
    params = project.parameters(at.at(callback))
    if len(params) != 1:
        return None
    pattern = child(params[0], "pattern") or params[0]
    keys = named(pattern)
    if pattern.type != "array_pattern" or len(keys) != 2 or any(k.type != "identifier" for k in keys):
        return None
    body = child(callback, "body")
    if body != None and body.type == "statement_block":
        statements = named(body)
        if len(statements) != 1 or statements[0].type != "expression_statement":
            return None
        body = named(statements[0])[0]
    args = _object_call(project, at, body, "defineProperty")
    if len(args) == 3 and _builtin(project, at, args[0], _GLOBALS) and all(
        node.type == "identifier" and text(node) == text(key) for node, key in zip(args[1:], keys)
    ):
        return inner[0]
    return None


def _copied(project: Project, at: Ref) -> Iterator[tuple[Node, str, str]]:
    """Bundle expression, property filter and installed name (empty for a whole bundle)."""
    node = at.node
    if node.type == "assignment_expression":
        left, right = _member(child(node, "left")), _member(child(node, "right"))
        if left and right and _builtin(project, at, left[0], _GLOBALS):
            yield right[0], right[1], left[1]
    if node.type != "call_expression":
        return
    args = _object_call(project, at, node, "assign")
    if len(args) >= 2 and _builtin(project, at, args[0], _GLOBALS):
        for bundle in args[1:]:
            yield bundle, "", ""
    callee, args = _member(child(node, "function")), _args(node)
    if callee and callee[1] == "forEach" and len(args) == 1:
        if (bundle := _descriptors(project, at, callee[0], args[0])) != None:
            yield bundle, "", ""


def _function(project: Project, symbol: Symbol) -> Ref | None:
    if symbol.kind == "func":
        return symbol.ref
    return project.function_of(symbol.ref) if symbol.kind == "var" and symbol.ref else None


def _esm(project: Project, at: Ref, specifier: str) -> dict[str, Ref]:
    file = project.module_of(at.file, specifier)
    if file is None:
        return {}
    return {name: fn for name in project.exports(file)
            if (fn := _function(project, project.follow(Symbol("import", source=specifier, name=name), at, 0)))}


def _commonjs(project: Project, at: Ref, depth: int) -> dict[str, Ref]:
    loader, args = child(at.node, "function"), _args(at.node)
    if loader == None or len(args) != 1 or args[0].type != "string":
        return {}
    if not _builtin(project, at, loader, frozenset(("require",))):
        return {}
    file = project.module_of(at.file, text(args[0])[1:-1])
    if file is None:
        return {}
    root = project.modules[file].root
    exports: dict[str, Ref] = {}
    for statement in named(root.node):
        if statement.type != "expression_statement":
            continue
        expr = named(statement)[0]
        if expr.type != "assignment_expression":
            continue
        left, right = _member(child(expr, "left")), child(expr, "right")
        if not left or right == None:
            continue
        owner, prop = left
        module = _member(owner)
        if prop == "exports" and _builtin(project, root, owner, frozenset(("module",))):
            exports = _bundle(project, root.at(right), depth + 1)
        elif _builtin(project, root, owner, frozenset(("exports",))) or (
            module and module[1] == "exports" and _builtin(project, root, module[0], frozenset(("module",)))
        ):
            target = project.function_of(root.at(right))
            if target:
                exports[prop] = target
            else:
                exports.pop(prop, None)
    return exports


def _bundle(project: Project, at: Ref, depth: int = 0) -> dict[str, Ref]:
    if depth > 12:
        return {}
    if at.node.type == "identifier":
        symbol = project.lookup(text(at.node), at)
        if symbol and symbol.kind == "import" and symbol.name == "*":
            return _esm(project, at, symbol.source)
        if symbol and (resolved := project.follow(symbol, at, 0)).kind == "var" and resolved.ref:
            return _bundle(project, resolved.ref, depth + 1)
    if at.node.type == "call_expression" and (exports := _commonjs(project, at, depth)):
        return exports
    literal = project.object_literal(at)
    if literal is None:
        return {}
    functions: dict[str, Ref] = {}
    for entry in named(literal.node):
        if entry.type == "spread_element":
            functions.update(_bundle(project, literal.at(named(entry)[0]), depth + 1))
        elif pair := project.property_of(literal, entry):
            if target := project.function_of(pair[1]):
                functions[pair[0]] = target
            else:
                functions.pop(pair[0], None)
    return functions


def copies(project: Project) -> Iterator[tuple[str, Ref, Ref]]:
    """Installed name, function definition, and copy site in source order within each file."""
    for file in sorted(project.modules):
        root = project.modules[file].root
        for node in walk(root.node):
            if node.type not in ("assignment_expression", "call_expression"):
                continue
            site = root.at(node)
            for bundle, prop, alias in _copied(project, site):
                functions = _bundle(project, site.at(bundle))
                for name, function in functions.items():
                    if not prop or prop == name:
                        yield alias or name, function, site

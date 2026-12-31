"""Classify waiting at an already resolved service call site."""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field as dataclass_field, replace
from typing import Literal

from gungye_wiki.adapters.route_map.java_code import REST_TEMPLATE
from gungye_wiki.adapters.route_map.middleware_chain import UNKNOWN
from gungye_wiki.adapters.route_map.syntax import Node, field, parse_loosely, text, walk
from gungye_wiki.adapters.route_map.ts_calls import _site_property
from gungye_wiki.domain.route_map import Call

_GRAMMARS = {
    "ts": "typescript", "mts": "typescript", "cts": "typescript", "js": "typescript",
    "tsx": "tsx", "jsx": "tsx", "mjs": "tsx", "cjs": "tsx", "java": "java",
}
_HTTP_METHODS = frozenset({
    "request", "stream", "get", "post", "put", "patch", "delete", "head", "options", "send",
})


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


_OTHER = object()
_DELETED = object()
_ANNOTATED = object()
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
_BRANCHES = (ast.Try, ast.TryStar, ast.Match)
_SHORT_CIRCUIT = (ast.Compare, ast.BoolOp, ast.If, ast.IfExp, ast.While, ast.Assert)
_IMPLICIT_CALLS = (ast.Attribute, ast.Subscript, ast.BinOp, ast.UnaryOp, ast.FormattedValue,
                   ast.Starred, ast.Raise, ast.Await)


@dataclass(frozen=True)
class _Import:
    dotted: str


@dataclass
class _PyScope:
    kind: Literal["module", "class", "function", "comp"]
    conditional: bool = False
    deferred: bool = False
    live: dict[str, list[object]] = dataclass_field(default_factory=dict)
    final: dict[str, list[object]] = dataclass_field(default_factory=dict)
    locals: dict[str, list[object]] = dataclass_field(default_factory=dict)
    globals_set: set[str] = dataclass_field(default_factory=set)
    nonlocals_set: set[str] = dataclass_field(default_factory=set)
    global_writers: set[str] = dataclass_field(default_factory=set)
    star_live: bool = False
    deleted_after_star: set[str] = dataclass_field(default_factory=set)
    module_at_def: dict[str, list[object]] = dataclass_field(default_factory=dict)
    star_at_def: bool = False
    deleted_at_def: set[str] = dataclass_field(default_factory=set)
    tainted_after_def: set[str] = dataclass_field(default_factory=set)


_PyChain = tuple[_PyScope, ...]


@dataclass(frozen=True)
class _PyBinding:
    name: str
    value: object
    conditional: bool


@dataclass(frozen=True)
class _PyDefAnchor:
    scope: _PyScope


class _PyInvoke:
    """An operation that can execute user code."""


@dataclass(frozen=True)
class _PyRepeat:
    local_names: tuple[str, ...]
    global_names: tuple[str, ...]
    deferred_globals: tuple[str, ...]
    invokes: bool


@dataclass
class _LoopFrame:
    scope: _PyScope
    depth: int
    local_names: set[str] = dataclass_field(default_factory=set)
    global_names: set[str] = dataclass_field(default_factory=set)
    deferred_globals: set[str] = dataclass_field(default_factory=set)
    invokes: bool = False


_INVOKE = _PyInvoke()
_EMPTY_REPEAT = _PyRepeat((), (), (), False)
_PyEvent = tuple[_PyChain, _PyBinding | _PyDefAnchor | _PyInvoke | _PyRepeat | ast.Call | ast.Name]


def _in_deferred(chain: _PyChain) -> bool:
    return any(scope.deferred for scope in chain)


def _deferred_depth(chain: _PyChain) -> int:
    return sum(scope.deferred for scope in chain)


def _nonlocal_scope(name: str, enclosing: _PyChain) -> _PyScope | None:
    return next((scope for scope in reversed(enclosing)
                 if scope.kind == "function" and name in scope.locals), None)


def _lookup_live(name: str, names: Mapping[str, list[object]], *,
                 star: bool, deleted: set[str]) -> Sequence[object]:
    if name in names:
        return names[name]
    return [_OTHER] if star and name not in deleted else ()


def _lookup_module(name: str, scope_chain: _PyChain, *, in_deferred: bool) -> Sequence[object]:
    module = scope_chain[0]
    if not in_deferred:
        return _lookup_live(name, module.live, star=module.star_live, deleted=module.deleted_after_star)
    if name in module.global_writers:
        return ()
    if "*" not in module.final:
        return module.final.get(name, ())
    top_def = next(scope for scope in scope_chain if scope.deferred)
    if name in top_def.tainted_after_def or "*" in top_def.tainted_after_def:
        return ()
    return _lookup_live(name, top_def.module_at_def, star=top_def.star_at_def, deleted=top_def.deleted_at_def)


def _lookup(name: str, scope_chain: _PyChain, *, in_deferred: bool) -> Sequence[object]:
    current = scope_chain[-1]
    for index in range(len(scope_chain) - 1, -1, -1):
        scope = scope_chain[index]
        if scope.kind == "class" and scope is not current:
            continue
        if scope.kind == "module" or name in scope.globals_set:
            return _lookup_module(name, scope_chain, in_deferred=in_deferred)
        if name in scope.nonlocals_set:
            owner = _nonlocal_scope(name, scope_chain[:index])
            return () if owner is None else owner.locals[name]
        if scope.kind == "class":
            if live := _lookup_live(name, scope.live, star=scope.star_live, deleted=scope.deleted_after_star):
                return live
            if name in scope.locals:
                # A class-local name missing at runtime uses module globals.
                return _lookup_module(name, scope_chain, in_deferred=in_deferred)
        elif name in scope.locals:
            return scope.locals[name]
    return ()


def _dotted_at(node: ast.expr, loaded_names: Mapping[ast.Name, str]) -> str:
    if isinstance(node, ast.Name):
        return loaded_names.get(node, "")
    if isinstance(node, ast.Attribute) and (front := _dotted_at(node.value, loaded_names)):
        return f"{front}.{node.attr}"
    return ""


class _PyWalk:
    """Record bindings and calls in execution order during one AST walk."""

    def __init__(self) -> None:
        self.events: list[_PyEvent] = []
        self.awaited: set[ast.expr] = set()
        self.call_roots: set[ast.Name] = set()
        self.loops: list[_LoopFrame] = []

    def bind(self, chain: _PyChain, name: str, value: object, conditional: bool) -> None:
        self.events.append((chain, _PyBinding(name, value, conditional)))
        scope = chain[-1]
        if self.loops and value is not _ANNOTATED and name not in scope.nonlocals_set:
            depth = _deferred_depth(chain)
            is_global = scope.kind == "module" or name in scope.globals_set
            for frame in self.loops:
                if is_global and depth > frame.depth:
                    frame.deferred_globals.add(name)
                elif depth == frame.depth:
                    if is_global:
                        frame.global_names.add(name)
                    elif scope is frame.scope and scope.kind == "class":
                        frame.local_names.add(name)

    def invoke(self, chain: _PyChain) -> None:
        self.events.append((chain, _INVOKE))
        if self.loops:
            depth = _deferred_depth(chain)
            for frame in self.loops:
                if frame.depth == depth:
                    frame.invokes = True

    def begin_loop(self, chain: _PyChain) -> int:
        slot = len(self.events)
        self.events.append((chain, _EMPTY_REPEAT))
        self.loops.append(_LoopFrame(chain[-1], _deferred_depth(chain)))
        return slot

    def end_loop(self, slot: int, chain: _PyChain) -> None:
        frame = self.loops.pop()
        self.events[slot] = (chain, _PyRepeat(
            tuple(sorted(frame.local_names)),
            tuple(sorted(frame.global_names)),
            tuple(sorted(frame.deferred_globals)),
            frame.invokes,
        ))

    def visit(self, node: ast.AST, chain: _PyChain, conditional: bool = False) -> None:
        scope = chain[-1]
        if isinstance(node, _FUNCTIONS):
            self.function(node, chain, conditional)
        elif isinstance(node, ast.ClassDef):
            self.class_body(node, chain, conditional)
        elif isinstance(node, _COMPREHENSIONS):
            self.comprehension(node, chain, conditional)
        elif isinstance(node, ast.Call):
            self.call(node, chain, conditional)
        elif isinstance(node, _SHORT_CIRCUIT):
            self.short_circuit(node, chain, conditional)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            self.with_body(node, chain, conditional)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            declarations = scope.globals_set if isinstance(node, ast.Global) else scope.nonlocals_set
            declarations.update(node.names)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            self.imports(node, chain, conditional)
        elif isinstance(node, ast.Name):
            if isinstance(node.ctx, (ast.Store, ast.Del)):
                self.bind(chain, node.id, _DELETED if isinstance(node.ctx, ast.Del) else _OTHER, conditional)
            elif isinstance(node.ctx, ast.Load) and node in self.call_roots:
                self.events.append((chain, node))
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr, ast.For, ast.AsyncFor)):
            self.assignment(node, chain, conditional)
        else:
            self.children(node, chain, conditional)

    def short_circuit(self, node: ast.Compare | ast.BoolOp | ast.If | ast.IfExp | ast.While | ast.Assert,
                      chain: _PyChain, conditional: bool) -> None:
        if isinstance(node, ast.Compare):
            self.visit(node.left, chain, conditional)
            for index, comparator in enumerate(node.comparators):
                self.visit(comparator, chain, conditional or index > 0)
                self.invoke(chain)
        elif isinstance(node, ast.BoolOp):
            for index, value in enumerate(node.values):
                if index > 0:
                    self.invoke(chain)
                self.visit(value, chain, conditional or index > 0)
        else:
            slot = self.begin_loop(chain) if isinstance(node, ast.While) else None
            self.visit(node.test, chain, conditional or isinstance(node, ast.Assert))
            self.invoke(chain)
            if isinstance(node, ast.Assert):
                if node.msg is not None:
                    self.visit(node.msg, chain, True)
            elif isinstance(node, ast.IfExp):
                self.visit(node.body, chain, True)
                self.visit(node.orelse, chain, True)
            else:
                for statement in node.body:
                    self.visit(statement, chain, True)
                if slot is not None:
                    self.end_loop(slot, chain)
                for statement in node.orelse:
                    self.visit(statement, chain, True)

    def dict_chunk(
        self, pairs: Sequence[tuple[ast.expr, ast.expr]], chain: _PyChain, conditional: bool,
    ) -> None:
        # CPython slices adjacent pairs and uses MAP_ADD for chunks larger than 15 pairs.
        for offset in range(0, len(pairs), 17):
            chunk = pairs[offset : offset + 17]
            per_item = len(chunk) > 15
            for key, value in chunk:
                self.visit(key, chain, conditional)
                self.visit(value, chain, conditional)
                if per_item:
                    self.invoke(chain)
            if not per_item and chunk:
                self.invoke(chain)

    def collection(self, node: ast.Dict | ast.Set, chain: _PyChain, conditional: bool) -> None:
        if isinstance(node, ast.Dict):
            pairs: list[tuple[ast.expr, ast.expr]] = []
            for key, value in zip(node.keys, node.values):
                if key is None:
                    self.dict_chunk(pairs, chain, conditional)
                    pairs = []
                    self.visit(value, chain, conditional)
                    # Merging a literal empty dict cannot call mapping or key hooks.
                    if not (isinstance(value, ast.Dict) and not value.keys):
                        self.invoke(chain)
                else:
                    pairs.append((key, value))
            self.dict_chunk(pairs, chain, conditional)
            return

        first_star = next((i for i, item in enumerate(node.elts) if isinstance(item, ast.Starred)), None)
        leading = len(node.elts) if first_star is None else first_star
        # CPython reserves a stack slot for unpacking when it chooses BUILD_SET or SET_ADD.
        batch_leading = leading + (first_star is not None) <= 30
        for index, element in enumerate(node.elts):
            if index == first_star and batch_leading and leading > 0:
                self.invoke(chain)
            if isinstance(element, ast.Starred):
                # The empty tuple takes the unpacking path without adding or hashing items.
                if not (isinstance(element.value, ast.Tuple) and not element.value.elts):
                    self.visit(element, chain, conditional)
                continue
            self.visit(element, chain, conditional)
            if not batch_leading or (first_star is not None and index > first_star):
                self.invoke(chain)
        if first_star is None and batch_leading and leading > 0:
            self.invoke(chain)

    def children(self, node: ast.AST, chain: _PyChain, conditional: bool) -> None:
        if isinstance(node, ast.Await):
            self.awaited.add(node.value)
        if isinstance(node, ast.ExceptHandler):
            if node.type is not None:
                self.visit(node.type, chain, conditional)
                self.invoke(chain)
            if node.name:
                self.bind(chain, node.name, _OTHER, conditional)
            for statement in node.body:
                self.visit(statement, chain, conditional)
            if node.name:
                self.bind(chain, node.name, _DELETED, conditional)
            return
        if isinstance(node, ast.Match):
            self.visit(node.subject, chain, conditional)
            for case in node.cases:
                self.invoke(chain)
                self.visit(case, chain, True)
            return
        if isinstance(node, ast.match_case):
            self.visit(node.pattern, chain, True)
            if node.guard is not None:
                self.visit(node.guard, chain, True)
                self.invoke(chain)
            for statement in node.body:
                self.visit(statement, chain, True)
            return
        conditional = conditional or isinstance(node, _BRANCHES)
        if isinstance(node, (ast.Tuple, ast.List)) and isinstance(node.ctx, ast.Store):
            self.invoke(chain)
        if isinstance(node, (ast.Dict, ast.Set)):
            self.collection(node, chain, conditional)
        else:
            for part in ast.iter_child_nodes(node):
                self.visit(part, chain, conditional)
        if isinstance(node, _IMPLICIT_CALLS):
            self.invoke(chain)
        if isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            self.bind(chain, node.name, _OTHER, conditional)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            self.bind(chain, node.rest, _OTHER, conditional)

    def call(self, node: ast.Call, chain: _PyChain, conditional: bool) -> None:
        root = node.func
        while isinstance(root, ast.Attribute):
            root = root.value
        if isinstance(root, ast.Name):
            self.call_roots.add(root)
        self.visit(node.func, chain, conditional)
        for arg in node.args:
            self.visit(arg, chain, conditional)
        for keyword in node.keywords:
            self.visit(keyword.value, chain, conditional)
            if keyword.arg is None:
                self.invoke(chain)
        self.events.append((chain, node))
        self.invoke(chain)

    def with_body(self, node: ast.With | ast.AsyncWith, chain: _PyChain, conditional: bool) -> None:
        for item in node.items:
            self.visit(item.context_expr, chain, conditional)
            self.invoke(chain)
            if item.optional_vars is not None:
                self.visit(item.optional_vars, chain, conditional)
        for statement in node.body:
            self.visit(statement, chain, conditional)
        self.invoke(chain)

    def function(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda,
                 chain: _PyChain, conditional: bool) -> None:
        inner = (*chain, _PyScope("function", deferred=True))
        args = node.args
        if not isinstance(node, ast.Lambda):
            for decorator in node.decorator_list:
                self.visit(decorator, chain, conditional)
        for default in (*args.defaults, *args.kw_defaults):
            if default is not None:
                self.visit(default, chain, conditional)
        for arg in (*args.posonlyargs, *args.args, args.vararg, *args.kwonlyargs, args.kwarg):
            if arg is not None:
                if arg.annotation is not None:
                    self.visit(arg.annotation, chain, conditional)
                self.bind(inner, arg.arg, _OTHER, False)
        if not isinstance(node, ast.Lambda):
            if node.returns is not None:
                self.visit(node.returns, chain, conditional)
            if node.decorator_list:
                self.invoke(chain)
            self.bind(chain, node.name, _OTHER, conditional)
        if not _in_deferred(chain):
            self.events.append((chain, _PyDefAnchor(inner[-1])))
        if isinstance(node, ast.Lambda):
            self.visit(node.body, inner)
        else:
            for statement in node.body:
                self.visit(statement, inner)

    def class_body(self, node: ast.ClassDef, chain: _PyChain, conditional: bool) -> None:
        for expression in (*node.decorator_list, *node.bases, *(key.value for key in node.keywords)):
            self.visit(expression, chain, conditional)
        if node.bases or node.keywords:
            self.invoke(chain)
        inner = (*chain, _PyScope("class", conditional=conditional))
        for statement in node.body:
            self.visit(statement, inner)
        if node.bases or node.keywords or node.decorator_list:
            self.invoke(chain)
        self.bind(chain, node.name, _OTHER, conditional)

    def comprehension(self, node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp,
                      chain: _PyChain, conditional: bool) -> None:
        deferred = isinstance(node, ast.GeneratorExp)
        inner = (*chain, _PyScope("comp", deferred=deferred))
        for index, generator in enumerate(node.generators):
            iterable_chain = inner if index else chain
            self.visit(generator.iter, iterable_chain, conditional or index > 0)
            self.invoke(iterable_chain)
            if index == 0 and deferred and not _in_deferred(chain):
                self.events.append((chain, _PyDefAnchor(inner[-1])))
            self.visit(generator.target, inner, True)
            for condition in generator.ifs:
                self.visit(condition, inner, True)
                self.invoke(inner)
        expressions = (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,)
        for expression in expressions:
            self.visit(expression, inner, True)
        if isinstance(node, (ast.SetComp, ast.DictComp)):
            self.invoke(inner)

    def imports(self, node: ast.Import | ast.ImportFrom, chain: _PyChain, conditional: bool) -> None:
        for alias in node.names:
            if isinstance(node, ast.Import):
                name = alias.asname or alias.name.partition(".")[0]
                dotted = alias.name if alias.asname else name
            else:
                name = alias.asname or alias.name
                prefix = "." * node.level + (node.module or "")
                dotted = prefix + ("." if node.module else "") + alias.name
            self.bind(chain, name, _Import(dotted), conditional)

    def assignment(self, node: ast.Assign | ast.AnnAssign | ast.AugAssign | ast.NamedExpr | ast.For | ast.AsyncFor,
                   chain: _PyChain, conditional: bool) -> None:
        if isinstance(node, (ast.For, ast.AsyncFor)):
            self.visit(node.iter, chain, conditional)
            self.invoke(chain)
            slot = self.begin_loop(chain)
            self.visit(node.target, chain, True)
            for statement in node.body:
                self.visit(statement, chain, True)
            self.invoke(chain)
            self.end_loop(slot, chain)
            for statement in node.orelse:
                self.visit(statement, chain, True)
            return
        if isinstance(node, ast.AugAssign) and not isinstance(node.target, ast.Name):
            self.visit(node.target, chain, conditional)
            self.visit(node.value, chain, conditional)
            self.invoke(chain)
            return
        if node.value is not None:
            self.visit(node.value, chain, conditional)
        if isinstance(node, ast.AugAssign):
            self.invoke(chain)
        if isinstance(node, ast.NamedExpr):
            target_chain = chain
            while target_chain[-1].kind == "comp":
                target_chain = target_chain[:-1]
            if target_chain[-1].kind == "module" and _in_deferred(chain) and isinstance(node.target, ast.Name):
                target_chain = (*target_chain, _PyScope("comp", deferred=True, globals_set={node.target.id}))
            chain = target_chain
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if node.value is not None or chain[-1].kind == "function" or not isinstance(target, ast.Name):
                self.visit(target, chain, conditional)
            elif chain[-1].kind == "class":
                self.bind(chain, target.id, _ANNOTATED, conditional)
        if isinstance(node, ast.AnnAssign):
            self.visit(node.annotation, chain, conditional)


def _escapes_conditionally(chain: _PyChain, event: _PyBinding) -> bool:
    return event.conditional or any(scope.conditional for scope in chain[1:])


def _collect_bindings(events: Sequence[_PyEvent]) -> None:
    forwarded: list[tuple[_PyChain, _PyBinding]] = []
    anchors: list[_PyScope] = []
    for chain, event in events:
        if isinstance(event, _PyDefAnchor):
            anchors.append(event.scope)
        if not isinstance(event, _PyBinding):
            continue
        scope, name = chain[-1], event.name
        if scope.kind == "module" or name in scope.globals_set:
            module = chain[0]
            names = module.final
            for anchor in anchors:
                anchor.tainted_after_def.add(name)
            if name in scope.globals_set and _in_deferred(chain):
                module.global_writers.add(name)
        elif name in scope.nonlocals_set:
            forwarded.append((chain, event))
            continue
        elif scope.kind in {"function", "comp", "class"}:
            names = scope.locals
        else:
            continue
        names.setdefault(name, []).append(event.value)
    for chain, event in forwarded:
        if (owner := _nonlocal_scope(event.name, chain[:-1])) is not None:
            value = _OTHER if _escapes_conditionally(chain, event) else event.value
            owner.locals[event.name].append(value)


def _taint_scope(scope: _PyScope, names: Sequence[str]) -> None:
    for name in names:
        if name == "*":
            for key in scope.live:
                scope.live[key] = [_OTHER]
            scope.star_live = True
            scope.deleted_after_star.clear()
        else:
            scope.live[name] = [_OTHER]
            scope.deleted_after_star.discard(name)


def _live_binding(chain: _PyChain, event: _PyBinding, seen_global_writers: set[str], *, in_deferred: bool) -> None:
    scope, name = chain[-1], event.name
    conditional = event.conditional
    if event.value is _ANNOTATED or name in scope.nonlocals_set:
        return
    if name in scope.globals_set:
        if in_deferred:
            seen_global_writers.add(name)
            return
        scope = chain[0]
        conditional = _escapes_conditionally(chain, event)
    if scope.kind not in {"module", "class"}:
        return
    if name == "*" or conditional:
        _taint_scope(scope, (name,))
    elif event.value is _DELETED:
        scope.live.pop(name, None)
        if scope.star_live:
            scope.deleted_after_star.add(name)
    else:
        scope.live[name] = [event.value]
        scope.deleted_after_star.discard(name)


def _python_bindings(tree: ast.Module) -> tuple[dict[ast.Call, str], set[ast.expr]]:
    walk = _PyWalk()
    module = _PyScope("module")
    walk.visit(tree, (module,))
    # Final lexical bindings can come after a call. Replay the recorded events for live names.
    _collect_bindings(walk.events)
    dotted_calls: dict[ast.Call, str] = {}
    loaded_names: dict[ast.Name, str] = {}
    seen_global_writers: set[str] = set()
    for chain, event in walk.events:
        in_deferred = _in_deferred(chain)
        if isinstance(event, _PyBinding):
            _live_binding(chain, event, seen_global_writers, in_deferred=in_deferred)
        elif isinstance(event, _PyDefAnchor):
            scope = event.scope
            scope.module_at_def = {name: list(values) for name, values in module.live.items()}
            scope.star_at_def = module.star_live
            scope.deleted_at_def = set(module.deleted_after_star)
        elif isinstance(event, _PyRepeat):
            seen_global_writers.update(event.deferred_globals)
            if not in_deferred:
                _taint_scope(module, event.global_names)
                if chain[-1].kind == "class":
                    _taint_scope(chain[-1], event.local_names)
                if event.invokes:
                    _taint_scope(module, tuple(seen_global_writers))
        elif isinstance(event, ast.Name):
            found = _lookup(event.id, chain, in_deferred=in_deferred)
            if len(found) == 1 and isinstance(found[0], _Import):
                loaded_names[event] = found[0].dotted
        elif isinstance(event, ast.Call):
            dotted_calls[event] = _dotted_at(event.func, loaded_names)
        elif isinstance(event, _PyInvoke) and not in_deferred:
            _taint_scope(module, tuple(seen_global_writers))
    return dotted_calls, walk.awaited


def _python(data: str) -> dict[int, list[tuple[int, int, bool | str]]]:
    try:
        tree = ast.parse(data)
    except (ValueError, SyntaxError, RecursionError):
        return {}
    dotted_calls, awaited = _python_bindings(tree)
    detached = {arg for node, target in dotted_calls.items()
                if target in {"asyncio.create_task", "asyncio.tasks.create_task"}
                for arg in node.args}
    result: dict[int, list[tuple[int, int, bool | str]]] = defaultdict(list)
    for node, target in dotted_calls.items():
        mod_name, _, method_name = target.rpartition(".")
        sync = mod_name == "requests" and method_name in _HTTP_METHODS
        if node in awaited or node in detached or sync or _method(node.func) in _HTTP_METHODS:
            value = True if node in awaited or sync else False if node in detached else UNKNOWN
            result[node.lineno].append((node.col_offset, node.end_lineno or node.lineno, value))
    return {line: sorted(spans, key=lambda item: (item[0], item[1])) for line, spans in result.items()}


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

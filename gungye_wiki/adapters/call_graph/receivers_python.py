"""Receivers of Python calls: imports, annotations and single assignments."""

from __future__ import annotations

import ast
import builtins
from collections.abc import Callable, Iterable, Iterator, Mapping

from gungye_wiki.adapters.analyzer.python_ast import _attribute_chain
from gungye_wiki.adapters.call_graph.receivers import (
    DEPTH, LOOSE, OUT, Classes, ClassInfo, Origin, Receivers, Target, Verdict, inside, outside,
)
from gungye_wiki.adapters.call_graph.sites import FileCode, Site
from gungye_wiki.domain.qualified_name import last

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_LITERALS = (ast.Constant, ast.JoinedStr, ast.List, ast.Dict, ast.Set, ast.Tuple, ast.ListComp, ast.DictComp, ast.SetComp)
# Library functions that give back (a part of) what they were given.
_PASSING = frozenset("copy deepcopy replace cast reduce partial wraps choice".split())
_PLAIN_TYPES = frozenset("str bytes int float bool bytearray open".split())
_PROVIDERS = frozenset(("dependency_injector.providers.Singleton", "dependency_injector.providers.Factory"))


def _end(node: ast.expr) -> tuple[int, int]:
    """(last line, column after it)."""
    assert node.end_lineno is not None and node.end_col_offset is not None  # a parsed tree has both
    return node.end_lineno, node.end_col_offset


def _class(info: ClassInfo) -> ast.ClassDef:
    assert isinstance(info.node, ast.ClassDef)  # this reader lists nothing else as a class
    return info.node


def _body(nodes: Iterable[ast.AST]) -> Iterator[ast.AST]:
    for node in nodes:
        yield node
        if not isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
            yield from _body(ast.iter_child_nodes(node))


def _written_value(node: ast.AST | None) -> ast.expr | None:
    return node.value if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) else None


class PythonReceivers(Receivers):
    def __init__(
        self, codes: Mapping[str, FileCode], tree: Callable[[str], ast.Module], files: Iterable[str],
        resolve_module: Callable[[str, int, str], str | None],
    ) -> None:
        super().__init__(codes, tree)
        self._resolve_module = resolve_module
        self.roots = {part.removesuffix(".py") for name in files for part in name.split("/")}
        self._parents: dict[str, dict[ast.AST, ast.AST]] = {}
        self._functions: dict[str, set[Target]] = {}
        for file, code in codes.items():
            for item in code.definitions:
                if item.symbol.kind == "function":
                    name = item.symbol.qualname
                    self._functions.setdefault(last(name), set()).add((file, name))

    def _collect(self, file: str, classes: Classes) -> None:
        def visit(node: ast.AST, names: tuple[str, ...]) -> None:
            for part in ast.iter_child_nodes(node):
                inner = names
                if isinstance(part, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    inner = (*names, part.name)
                if isinstance(part, ast.ClassDef):
                    supers = [b.value if isinstance(b, ast.Subscript) else b for b in part.bases]
                    bases = []
                    for base in supers:
                        if (source := self._source_member(file, base)) is not None and isinstance(source[1], ast.ClassDef):
                            bases.append(source[1].name)
                        elif isinstance(base, ast.Name):
                            bases.append(base.id)
                        elif isinstance(base, ast.Attribute):
                            bases.append(base.attr)
                    classes.add(ClassInfo(file, ".".join(inner), part, tuple(bases)))
                visit(part, inner)

        visit(self.parsed(file), ())

    def _parent(self, file: str, node: ast.AST | None) -> ast.AST | None:
        if file not in self._parents:
            self._parents[file] = {c: p for p in ast.walk(self.parsed(file)) for c in ast.iter_child_nodes(p)}
        return self._parents[file].get(node) if node is not None else None

    def parsed(self, file: str) -> ast.Module:
        found = self.tree(file)  # kept by the base class: one tree for each file
        assert isinstance(found, ast.Module)  # this reader is made with `ast.parse`
        return found

    def _call(self, file: str, site: Site) -> ast.Call | None:
        for node in ast.walk(self.parsed(file)):
            if isinstance(node, ast.Call):
                f = node.func
                if isinstance(f, ast.Name) and (f.id, f.lineno - 1, f.col_offset) == (site.name, site.row, site.column):
                    return node
                if isinstance(f, ast.Attribute) and f.attr == site.name and _end(f)[0] - 1 == site.row and (
                        _end(f)[1] - len(site.name.encode("utf-8")) == site.column):
                    return node
        return None

    def _judge(self, file: str, site: Site) -> Origin | Verdict | None:
        call = self._call(file, site)
        if call is None:
            return None
        if isinstance(call.func, ast.Name):
            bound = self._bound(file, call.func)
            if bound is None:
                return self._top_level(site.name)
            found = self._import(file, bound) if isinstance(bound, (ast.Import, ast.ImportFrom)) else None
            return found if found is not None and not found.names else None
        func = call.func
        assert isinstance(func, ast.Attribute)  # `_call` finds a name or an attribute, nothing else
        if isinstance(func.value, ast.Name) and isinstance(bound := self._bound(file, func.value), (ast.Import, ast.ImportFrom)):
            found = self._import(file, bound)
            if found is None:  # a module of the source: its own functions and classes
                return self._by_name(site.name)
        origin = self._origin(file, func.value, 0)
        return self._by_name(site.name) if origin is None else origin

    def _by_name(self, name: str) -> Verdict | None:
        choices = self._functions.get(name, set())
        return Verdict(among=tuple(choices)) if len(choices) == 1 else None

    def wired_target(self, file: str, site: Site) -> Target | None:
        if site.form not in ("other", "self"):
            return None
        call = self._call(file, site)
        if call is None or not isinstance(call.func, ast.Attribute):
            return None
        receiver = call.func.value
        if isinstance(receiver, ast.Attribute):
            if not isinstance(receiver.value, ast.Name):
                return None
            bound = self._bound(file, receiver.value)
            if not isinstance(bound, ast.arg):
                return None
            owner = self._instance_parameter(file, bound)
            origin = self._attribute(owner, receiver.attr, 0) if owner is not None else None
        elif isinstance(receiver, ast.Call):
            origin = self._provided(file, receiver.func, 0)
        else:
            return None
        if origin is not None and origin.names:
            targets = self._members(origin.names, site.name).among
            if len(targets) == 1:
                return targets[0]
        return None

    def _imported_name(self, file: str, node: ast.expr) -> tuple[int, str] | None:
        names = _attribute_chain(node)
        if not names:
            return None
        root = node
        while isinstance(root, ast.Attribute):
            root = root.value
        assert isinstance(root, ast.Name)
        bound = self._bound(file, root)
        if not isinstance(bound, (ast.Import, ast.ImportFrom)):
            return None
        choices = [a for a in bound.names if (a.asname or a.name.split(".")[0]) == root.id]
        if len(choices) != 1:
            return None
        alias, = choices
        if isinstance(bound, ast.ImportFrom):
            return bound.level, ".".join(p for p in (bound.module, alias.name, *names[1:]) if p)
        if alias.asname:
            return 0, ".".join((alias.name, *names[1:]))
        written = ".".join(names)
        if written == alias.name or written.startswith(alias.name + "."):
            return 0, written
        return None

    def _source_member(self, file: str, node: ast.expr) -> tuple[str, ast.AST] | None:
        imported = self._imported_name(file, node)
        if imported is None:
            return None
        level, fullname = imported
        module, _, name = fullname.rpartition(".")
        origin = self._resolve_module(file, level, module) if module or level else None
        if origin is None or origin not in self.codes:
            return None
        bindings = list(self._bindings(self.parsed(origin), name))
        return (origin, bindings[0]) if len(bindings) == 1 else None

    def _provided(self, file: str, func: ast.expr, depth: int) -> Origin | None:
        if depth > DEPTH:
            return None
        if direct := self._source_member(file, func):
            file, binding = direct
            value = _written_value(self._parent(file, binding))
        elif isinstance(func, ast.Name):
            value = _written_value(self._parent(file, self._bound(file, func)))
        elif isinstance(func, ast.Attribute):
            owner = self._origin(file, func.value, depth + 1)
            member = self._attribute_declaration(owner, func.attr) if owner is not None else None
            if member is None:
                return None
            info, _, assigned = member
            file = info.file
            value = _written_value(assigned[0]) if len(assigned) == 1 else None
        else:
            return None
        if not isinstance(value, ast.Call):
            return self._provided(file, value, depth + 1) if value is not None else None
        provider = self._imported_name(file, value.func)
        if provider is None or provider[0] or provider[1] not in _PROVIDERS:
            return None
        given = value.args[0] if value.args else next((n.value for n in value.keywords if n.arg == "provides"), None)
        return self._type_named(file, given) if given is not None else None

    def _import(self, file: str, node: ast.Import | ast.ImportFrom) -> Origin | None:
        """OUT for a library; None for something of the source."""
        if isinstance(node, ast.ImportFrom):
            return None if node.level or (node.module or "").split(".")[0] in self.roots else OUT
        return None if any(a.name.split(".")[0] in self.roots for a in node.names) else OUT

    def _bindings(self, scope: ast.AST, name: str) -> Iterator[ast.AST]:
        """Statements of this scope that give `name` a value."""
        if isinstance(scope, _FUNCTIONS):
            given = scope.args
            for arg in (*given.posonlyargs, *given.args, *given.kwonlyargs, *filter(None, (given.vararg, given.kwarg))):
                if arg.arg == name:
                    yield arg
        queue = list(ast.iter_child_nodes(scope))
        while queue:
            node = queue.pop(0)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name == name:
                    yield node
                continue
            if isinstance(node, ast.Lambda):
                continue
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                if any((a.asname or a.name.split(".")[0]) == name for a in node.names):
                    yield node
                continue
            if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Store):
                yield node
            if isinstance(node, ast.ExceptHandler) and node.name == name or isinstance(node, ast.MatchAs) and node.name == name:
                yield node
            queue += ast.iter_child_nodes(node)

    def _bound(self, file: str, node: ast.Name) -> ast.AST | None:
        """What binds the name, when exactly one statement does; a tuple of several is returned as the first."""
        scope, first = self._parent(file, node), True
        while scope is not None:
            if isinstance(scope, (*_FUNCTIONS, ast.Module)) or isinstance(scope, ast.ClassDef) and first:
                found = list(self._bindings(scope, node.id))
                if found:
                    return found[0] if len(found) == 1 else ast.Pass()
                first = False
            scope = self._parent(file, scope)
        return None

    def _type_named(self, file: str, node: ast.expr) -> Origin | None:
        """What a class name written in the code stands for."""
        if (source := self._source_member(file, node)) is not None and isinstance(source[1], ast.ClassDef):
            return inside(source[1].name)
        if isinstance(node, ast.Attribute):
            root: ast.expr = node
            while isinstance(root, ast.Attribute):
                root = root.value
            found = self._type_named(file, root) if isinstance(root, ast.Name) else None
            return outside(node.attr) if found == OUT else inside(node.attr) if node.attr in self.classes.by_name else None
        if not isinstance(node, ast.Name):
            return None
        bound = self._bound(file, node)
        if bound is None:
            return OUT if hasattr(builtins, node.id) else None
        if isinstance(bound, (ast.Import, ast.ImportFrom)) and self._import(file, bound) == OUT:
            return outside(node.id)
        return inside(node.id) if node.id in self.classes.by_name else None

    def _typed(self, file: str, node: ast.expr | None) -> Origin | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                node = ast.parse(node.value, mode="eval").body
            except SyntaxError:
                return None
            if isinstance(node, ast.Name):
                return inside(node.id) if node.id in self.classes.by_name else None
            return None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            sides = [s for s in (node.left, node.right) if not (isinstance(s, ast.Constant) and s.value is None)]
            return self._typed(file, sides[0]) if len(sides) == 1 else None
        if isinstance(node, ast.Subscript):
            base = self._type_named(file, node.value)
            if isinstance(node.value, ast.Name) and node.value.id == "Optional":
                return self._typed(file, node.slice)
            return outside(base.outer, loose=True) if base == OUT else base
        if isinstance(node, ast.Name) and node.id in ("Any", "object", "Self", "type"):
            return None
        found = self._type_named(file, node) if node is not None else None
        return LOOSE if found == OUT and isinstance(node, ast.Name) and node.id in ("list", "dict", "set", "tuple") else found

    def _origin(self, file: str, node: ast.expr, depth: int, instance: Origin | None = None) -> Origin | None:
        if depth > DEPTH:
            return None
        if isinstance(node, _LITERALS):
            return OUT if isinstance(node, (ast.Constant, ast.JoinedStr)) else LOOSE
        if isinstance(node, ast.Await):
            return self._origin(file, node.value, depth + 1, instance)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mod, ast.Add)) and self._origin(file, node.left, depth + 1, instance) == OUT:
            return OUT
        if isinstance(node, ast.Name):
            return self._variable(file, node, depth, instance)
        if isinstance(node, ast.Attribute):
            if (source := self._source_member(file, node)) is not None:
                where, binding = source
                value = _written_value(self._parent(where, binding))
                if value is not None:
                    return self._origin(where, value, depth + 1)
            owner = self._origin(file, node.value, depth + 1, instance)
            if owner is None or not owner.names:
                return OUT if owner == OUT else None
            return self._attribute(owner, node.attr, depth)
        if isinstance(node, ast.Call):
            return self._result(file, node, depth, instance)
        return None

    def _instance_parameter(self, file: str, arg: ast.arg) -> Origin | None:
        function = self._parent(file, self._parent(file, arg))
        own = self._parent(file, function)
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)) or not isinstance(own, ast.ClassDef):
            return None
        if [*function.args.posonlyargs, *function.args.args][:1] != [arg]:
            return None
        static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in function.decorator_list)
        return inside(own.name) if not static else None

    def _variable(self, file: str, node: ast.Name, depth: int, instance: Origin | None) -> Origin | None:
        bound = self._bound(file, node)
        if bound is None:
            return OUT if hasattr(builtins, node.id) else None
        if isinstance(bound, (ast.Import, ast.ImportFrom)):
            return self._import(file, bound) or (inside(node.id) if node.id in self.classes.by_name else None)
        if isinstance(bound, ast.ClassDef):
            return inside(bound.name)
        if isinstance(bound, ast.arg):
            if bound.annotation is not None:
                return self._typed(file, bound.annotation)
            owner = self._instance_parameter(file, bound)
            return (instance or owner) if owner is not None else None
        holder = self._parent(file, bound)
        if isinstance(holder, ast.AnnAssign):
            return self._typed(file, holder.annotation)
        if isinstance(holder, ast.Assign) and holder.targets == [bound] or isinstance(holder, ast.NamedExpr):
            return self._origin(file, holder.value, depth + 1, instance)
        if isinstance(holder, ast.withitem) and holder.optional_vars is bound:
            found = self._origin(file, holder.context_expr, depth + 1, instance)
            return found if found == OUT else None
        return None

    def _lineage(self, name: str, seen: frozenset[str]) -> list[str] | None:
        """The source classes of a Python MRO, in order from the instance's class."""
        if name in seen or len(seen) > DEPTH:
            return None
        infos = self.classes.by_name.get(name, ())
        if not infos:
            return [name]
        if len(infos) != 1:
            return None
        parents = infos[0].supers
        sequences = [self._lineage(base, seen | {name}) for base in parents]
        if any(s is None for s in sequences):
            return None
        pending = [s for s in sequences if s] + [list(parents)]
        result = [name]
        while pending := [s for s in pending if s]:
            head = next((s[0] for s in pending if all(s[0] not in t[1:] for t in pending)), None)
            if head is None:
                return None
            result.append(head)
            pending = [s[1:] if s[0] == head else s for s in pending]
        return result

    def _attribute_declaration(
        self, owner: Origin, name: str,
    ) -> tuple[ClassInfo, ast.FunctionDef | ast.AsyncFunctionDef | None, list[ast.Assign | ast.AnnAssign]] | None:
        if len(owner.names) != 1:
            return None
        for base in self._lineage(next(iter(owner.names)), frozenset()) or ():
            for info in self.classes.by_name.get(base, ()):
                given: list[ast.Assign | ast.AnnAssign] = []
                for node in _class(info).body:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if node.name == name:
                            return info, node, []
                        pos = [*node.args.posonlyargs, *node.args.args]
                        if pos and self._instance_parameter(info.file, pos[0]) is not None:
                            given.extend(self._instance_assignments(node, pos[0].arg, name))
                    if isinstance(node, (ast.Assign, ast.AnnAssign)):
                        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
                            given.append(node)
                if given:
                    return info, None, given
        return None

    @staticmethod
    def _instance_assignments(
        method: ast.FunctionDef | ast.AsyncFunctionDef, parameter: str, name: str,
    ) -> Iterator[ast.Assign | ast.AnnAssign]:
        for node in _body(method.body):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(isinstance(t, ast.Attribute) and t.attr == name and isinstance(t.value, ast.Name)
                       and t.value.id == parameter for t in targets):
                    yield node

    def _attribute(self, owner: Origin, name: str, depth: int) -> Origin | None:
        if depth > DEPTH or (found := self._attribute_declaration(owner, name)) is None:
            return None
        info, method, given = found
        if method is not None:
            if not any(isinstance(d, ast.Name) and d.id == "property" or
                       self._imported_name(info.file, d) == (0, "builtins.property") for d in method.decorator_list):
                return None
            returns = {self._origin(info.file, n.value, depth + 1, owner) if n.value is not None else None
                       for n in _body(method.body) if isinstance(n, ast.Return)}
            if len(returns) == 1 and None not in returns:
                return returns.pop()
            return self._typed(info.file, method.returns) if returns <= {None} else None
        typed = [n for n in given if isinstance(n, ast.AnnAssign)]
        if typed:
            return self._typed(info.file, typed[0].annotation)
        if len(given) == 1 and given[0].value is not None:
            return self._origin(info.file, given[0].value, depth + 1, owner)
        return None

    def _result(self, file: str, call: ast.Call, depth: int, instance: Origin | None) -> Origin | None:
        f = call.func
        if (provided := self._provided(file, f, depth + 1)) is not None:
            return provided
        if (source := self._source_member(file, f)) is not None and isinstance(source[1], ast.ClassDef):
            return inside(source[1].name)
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
        if isinstance(f, ast.Name):
            bound = self._bound(file, f)
            if bound is None:
                return OUT if name in _PLAIN_TYPES else None
            if isinstance(bound, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return self._typed(file, bound.returns)
            made = self._type_named(file, f)
            if made is not None and made.names:
                return made
            owner = made
        elif isinstance(f, ast.Attribute):
            owner = self._origin(file, f.value, depth + 1, instance)
            if owner is not None and owner.names:
                for info in self.classes.family(owner.names):
                    for part in _class(info).body:
                        if isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef)) and part.name == name:
                            return self._typed(info.file, part.returns)
                return None
        else:
            return None
        if owner != OUT or name in _PASSING:
            return None
        handed = any(isinstance(n, ast.Name) and n.id in self.classes.by_name for a in call.args for n in ast.walk(a))
        return OUT if not handed else None

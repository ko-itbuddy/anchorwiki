"""Receivers of Python calls: imports, annotations and single assignments."""

from __future__ import annotations

import ast
import builtins
from collections.abc import Callable, Iterable, Iterator, Mapping

from kagkit.adapters.call_graph.receivers import (
    DEPTH, LOOSE, OUT, Classes, ClassInfo, Origin, Receivers, Verdict, inside, outside,
)
from kagkit.adapters.call_graph.sites import FileCode, Site

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_LITERALS = (ast.Constant, ast.JoinedStr, ast.List, ast.Dict, ast.Set, ast.Tuple, ast.ListComp, ast.DictComp, ast.SetComp)
# Library functions that give back (a part of) what they were given.
_PASSING = frozenset("copy deepcopy replace cast reduce partial wraps choice".split())
_PLAIN_TYPES = frozenset("str bytes int float bool bytearray open".split())


def _end(node: ast.expr) -> tuple[int, int]:
    """(last line, column after it)."""
    assert node.end_lineno is not None and node.end_col_offset is not None  # a parsed tree has both
    return node.end_lineno, node.end_col_offset


def _class(info: ClassInfo) -> ast.ClassDef:
    assert isinstance(info.node, ast.ClassDef)  # this reader lists nothing else as a class
    return info.node


class PythonReceivers(Receivers):
    def __init__(self, codes: Mapping[str, FileCode], tree: Callable[[str], ast.Module], files: Iterable[str]) -> None:
        super().__init__(codes, tree)
        self.roots = {part.removesuffix(".py") for name in files for part in name.split("/")}
        self._parents: dict[str, dict[ast.AST, ast.AST]] = {}

    def _collect(self, file: str, classes: Classes) -> None:
        def visit(node: ast.AST, names: tuple[str, ...]) -> None:
            for part in ast.iter_child_nodes(node):
                inner = names
                if isinstance(part, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    inner = (*names, part.name)
                if isinstance(part, ast.ClassDef):
                    supers = (b.value if isinstance(b, ast.Subscript) else b for b in part.bases)
                    classes.add(ClassInfo(file, ".".join(inner), part, tuple(
                        b.id if isinstance(b, ast.Name) else b.attr for b in supers if isinstance(b, (ast.Name, ast.Attribute)))))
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
                return None
        return self._origin(file, func.value, 0)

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

    def _origin(self, file: str, node: ast.expr, depth: int) -> Origin | None:
        if depth > DEPTH:
            return None
        if isinstance(node, _LITERALS):
            return OUT if isinstance(node, (ast.Constant, ast.JoinedStr)) else LOOSE
        if isinstance(node, ast.Await):
            return self._origin(file, node.value, depth + 1)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mod, ast.Add)) and self._origin(file, node.left, depth + 1) == OUT:
            return OUT
        if isinstance(node, ast.Name):
            return self._variable(file, node, depth)
        if isinstance(node, ast.Attribute):
            owner = self._origin(file, node.value, depth + 1)
            if owner is None or not owner.names:
                return OUT if owner == OUT else None
            return self._attribute(owner, node.attr, depth)
        if isinstance(node, ast.Call):
            return self._result(file, node, depth)
        return None

    def _own_class(self, file: str, node: ast.AST | None) -> ast.ClassDef | None:
        while node is not None and not isinstance(node, ast.ClassDef):
            node = self._parent(file, node)
        return node

    def _variable(self, file: str, node: ast.Name, depth: int) -> Origin | None:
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
            function = self._parent(file, self._parent(file, bound))
            own = self._parent(file, function) if function is not None else None
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)) or function.args.args[:1] != [bound]:
                return None
            static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in function.decorator_list)
            return inside(own.name) if isinstance(own, ast.ClassDef) and not static else None
        holder = self._parent(file, bound)
        if isinstance(holder, ast.AnnAssign):
            return self._typed(file, holder.annotation)
        if isinstance(holder, ast.Assign) and holder.targets == [bound] or isinstance(holder, ast.NamedExpr):
            return self._origin(file, holder.value, depth + 1)
        if isinstance(holder, ast.withitem) and holder.optional_vars is bound:
            found = self._origin(file, holder.context_expr, depth + 1)
            return found if found == OUT else None
        return None

    def _attribute(self, owner: Origin, name: str, depth: int) -> Origin | None:
        for info in self.classes.family(owner.names):
            given: list[ast.Assign | ast.AnnAssign] = []
            for node in ast.walk(_class(info)):
                if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                    continue
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    own = isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self" and t.attr == name
                    if own or isinstance(t, ast.Name) and t.id == name and self._parent(info.file, node) is info.node:
                        given.append(node)
            typed = [n for n in given if isinstance(n, ast.AnnAssign)]
            if typed:
                return self._typed(info.file, typed[0].annotation)
            if given:
                return self._origin(info.file, given[0].value, depth + 1) if len(given) == 1 and given[0].value is not None else None
        return None

    def _result(self, file: str, call: ast.Call, depth: int) -> Origin | None:
        f = call.func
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
            owner = self._origin(file, f.value, depth + 1)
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

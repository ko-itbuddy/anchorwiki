"""Python analyzer on the standard library `ast`: a call target is confirmed or left empty.

Confirmed targets are a name of the same file that is bound exactly once, `self.m()` /
`cls.m()` where the class itself defines `m`, and a function reached through an import
that has exactly one candidate file. Nothing is matched by name alone.
"""

from __future__ import annotations

import ast
import builtins
import warnings
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from typing import Protocol

from gungye_wiki.adapters.analyzer.python_signature import is_overload, python_signature
from gungye_wiki.domain.code_facts import FileFacts, RefFact, SymbolFact
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.now_reading import one_by_one

_BUILTIN_NAMES = frozenset(dir(builtins))
_PARAM = ("param",)
_OTHER = ("other",)
Binding = tuple[str | int, ...]
Target = tuple[str, str]


@dataclass(eq=False)
class _Scope:
    kind: str  # module | class | function
    qualname: str = ""
    parent: _Scope | None = None
    self_name: str = ""  # first parameter of a method that receives the instance or class
    bindings: dict[str, set[Binding]] = field(default_factory=dict)
    global_names: set[str] = field(default_factory=set)
    nonlocal_names: set[str] = field(default_factory=set)
    patched: set[str] = field(default_factory=set)  # class: attributes assigned through self/cls

    def bind(self, name: str, binding: Binding = _OTHER) -> None:
        self.bindings.setdefault(name, set()).add(binding)


class _Module(ast.NodeVisitor):
    """Scopes, definitions, calls and imports of one parsed file."""

    def __init__(self, tree: ast.Module, lines: list[str]) -> None:
        self.lines = lines
        self.doc = (ast.get_docstring(tree) or "").strip().split("\n")[0].strip()
        self.root = _Scope("module")
        self.scope = self.root
        self.scopes = [self.root]
        self.symbols: list[SymbolFact] = []
        self.calls: list[tuple[_Scope, ast.Call]] = []
        self.imports: list[tuple[_Scope, ast.Import | ast.ImportFrom]] = []
        self.imported: set[str] = set()  # dotted names of `import a.b` statements
        self.visit(tree)
        self._apply_declarations()

    def _apply_declarations(self) -> None:
        """Move `global` bindings to the module and record `nonlocal` rebinding outside."""
        for scope in self.scopes[1:]:
            for name in scope.global_names:
                for binding in scope.bindings.pop(name, set()):
                    self.root.bind(name, binding)
            for name in scope.nonlocal_names:
                if name not in scope.bindings:
                    continue
                outer = scope.parent
                while outer is not None and (outer.kind != "function" or name not in outer.bindings):
                    outer = outer.parent
                if outer is not None:
                    outer.bind(name)
                scope.bind(name)

    def _doc(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> str:
        doc = (ast.get_docstring(node) or "").strip()
        if doc:
            return doc.splitlines()[0].strip()
        above = self.lines[node.body[0].lineno - 2].strip()
        return above.lstrip("# ").strip() if above.startswith("#") else ""

    def _definition(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, kind: str) -> _Scope:
        outer = self.scope
        qualname = f"{outer.qualname}.{node.name}" if outer.qualname else node.name
        outer.bind(node.name, ("def", qualname, kind))
        end = node.end_lineno or node.lineno
        header_end = max(node.lineno, node.body[0].lineno - 1)
        self.symbols.append(SymbolFact(kind, qualname, node.lineno, end, self._doc(node), header_end,
                                       python_signature(node), is_overload(node)))
        inner = _Scope("class" if kind == "class" else "function", qualname, outer)
        self.scopes.append(inner)
        return inner

    def _body(self, scope: _Scope, body: list[ast.stmt]) -> None:
        outer, self.scope = self.scope, scope
        for statement in body:
            self.visit(statement)
        self.scope = outer

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for expression in [*node.decorator_list, node.args, node.returns]:
            if expression is not None:
                self._outside(expression)
        inner = self._definition(node, "function")
        arguments = node.args
        positional = [*arguments.posonlyargs, *arguments.args]
        for arg in [*positional, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg]:
            if arg is not None:
                inner.bind(arg.arg, _PARAM)
        static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in node.decorator_list)
        if inner.parent is not None and inner.parent.kind == "class" and positional and not static:
            inner.self_name = positional[0].arg
        self._body(inner, node.body)

    def _outside(self, node: ast.AST) -> None:
        """Defaults, annotations and decorators belong to the enclosing scope."""
        if isinstance(node, ast.arguments):
            every = [*node.posonlyargs, *node.args, *node.kwonlyargs, node.vararg, node.kwarg]
            annotations = [a.annotation for a in every if a is not None]
            for expression in [*node.defaults, *node.kw_defaults, *annotations]:
                if expression is not None:
                    self.visit(expression)
        else:
            self.visit(node)

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for expression in [*node.decorator_list, *node.bases, *node.keywords]:
            self.visit(expression)
        self._body(self._definition(node, "class"), node.body)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        # Its parameters are counted in the enclosing scope: this only ever confirms less.
        for arg in ast.walk(node.args):
            if isinstance(arg, ast.arg):
                self.scope.bind(arg.arg)
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if not isinstance(node.ctx, ast.Load):
            self.scope.bind(node.id)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if not isinstance(node.ctx, ast.Load) and isinstance(node.value, ast.Name):
            method = _method_receiving(self.scope, node.value.id)
            if method is not None and method.parent is not None:
                method.parent.patched.add(node.attr)
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global) -> None:
        self.scope.global_names.update(node.names)

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        self.scope.nonlocal_names.update(node.names)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self.scope.bind(node.name)
        self.generic_visit(node)

    def visit_MatchAs(self, node: ast.MatchAs) -> None:
        if node.name:
            self.scope.bind(node.name)
        self.generic_visit(node)

    def visit_MatchStar(self, node: ast.MatchStar) -> None:
        if node.name:
            self.scope.bind(node.name)

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:
        if node.rest:
            self.scope.bind(node.rest)
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        self.imports.append((self.scope, node))
        for alias in node.names:
            self.imported.add(alias.name)
            top = alias.name.split(".")[0]
            self.scope.bind(alias.asname or top, ("module", 0, alias.name if alias.asname else top))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module == "__future__":
            return
        self.imports.append((self.scope, node))
        for alias in node.names:
            if alias.name == "*":
                # It may overwrite any name bound so far.
                for name in list(self.scope.bindings):
                    self.scope.bind(name)
            else:
                binding = ("member", node.level, node.module or "", alias.name)
                self.scope.bind(alias.asname or alias.name, binding)

    def visit_Call(self, node: ast.Call) -> None:
        self.calls.append((self.scope, node))
        self.generic_visit(node)


def _method_receiving(scope: _Scope | None, name: str) -> _Scope | None:
    """The enclosing method whose own, never rebound, first parameter is `name`."""
    while scope is not None and scope.kind == "function":
        if name in scope.bindings:
            return scope if scope.self_name == name and scope.bindings[name] == {_PARAM} else None
        scope = scope.parent
    return None


def _lookup(scope: _Scope, name: str) -> set[Binding] | None:
    current: _Scope | None = scope
    while current is not None:
        if name in current.global_names and current.parent is not None:
            current = current.parent
            while current.parent is not None:
                current = current.parent
        # A class body's names are not visible inside its methods.
        if (current.kind != "class" or current is scope) and name in current.bindings:
            return current.bindings[name]
        current = current.parent
    return None


def _attribute_chain(node: ast.expr) -> list[str]:
    names: list[str] = []
    while isinstance(node, ast.Attribute):
        names.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return []
    return [node.id, *reversed(names)]


def _directory(path: str) -> str:
    return path.rpartition("/")[0]


class Files(Protocol):
    """What the analyzer asks of the files of a source; a `VersionControl` has it."""

    def list_files(self, src: Source, sha: str) -> list[str]: ...

    def show(self, src: Source, sha: str, rel_path: str) -> str: ...


class _Source:
    """One `analyze` call: the source's file list, import roots and parsed modules."""

    def __init__(self, vcs: Files, src: Source, sha: str) -> None:
        self.vcs, self.src, self.sha = vcs, src, sha
        self.files = frozenset(vcs.list_files(src, sha))
        self.folder = src.location.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        configured = src.settings.get("import_roots") or []
        if isinstance(configured, str):
            configured = [configured]
        self.import_roots = [str(r).strip().removeprefix("./").strip("/") for r in configured]
        self.parsed: dict[str, _Module | str] = {}

    def module(self, path: str) -> _Module | str:
        """The parsed file, or why it could not be parsed."""
        if path not in self.parsed:
            try:
                text = self.vcs.show(self.src, self.sha, path).replace("\r\n", "\n")
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", SyntaxWarning)
                    tree = ast.parse(text)
                self.parsed[path] = _Module(tree, text.split("\n"))
            except (OSError, SyntaxError, ValueError, RecursionError) as exc:
                self.parsed[path] = f"{type(exc).__name__}: {exc}"
        return self.parsed[path]

    def _package_root(self, path: str) -> str:
        directory = _directory(path)
        while directory and f"{directory}/__init__.py" in self.files:
            directory = _directory(directory)
        return directory

    def _stems(self, importer: str, level: int, dotted: str) -> list[str]:
        """The paths, without an ending, that module `dotted` can have from `importer`."""
        if level:
            base = importer.split("/")[:-1]
            if level - 1 > len(base):
                return []
            bases = ["/".join(base[: len(base) - (level - 1)])]
        else:
            bases = ["", self._package_root(importer), *self.import_roots]
        stems = ["/".join(p for p in [base_path, *dotted.split(".")] if p) for base_path in bases]
        # A registration may start inside the package. Keep both interpretations so
        # that two different files with the same import name stay ambiguous.
        first, _, rest = dotted.partition(".")
        if not level and first and first == self.folder:
            stems.append(rest.replace(".", "/"))
        return stems

    def resolve(self, importer: str, level: int, dotted: str) -> str | None:
        """The one file that module `dotted` can mean from `importer`, else None."""
        found: set[str] = set()
        for stem in self._stems(importer, level, dotted):
            candidates = [f"{stem}.py", f"{stem}/__init__.py"] if dotted and stem else [f"{stem}/__init__.py".lstrip("/")]
            found.update(c for c in candidates if c in self.files)
        return found.pop() if len(found) == 1 else None

    def definition(self, path: str, name: str) -> Target | None:
        """`name` when the file binds it exactly once, to its own top-level def or class."""
        module = self.module(path)
        if isinstance(module, str):
            return None
        bindings = module.root.bindings.get(name, set())
        if len(bindings) == 1 and next(iter(bindings))[0] == "def":
            return (path, name)
        return None

    def member(self, importer: str, level: int, module: str, name: str) -> tuple[Target | None, str]:
        """What `from module import name` binds: (definition, "") or (None, submodule)."""
        dotted = f"{module}.{name}" if module else name
        submodule = self.resolve(importer, level, dotted)
        package = self.resolve(importer, level, module)
        if package is not None:
            parsed = self.module(package)
            if submodule is None:
                return self.definition(package, name), ""
            if isinstance(parsed, str) or name in parsed.root.bindings:
                return None, ""
        return None, dotted if submodule is not None else ""

    def call_target(self, path: str, module: _Module, scope: _Scope, func: ast.expr) -> tuple[Target | None, str] | None:
        """(target, reason) of a call; None for a builtin, which is no reference at all."""
        if isinstance(func, ast.Name):
            bindings = _lookup(scope, func.id)
            if bindings is None:
                return None if func.id in _BUILTIN_NAMES else (None, "unbound name")
            if len(bindings) != 1:
                return None, "name is shadowed or rebound"
            binding = next(iter(bindings))
            if binding[0] == "def":
                return (path, str(binding[1])), ""
            if binding[0] == "member":
                target, _ = self.member(path, int(binding[1]), str(binding[2]), str(binding[3]))
                return target, "" if target else "import not confirmed"
            return None, "name is not a definition or import"
        chain = _attribute_chain(func)
        if not chain:
            return None, "receiver is an expression"
        root, *middle, last = chain
        method = _method_receiving(scope, root)
        if method is not None and method.parent is not None:
            owner = method.parent
            bindings = owner.bindings.get(last, set())
            if not middle and len(bindings) == 1 and last not in owner.patched:
                binding = next(iter(bindings))
                if binding[0] == "def" and binding[2] == "function":
                    return (path, str(binding[1])), ""
            return None, "not defined directly in the class"
        bindings = _lookup(scope, root) or set()
        if len(bindings) != 1:
            return None, "unknown receiver"
        binding = next(iter(bindings))
        if binding[0] == "module":
            level, dotted = int(binding[1]), ".".join([str(binding[2]), *middle])
            if middle and not any(f"{name}.".startswith(f"{dotted}.") for name in module.imported):
                return None, "submodule is not imported"
        elif binding[0] == "member" and not middle:
            level = int(binding[1])
            _, dotted = self.member(path, level, str(binding[2]), str(binding[3]))
            if not dotted:
                return None, "unknown receiver"
        else:
            return None, "unknown receiver"
        file = self.resolve(path, level, dotted)
        target = self.definition(file, last) if file else None
        return target, "" if target else "import not confirmed"

    def import_targets(self, path: str, node: ast.Import | ast.ImportFrom) -> Iterator[str | None]:
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield self.resolve(path, 0, alias.name)
            return
        module = node.module or ""
        for alias in node.names:
            dotted = f"{module}.{alias.name}" if module else alias.name
            submodule = None if alias.name == "*" else self.resolve(path, node.level, dotted)
            yield submodule or self.resolve(path, node.level, module)

    def imports_below(self, path: str, folders: Collection[str]) -> Iterator[tuple[int, str]]:
        """(line, folder) of each import statement that names a module below one of `folders`."""
        module = self.module(path)
        for _, node in () if isinstance(module, str) else module.imports:
            level, start = (node.level, [node.module] if node.module else []) if isinstance(node, ast.ImportFrom) else (0, [])
            stems = [s for a in node.names for s in self._stems(path, level, ".".join([*start, a.name]))]
            yield from ((node.lineno, f) for f in folders if any(f"{s}/".startswith(f"{f}/") for s in stems))

    def facts(self, path: str) -> FileFacts:
        module = self.module(path)
        if isinstance(module, str):
            return FileFacts(path, error=module)
        found: list[tuple[int, int, RefFact]] = []
        for scope, node in module.imports:
            end = node.end_lineno or node.lineno
            resolved_files: set[str] = set()
            for file in self.import_targets(path, node):
                if file is not None:
                    if file in resolved_files:
                        continue
                    resolved_files.add(file)
                target = (file, "") if file else None
                reason = "" if file else "no single file in this source"
                ref = RefFact("imports", scope.qualname, target, node.lineno, end, reason)
                found.append((node.lineno, node.col_offset, ref))
        for scope, call in module.calls:
            resolved = self.call_target(path, module, scope, call.func)
            if resolved is None:
                continue
            end = call.end_lineno or call.lineno
            ref = RefFact("calls", scope.qualname, resolved[0], call.lineno, end, resolved[1])
            found.append((call.lineno, call.col_offset, ref))
        found.sort(key=lambda item: item[:2])
        return FileFacts(
            path,
            tuple(module.symbols),
            tuple(item[2] for item in found),
            doc=module.doc,
            line_count=len(module.lines),
        )


class PythonAstAnalyzer:
    name = "python_ast"
    version = "3"

    def __init__(self, vcs: Files) -> None:
        self.vcs = vcs

    def analyze(self, src: Source, sha: str, files: list[str]) -> list[FileFacts]:
        source = _Source(self.vcs, src, sha)
        return [source.facts(path) for path in one_by_one(files, src.name)]

    def imports_below(self, src: Source, sha: str, files: list[str], folders: Collection[str]) -> Iterator[tuple[str, int, str]]:
        source = _Source(self.vcs, src, sha)
        return ((path, line, folder) for path in files for line, folder in source.imports_below(path, folders))

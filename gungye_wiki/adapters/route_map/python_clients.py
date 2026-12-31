"""HTTP calls of a Python service to other services: `requests` and `httpx`."""

from __future__ import annotations

import ast
import io
import tokenize
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field

from gungye_wiki.adapters.route_map.backend import VERBS, Spot, finished, holes, joined, with_server
from gungye_wiki.adapters.route_map.ts_values import OPAQUE, Value, lit
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.route_map import Call, Gap, MapConfig, Unread
from gungye_wiki.domain.signs import is_word
from gungye_wiki.ports.lsp import LanguageServer, Servers
from gungye_wiki.ports.route_map import ReadResult

READS = {"python": ("requests", "httpx")}  # the libraries it reads, as adapters/libraries/known.toml names them

_LIBRARIES = ("requests", "httpx")
_CLIENTS = {"requests.Session": False, "requests.session": False, "httpx.Client": True, "httpx.AsyncClient": True}
_SETTING_ENDS = ("url", "uri", "host", "base")  # of a name that stands for an address
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_SCOPES = (*_FUNCTIONS, ast.ClassDef, ast.Module)
_MANY = object()  # bound in a way that is not one plain value
_DEPTH = 20


def code_lines(source: str) -> Iterator[list[str]]:
    """The names, numbers and signs of each statement of Python code, without comments and strings; as far as it can be read."""
    line: list[str] = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type in (tokenize.NAME, tokenize.NUMBER, tokenize.OP):
                line.append(token.string)
            elif token.type == tokenize.NEWLINE:
                yield line
                line = []
    except (tokenize.TokenError, SyntaxError):
        pass
    yield line


@dataclass
class _Scope:
    node: ast.AST
    parent: _Scope | None
    names: dict[str, list[object]] = field(default_factory=dict)  # name -> what is bound to it
    outside: set[str] = field(default_factory=set)  # `global` and `nonlocal` names

    def bind(self, name: str, value: object) -> None:
        self.names.setdefault(name, []).append(value)


@dataclass(frozen=True)
class _Import:
    module: str  # with the dots of a relative import
    name: str = ""


@dataclass(frozen=True)
class _Param:
    name: str
    node: ast.arg


class _Module:
    """Scopes of one file: what every name is bound to, and which scope a node is in."""

    def __init__(self, tree: ast.Module) -> None:
        self.tree = tree
        self.scope_of: dict[ast.AST, _Scope] = {}
        self.fields: dict[ast.ClassDef, dict[str, list[object]]] = {}
        self._visit(tree, _Scope(tree, None))

    def _visit(self, node: ast.AST, scope: _Scope) -> None:
        self.scope_of[node] = scope
        part: ast.AST
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope.bind(node.name, node)
        if isinstance(node, _SCOPES) and node is not scope.node:
            inner = _Scope(node, scope)
            if isinstance(node, _FUNCTIONS):
                every = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs, node.args.vararg, node.args.kwarg]
                for one in every:
                    if one is not None:
                        inner.bind(one.arg, _Param(one.arg, one))
                        if one.annotation is not None:
                            self._visit(one.annotation, scope)
                for part in [*node.args.defaults, *[d for d in node.args.kw_defaults if d is not None]]:
                    self._visit(part, scope)
                if (result := getattr(node, "returns", None)) is not None:
                    self._visit(result, scope)
            body = node.body if isinstance(node.body, list) else [node.body]
            for part in [*getattr(node, "decorator_list", []), *getattr(node, "bases", []),
                         *[k.value for k in getattr(node, "keywords", [])]]:
                self._visit(part, scope)
            for part in body:
                self._visit(part, inner)
            return
        self._bind(node, scope)
        for part in ast.iter_child_nodes(node):
            self._visit(part, scope)

    def _bind(self, node: ast.AST, scope: _Scope) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                scope.bind(alias.asname or top, _Import(alias.name if alias.asname else top))
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                scope.bind(alias.asname or alias.name, _Import("." * node.level + (node.module or ""), alias.name))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if node.value is not None:
                    self._target(target, node.value, scope)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars is not None:
                    self._target(item.optional_vars, item.context_expr, scope)
        elif isinstance(node, ast.NamedExpr):
            self._target(node.target, node.value, scope)
        elif isinstance(node, (ast.AugAssign, ast.For, ast.AsyncFor, ast.comprehension)):
            self._target(node.target, _MANY, scope)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            scope.bind(node.name, _MANY)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            scope.outside.update(node.names)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            scope.bind(node.name, _MANY)

    def _target(self, target: ast.AST, value: object, scope: _Scope) -> None:
        if isinstance(target, ast.Name):
            where = scope
            if target.id in scope.outside:
                while where.parent is not None:
                    where = where.parent
            where.bind(target.id, value)
        elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self":
            if (cls := self.class_of(scope)) is not None:
                self.fields.setdefault(cls, {}).setdefault(target.attr, []).append(value)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for part in target.elts:
                self._target(part, _MANY, scope)
        elif isinstance(target, ast.Starred):
            self._target(target.value, _MANY, scope)

    @staticmethod
    def class_of(scope: _Scope | None) -> ast.ClassDef | None:
        while scope is not None:
            if isinstance(scope.node, ast.ClassDef):
                return scope.node
            scope = scope.parent
        return None

    def look(self, name: str, node: ast.AST) -> list[object]:
        """Everything bound to a name where `node` stands."""
        scope: _Scope | None = self.scope_of[node]
        first = True
        while scope is not None:
            if (first or not isinstance(scope.node, ast.ClassDef)) and name in scope.names and name not in scope.outside:
                return scope.names[name]
            first = False
            scope = scope.parent
        return []


class _Source:
    def __init__(self, server: LanguageServer | None) -> None:
        self._server = server
        self.modules: dict[str, _Module] = {}

    def file_of(self, importer: str, module: str) -> str | None:
        """The one file of this source that a module name can mean."""
        dots = len(module) - len(module.lstrip("."))
        parts = [p for p in module[dots:].split(".") if p]
        if dots:
            base = importer.split("/")[:-1]
            if dots - 1 > len(base):
                return None
            stems = ["/".join([*base[: len(base) - dots + 1], *parts])]
        else:
            stems = ["/".join(parts), "/".join(["src", *parts])]
        found = {c for s in stems for c in (f"{s}.py", f"{s}/__init__.py") if c in self.modules}
        return found.pop() if len(found) == 1 else None

    def dotted(self, file: str, node: ast.AST) -> str:
        """`httpx.Client` for an expression that names something of an imported module."""
        if isinstance(node, ast.Name):
            found = self.modules[file].look(node.id, node)
            if len(found) == 1 and isinstance(found[0], _Import):
                one = found[0]
                return f"{one.module}.{one.name}" if one.name else one.module
            return ""
        if isinstance(node, ast.Attribute) and (front := self.dotted(file, node.value)):
            return f"{front}.{node.attr}"
        return ""

    def bound(self, file: str, node: ast.AST) -> list[object]:
        """What a name or `self.name` stands for; one item when that is certain."""
        module = self.modules[file]
        if isinstance(node, ast.Name):
            return module.look(node.id, node)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self":
            cls = module.class_of(module.scope_of[node])
            if cls is not None:
                given = list(module.fields.get(cls, {}).get(node.attr, []))
                own = next((s for s in module.scope_of.values() if s.node is cls), None)
                return given + (own.names.get(node.attr, []) if own is not None else [])
        return []

    def inherited(self, file: str, node: ast.AST) -> tuple[str, ast.expr] | None:
        """What the parent class gives a `self.name` that this class never sets."""
        if self._server is None or not isinstance(node, ast.Attribute):
            return None
        size = len(node.attr.encode("utf-8"))
        places = self._server.definition(file, (node.end_lineno or 1) - 1, (node.end_col_offset or 0) - size)
        if len(places) != 1 or places[0].file not in self.modules:
            return None
        where, line = places[0].file, places[0].row + 1
        module = self.modules[where]
        for cls in {id(c): c for c in map(module.class_of, module.scope_of.values()) if c is not None}.values():
            own = next((s for s in module.scope_of.values() if s.node is cls), None)
            given = [*module.fields.get(cls, {}).get(node.attr, []), *(own.names.get(node.attr, []) if own else [])]
            if any(isinstance(g, ast.AST) and getattr(g, "lineno", None) == line for g in given):
                return (where, given[0]) if len(given) == 1 and isinstance(given[0], ast.expr) else None
        return None

    # ---- values ------------------------------------------------------------

    def value(self, file: str, node: ast.AST, depth: int = 0) -> Value:
        if depth > _DEPTH:
            return OPAQUE
        again = depth + 1
        if isinstance(node, ast.Constant):
            return lit(str(node.value)) if isinstance(node.value, (str, int)) else OPAQUE
        if isinstance(node, ast.JoinedStr):
            found: Value = ()
            for part in node.values:
                found += self.value(file, part.value if isinstance(part, ast.FormattedValue) else part, again)
            return found
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return self.value(file, node.left, again) + self.value(file, node.right, again)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant):
            given = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
            return self._filled(file, str(node.left.value).replace("%d", "%s").split("%s"), given, again)
        if (setting := self._setting(file, node)) is not None:
            return setting
        if isinstance(node, ast.Call):
            return self._called(file, node, again)
        if isinstance(node, (ast.Name, ast.Attribute)):
            return self._held(file, node, again)
        return OPAQUE

    def _filled(self, file: str, parts: list[str], given: list[ast.expr], depth: int) -> Value:
        if len(parts) != len(given) + 1 or any("%" in p for p in parts):
            return OPAQUE
        found = lit(parts[0])
        for one, after in zip(given, parts[1:]):
            found += self.value(file, one, depth) + lit(after)
        return found

    def _setting(self, file: str, node: ast.AST) -> Value | None:
        """`os.environ["KEY"]`, `os.environ.get("KEY")` and `os.getenv("KEY")`."""
        key: ast.AST | None = None
        if isinstance(node, ast.Subscript) and self.dotted(file, node.value) == "os.environ":
            key = node.slice
        elif isinstance(node, ast.Call) and self.dotted(file, node.func) in ("os.getenv", "os.environ.get") and node.args:
            key = node.args[0]
        if key is None:
            return None
        return (("name", key.value),) if isinstance(key, ast.Constant) and isinstance(key.value, str) else OPAQUE

    def _called(self, file: str, node: ast.Call, depth: int) -> Value:
        name = self.dotted(file, node.func)
        if name == "urllib.parse.urljoin" and len(node.args) == 2:
            return joined(self.value(file, node.args[0], depth), self.value(file, node.args[1], depth))
        if name in ("urllib.parse.quote", "urllib.parse.quote_plus"):
            return (("value", "quoted"),)
        if isinstance(node.func, ast.Name) and node.func.id == "str" and len(node.args) == 1:
            return self.value(file, node.args[0], depth)
        if name == "httpx.URL" and len(node.args) == 1:
            return self.value(file, node.args[0], depth)
        if isinstance(node.func, ast.Attribute):
            inner = node.func.value
            if node.func.attr == "rstrip" and len(node.args) == 1 and isinstance(node.args[0], ast.Constant) \
                    and node.args[0].value == "/":
                return self.value(file, inner, depth)
            if node.func.attr == "format" and isinstance(inner, ast.Constant) and isinstance(inner.value, str):
                return self._format(file, inner.value, node, depth)
        return OPAQUE

    def _format(self, file: str, pattern: str, node: ast.Call, depth: int) -> Value:
        named = {k.arg: k.value for k in node.keywords if k.arg}
        found: Value = ()
        end = at = 0
        for start, after, key in holes(pattern):
            if key and not is_word(key):
                return OPAQUE
            if key and not key.isdigit():
                given = named.get(key)
            else:
                index = int(key) if key else at
                given = node.args[index] if index < len(node.args) else None
                at += 1
            if given is None:
                return OPAQUE
            found += lit(pattern[end:start]) + self.value(file, given, depth)
            end = after
        rest = pattern[end:]
        return OPAQUE if "{" in rest or "}" in rest else found + lit(rest)

    def _held(self, file: str, node: ast.Name | ast.Attribute, depth: int) -> Value:
        bound = self.bound(file, node)
        shown = ast.unparse(node)
        if not bound and shown.startswith("self.") and (more := self.inherited(file, node)) is not None:
            return self.value(*more, depth)
        if len(bound) > 1:
            return (("value", shown),)
        if bound and isinstance(bound[0], ast.expr):
            return self.value(file, bound[0], depth)
        if bound and not isinstance(bound[0], _Import):
            return (("value", shown),)
        if not (name := self.dotted(file, node)):
            return (("value", shown),)
        # A name of another module: its value when that file is here, else the setting it names.
        module, _, last = name.rpartition(".")
        for front, attribute in ((module, last), (module.rpartition(".")[0], module.rpartition(".")[2])):
            where = self.file_of(file, front) if front else None
            if where is None:
                continue
            given = self.modules[where].look(attribute, self.modules[where].tree)
            if attribute != last:
                break  # an attribute of an object made there
            if len(given) == 1 and isinstance(given[0], ast.expr):
                return self.value(where, given[0], depth)
            return OPAQUE
        names_address = last.isupper() and last[0] != "_" or last.endswith(_SETTING_ENDS)
        return (("name", name.lstrip(".")),) if names_address else (("value", shown),)

    # ---- clients -----------------------------------------------------------

    def client(self, file: str, node: ast.AST, depth: int = 0) -> tuple[bool, Value | None]:
        """(it is a client of a known library, its base URL)."""
        if depth > _DEPTH:
            return False, None
        if isinstance(node, ast.Await):
            node = node.value
        if isinstance(node, ast.Call):
            name = self.dotted(file, node.func)
            if name not in _CLIENTS:
                return False, None
            base = next((k.value for k in node.keywords if k.arg == "base_url"), None)
            if any(k.arg is None for k in node.keywords):
                return True, OPAQUE
            return True, self.value(file, base) if base is not None and _CLIENTS[name] else None
        if isinstance(node, (ast.Name, ast.Attribute)):
            bound = self.bound(file, node)
            if not bound and (more := self.inherited(file, node)) is not None:
                return self.client(*more, depth + 1)
            if len(bound) != 1:
                known = [b for b in bound if isinstance(b, ast.expr) and self.client(file, b, depth + 1)[0]]
                return bool(known), OPAQUE
            if isinstance(bound[0], _Param):
                kind = bound[0].node.annotation
                return kind is not None and self.dotted(file, kind) in _CLIENTS, OPAQUE
            if isinstance(bound[0], ast.expr):
                return self.client(file, bound[0], depth + 1)
        return False, None


def parse_modules(repo: str, files: dict[str, str], source: _Source, result: ReadResult) -> None:
    """Every file as a module of `source`; one that cannot be parsed is told as unread."""
    for name, content in one_by_one(sorted(files.items())):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                source.modules[name] = _Module(ast.parse(content))
        except (SyntaxError, ValueError, RecursionError):
            result.unread.append(Unread(repo, name, "parse_error: syntax error"))


class PythonClientReader:
    name = "python-clients"
    version = "1"
    side = "call"
    servers: tuple[str, ...] = ("python",)

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers

    def language(self, rel_path: str) -> str | None:
        return "python" if rel_path.endswith(".py") else None

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(
            line[at] in _LIBRARIES and line[at + 1] == "." and line[at + 2] in (*VERBS, "request") and line[at + 3] == "("
            for source in files.values() if any(name in source for name in _LIBRARIES)
            for line in code_lines(source) for at in range(len(line) - 3))

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        return with_server(self._servers, repo, "python", files, lambda server: self._read(repo, files, server))

    @staticmethod
    def _read(repo: str, files: dict[str, str], server: LanguageServer | None) -> ReadResult:
        result = ReadResult()
        source = _Source(server)
        parse_modules(repo, files, source, result)
        for name, module in source.modules.items():
            if not any(isinstance(b, _Import) and b.module.split(".")[0] in _LIBRARIES
                       for s in {id(x): x for x in module.scope_of.values()}.values() for v in s.names.values() for b in v):
                continue
            for spot, call in _calls(repo, name, module.tree):
                item = _request(source, name, spot, call)
                if item is not None:
                    result.request(item)
        return result


def _calls(repo: str, file: str, tree: ast.Module) -> Iterator[tuple[Spot, ast.Call]]:
    stack: list[tuple[ast.AST, tuple[str, ...], tuple[int, int]]] = [(tree, (), (0, 0))]
    while stack:
        node, names, where = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names, where = (*names, node.name), (node.lineno, node.end_lineno or node.lineno)
        elif isinstance(node, ast.ClassDef):
            names = (*names, node.name)
        elif isinstance(node, ast.Call):
            shown = ".".join(names) if where != (0, 0) else ""
            spot = Spot(repo, file, node.lineno, node.end_lineno or node.lineno, shown, where, column=node.col_offset)
            yield spot, node
        stack += [(part, names, where) for part in reversed(list(ast.iter_child_nodes(node)))]


def _request(source: _Source, file: str, spot: Spot, call: ast.Call) -> Call | Gap | None:
    function = call.func
    if not isinstance(function, (ast.Attribute, ast.Name)):
        return None
    name = function.attr if isinstance(function, ast.Attribute) else ""
    base: Value | None = None
    module, _, last = source.dotted(file, function).rpartition(".")
    if module in _LIBRARIES and last in (*VERBS, "request", "stream"):
        name = last
    elif name in (*VERBS, "request", "stream") and isinstance(function, ast.Attribute):
        known, base = source.client(file, function.value)
        if not known:
            return None
    else:
        return None
    given = {k.arg: k.value for k in call.keywords if k.arg}
    rest = list(call.args)
    verb = name.upper()
    if name in ("request", "stream"):
        method = rest.pop(0) if rest else given.get("method")
        text = source.value(file, method) if method is not None else OPAQUE
        verb = text[0][1].upper() if len(text) == 1 and text[0][0] == "lit" else ""
    address = rest[0] if rest else given.get("url")
    if address is None or isinstance(address, ast.Starred):
        return finished(spot, verb, OPAQUE)
    url = source.value(file, address)
    if base is not None and base != OPAQUE and url and url[0][0] == "lit" and "//" not in url[0][1] \
            and not url[0][1].startswith("/"):
        url = (("lit", "/" + url[0][1]), *url[1:])  # httpx puts one slash between base and path
    return finished(spot, verb, url, base)

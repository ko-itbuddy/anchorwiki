"""HTTP calls in TypeScript and JavaScript, including Vue single-file components.

Read: `fetch`, axios and its instances, superagent, Angular `HttpClient` (with a
URL-prefixing interceptor) and wrappers around them defined in the same repository.
A wrapper is a function whose parameter shapes the request URL or verb; its callers
are reported instead of its body.

With a language server, every question "what does this name stand for" goes to the server
first; the scopes and imports read here answer only where the server has no answer. The
syntax tree gives what a server does not: literals, call arguments and line ranges.
"""

from __future__ import annotations

import posixpath
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, field, replace

from gungye_wiki.adapters.route_map.react import names_around, wrapped
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, grammar_version, line, lines, named, recover_ts, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_browser import asked, form_requests, is_xhr, may_ask
from gungye_wiki.adapters.route_map.ts_values import (
    OPAQUE,
    Interceptor,
    Unreadable,
    Value,
    assemble,
    environment_base,
    clean_base,
    is_baseish,
    lit,
    literal_text,
    mentions,
    passes_through,
    settle,
)
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.route_map import Call, Gap, Lines, MapConfig, Unread
from gungye_wiki.domain.signs import is_word
from gungye_wiki.domain.whole_html import WholeHtml
from gungye_wiki.ports.lsp import LanguageServer, Place, ServerFailed, Servers
from gungye_wiki.ports.route_map import ReadResult

READS = {"npm": ("axios", "superagent", "@angular/common/http")}  # the libraries it reads, as adapters/libraries/known.toml names them

_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".vue")
_VERBS = ("get", "post", "put", "patch", "delete", "del", "head", "options")
_FUNCTIONS = ("function_declaration", "generator_function_declaration", "arrow_function",
              "function_expression", "method_definition", "generator_function")
_CLASSES = ("class_declaration", "class", "abstract_class_declaration")
_SCOPES = ("program", "statement_block")
_ENV_OBJECTS = ("env", "environment", "config", "settings")  # how the name of such an object ends
_HTTPISH = ("fetch", "request", "http", "api")
_SERVED = (".js", ".jsx", ".cjs", ".cjsx", ".mjs", ".mjsx")  # endings an import writes for a file of another one
_DEPTH = 40
_LIBRARIES = {
    "axios::AxiosInstance": "axios",
    "axios::AxiosStatic": "axios",
    "@angular/common/http::HttpClient": "angular",
}
_ASSETS = (".css", ".scss", ".sass", ".less", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".json", ".html",
           ".graphql", ".gql", ".md", ".woff", ".woff2")
_FULL_ADDRESS = ("//", "http://", "https://")
_CLIENTISH = ("http", "api", "client", "agent", "request")  # what the name of an object holds that sends requests


def configures_typescript(path: str) -> bool:
    """`tsconfig.json`, and what one may extend: `tsconfig.base.json`"""
    name = posixpath.basename(path)
    return name.startswith(("tsconfig", "jsconfig")) and name.endswith(".json") and is_word(name, "_.-")


def grammar_of(path: str) -> str:
    return "typescript" if path.endswith((".ts", ".mts", ".cts")) else "tsx"


def _is_site(node: Node) -> bool:
    """What looks like a request by its names alone: `fetch(..)`, `axios.get(..)`, `this.apiClient.post(..)`."""
    function = child(node, "function") if node.type == "call_expression" else None
    if function is None or function.type not in ("identifier", "member_expression"):
        return False
    *_, holder, name = ["", *text(function).lower().replace("?.", ".").split(".")]
    holder, name = holder.strip(), name.strip()
    return name in ("fetch", "axios") or holder == "axios" or name in (*_VERBS, "request") and any(w in holder for w in _CLIENTISH)


class _Scripts(WholeHtml):
    """Where the script blocks of a .vue file begin and end, and the language each one names."""

    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=False)
        self.blocks: list[tuple[int, int, str]] = []
        self._open: tuple[int, str] | None = None
        self._starts = [0]
        while (at := source.find("\n", self._starts[-1])) >= 0:
            self._starts.append(at + 1)
        try:
            self.feed(source)
        except AssertionError:  # `<![` with a word it does not know: what was found before it stands
            pass

    def _at(self) -> int:
        number, column = self.getpos()
        return self._starts[number - 1] + column

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script":
            self._open = self._at() + len(self.get_starttag_text() or ""), dict(attrs).get("lang") or ""

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._open:
            self.blocks.append((self._open[0], self._at(), self._open[1]))
            self._open = None


def script_of(source: str) -> tuple[str, str]:
    """The script blocks of a .vue file, everything else blanked so lines stay put."""
    kept = [c if c == "\n" else " " for c in source]
    blocks = _Scripts(source).blocks
    for start, end, _ in blocks:
        kept[start:end] = source[start:end]
    return "".join(kept), "typescript" if any(language == "ts" for *_, language in blocks) else "tsx"


@dataclass(frozen=True)
class Ref:
    """A syntax node and the file it belongs to."""

    file: str
    node: Node

    def at(self, node: Node) -> Ref:
        return Ref(self.file, node)

    @property
    def ident(self) -> tuple[str, int, int]:
        return (self.file, self.node.start_byte, self.node.end_byte)


@dataclass(frozen=True)
class Symbol:
    kind: str  # var | func | class | namespace | param | value | import
    ref: Ref | None = None  # declarator value, function, class or parameter
    index: int = 0
    source: str = ""  # import specifier
    name: str = ""  # imported name
    owner: Ref | None = None  # function of a parameter, scope of a variable

    @property
    def declared(self) -> Ref:
        assert self.ref is not None  # a function, class or parameter is always made with its node
        return self.ref

    @property
    def scope(self) -> Ref:
        assert self.owner is not None  # a variable or parameter is always made with its owner
        return self.owner


@dataclass(frozen=True)
class Client:
    kind: str  # fetch | axios | superagent | angular
    base: Value | None = None


@dataclass(frozen=True)
class Request:
    verb: Value
    url: Value
    client: Client
    site: Ref  # the call expression that sends it, or that calls the wrapper
    via: str = ""


@dataclass
class Module:
    root: Ref
    scopes: dict[tuple[int, int], dict[str, Symbol]] = field(default_factory=dict)
    exports: dict[str, object] | None = None  # exported name -> local name or value Ref


def _string(node: Node) -> str:
    return "".join(text(c) for c in node.named_children if c.type in ("string_fragment", "escape_sequence"))


def _names(pattern: Node) -> list[str]:
    return [text(n) for n in walk(pattern) if n.type in ("identifier", "shorthand_property_identifier_pattern")]


def _label(node: Node) -> str:
    return _string(node) if node.type == "string" else text(node)


def _unwrap(node: Node) -> Node:
    while node.type in ("parenthesized_expression", "as_expression", "satisfies_expression",
                        "non_null_expression", "await_expression", "type_assertion") and named(node):
        node = named(node)[-1 if node.type == "type_assertion" else 0]
    return node


def _arguments(call: Node) -> list[Node]:
    holder = child(call, "arguments")
    return named(holder) if holder is not None and holder.type == "arguments" else []


def _function(call: Node) -> Node | None:
    """The callee; `await a.b<T>()` parses with the `await` inside it."""
    function = child(call, "function")
    return _unwrap(function) if function is not None else None


def _callee(call: Node) -> str:
    function = _function(call)
    return text(function) if function is not None else ""


def _type_name(annotated: Node) -> str:
    annotation = child(annotated, "type")
    if annotation is None:
        return ""
    return next((text(n) for n in walk(annotation) if n.type == "type_identifier"), "")


class Project:
    def __init__(self, server: LanguageServer | None = None) -> None:
        self.server = server
        self.modules: dict[str, Module] = {}
        self.interceptor: Interceptor | None = None
        self.default_bases: list[Value] = []
        self._templates: dict[tuple, list[Request]] = {}
        self._requests: dict[tuple, list[Request]] = {}
        self._busy: set[tuple] = set()
        self.applied: set[tuple] = set()

    # ---- declarations ------------------------------------------------------

    def load(self, name: str, root: Node) -> None:
        self.modules[name] = Module(Ref(name, root))

    # ---- the language server ----------------------------------------------

    def _ask(self, at: Ref) -> list[Place]:
        """Where the server says the name at this node is declared; [] = it does not know."""
        if self.server is None:
            return []
        point = at.node.start_point
        column = point.column + (at.node.type == "string")
        return self.server.definition(at.file, point.row, column)

    def _name_node(self, place: Place) -> Ref | None:
        module = self.modules.get(place.file)
        if module is None:
            return None
        node = module.root.node.descendant_for_point_range(
            (place.row, place.column), (place.row, place.end_column))
        return module.root.at(node) if node is not None and node.start_point.row == place.row else None

    def _asked_symbol(self, name: str, at: Ref) -> Symbol | None:
        """What the server says `name` is, when it has exactly one answer."""
        site = at.node
        if text(site) != name or site.child_count:
            site = next((n for n in walk(at.node) if not n.child_count and text(n) == name), None)
        if site is None:
            return None
        found: list[Symbol] = []
        for place in self._ask(at.at(site)):
            if place.library:
                module, _, member = place.library.partition("::")
                symbol: Symbol | None = Symbol("import", source=module, name="default" if member == module else member)
            elif (declared := self._name_node(place)) is None:
                continue
            else:
                symbol = self.lookup(text(declared.node), declared)
            if symbol is not None and symbol not in found:
                found.append(symbol)
        return found[0] if len(found) == 1 else None

    def _asked_member(self, access: Ref) -> tuple[str, Ref] | None:
        """("method" | "value" | "type" | "library", node) the server gives for `a.name`."""
        name = child(access.node, "property")
        if name is None:
            return None
        found: list[tuple[str, Ref]] = []
        for place in self._ask(access.at(name)):
            if place.library:
                return "library", access
            declared = self._name_node(place)
            if declared is None or (holder := declared.node.parent) is None:
                continue
            member = None
            if holder.type == "pair" and holder.parent is not None:
                value = self.entries(declared.at(holder.parent))[0].get(text(name))
                member = ("method" if value.node.type in _FUNCTIONS else "value", value) if value else None
            elif holder.type == "enum_assignment":
                member = "value", declared.at(child(holder, "value"))
            elif (cls := self.enclosing_class(declared)) is not None:
                member = self.member_of_class(cls, text(name))
            if member is not None and member not in found:
                found.append(member)
        return found[0] if len(found) == 1 else None

    def library_of(self, function: Ref) -> str | None:
        """Client kind when the server says this method belongs to a known HTTP library;
        "" when it says the method is written in this repository; None when it does not know."""
        places = self._ask(function.at(child(function.node, "property")))
        kinds = {_LIBRARIES.get(p.library.rpartition(".")[0], "") if p.library else "" for p in places
                 if p.library or p.file}
        return kinds.pop() if len(kinds) == 1 else None

    def table(self, scope: Ref) -> dict[str, Symbol]:
        module = self.modules[scope.file]
        span = (scope.node.start_byte, scope.node.end_byte)
        if span not in module.scopes:
            found: dict[str, Symbol] = {}
            for statement in named(scope.node):
                self._declare(scope, statement, found)
            module.scopes[span] = found
        return module.scopes[span]

    def _declare(self, scope: Ref, node: Node, found: dict[str, Symbol]) -> None:
        kind = node.type
        if kind == "export_statement":
            if (declaration := child(node, "declaration")) is not None:
                self._declare(scope, declaration, found)
        elif kind in ("lexical_declaration", "variable_declaration"):
            for item in named(node):
                if item.type != "variable_declarator":
                    continue
                target, value = required(item, "name"), child(item, "value")
                if target.type != "identifier":
                    found.update({each: Symbol("value") for each in _names(target)})
                elif value is not None and value.type in _FUNCTIONS:
                    found[text(target)] = Symbol("func", scope.at(value))
                else:
                    ref = scope.at(value) if value is not None else None
                    found[text(target)] = Symbol("var", ref, owner=scope)
        elif kind in ("internal_module", "module"):
            target, body = child(node, "name"), child(node, "body")
            if target is not None and target.type == "identifier" and body is not None:
                found[text(target)] = Symbol("namespace", scope.at(body))
        elif kind in ("function_declaration", "generator_function_declaration", *_CLASSES):
            if (target := child(node, "name")) is not None:
                found[text(target)] = Symbol("class" if "class" in kind else "func", scope.at(node))
        elif kind == "import_statement":
            source = child(node, "source")
            clause = next((c for c in node.named_children if c.type == "import_clause"), None)
            if source is None or clause is None:
                return
            where = _string(source)
            for part in named(clause):
                if part.type == "identifier":
                    found[text(part)] = Symbol("import", source=where, name="default")
                elif part.type == "namespace_import":
                    found[text(named(part)[0])] = Symbol("import", source=where, name="*")
                elif part.type == "named_imports":
                    for item in named(part):
                        original = child(item, "name")
                        local = child(item, "alias") or original
                        found[text(local)] = Symbol("import", source=where, name=text(original))

    def exports(self, name: str) -> dict[str, object]:
        module = self.modules[name]
        if module.exports is None:
            module.exports = {}
            for node in named(module.root.node):
                if node.type == "export_statement":
                    self._export(module.exports, module.root, node)
        return module.exports

    def _export(self, exports: dict[str, object], root: Ref, node: Node) -> None:
        declaration, value = child(node, "declaration"), child(node, "value")
        default = any(c.type == "default" for c in node.children)
        if declaration is not None:
            target = child(declaration, "name")
            if default:
                exports["default"] = text(target) if target is not None else root.at(declaration)
            elif target is not None:
                exports[text(target)] = text(target)
            else:
                for item in named(declaration):
                    if item.type == "variable_declarator":
                        exports.update({n: n for n in _names(child(item, "name"))})
        elif value is not None:
            exports["default"] = text(value) if value.type == "identifier" else root.at(value)
        else:
            for clause in named(node):
                for item in named(clause) if clause.type == "export_clause" else []:
                    local = child(item, "name")
                    exports[text(child(item, "alias") or local)] = text(local)

    @staticmethod
    def _stem(importer: str, specifier: str) -> str:
        """The path that a relative or `@/` import names; "" for any other."""
        if specifier.startswith("."):
            return posixpath.normpath(posixpath.join(posixpath.dirname(importer), specifier))
        if specifier.startswith(("@/", "~/")):
            head = importer[: importer.index("src/") + 4] if "src/" in importer else "src/"
            return head + specifier[2:]
        return ""

    def module_of(self, importer: str, specifier: str) -> str | None:
        """A file of the same repository named by a relative or `@/` import."""
        if not (stem := self._stem(importer, specifier)):
            return None
        if stem in self.modules:
            return stem
        bare, ending = posixpath.splitext(stem)
        bare = bare if ending in _SERVED else stem
        candidates = [*(bare + e for e in _EXTENSIONS), *(f"{stem}/index{e}" for e in _EXTENSIONS)]
        found = {c for c in candidates if c in self.modules}
        return found.pop() if len(found) == 1 else None

    def _import_sources(self) -> Iterator[tuple[str, Node, Node]]:
        """(file, statement, what it names) of each import, and of each export from another file."""
        for name, module in self.modules.items():
            for node in named(module.root.node):
                if node.type in ("import_statement", "export_statement") and (source := child(node, "source")) is not None:
                    yield name, node, source

    def imports_below(self, folders: Collection[str]) -> Iterator[tuple[str, int, str]]:
        """(file, line, folder) of imports that name something below one of `folders`."""
        for name, node, source in self._import_sources():
            stem = self._stem(name, _string(source))
            yield from ((name, line(node), folder) for folder in folders if f"{stem}/".startswith(f"{folder}/"))

    def unresolved_imports(self, excluded: list[tuple[str, str, int]]) -> Iterator[tuple[str, int, str]]:
        """(file, line, specifier) of imports that name repository code this run did not find."""
        roots = {name.split("src/", 1)[1].split("/", 1)[0] for name in self.modules if "src/" in name}
        for name, node, source in self._import_sources():
            if (where := _string(source)).endswith(_ASSETS) or where.partition("?")[0].endswith(_ASSETS):
                excluded.append(("asset", name, line(node)))
                continue
            local = where.startswith((".", "@/", "~/", "src/")) or (
                "/" in where and where.split("/", 1)[0] in roots)
            if local and self.module_of(name, where) is None and not self._ask(self.modules[name].root.at(source)):
                yield name, line(node), where

    def lookup(self, name: str, at: Ref) -> Symbol | None:
        node = at.node
        while node is not None:
            kind = node.type
            if kind in _FUNCTIONS:
                for index, parameter in enumerate(self.parameters(at.at(node))):
                    pattern = child(parameter, "pattern") or parameter
                    if pattern.type == "assignment_pattern":
                        pattern = child(pattern, "left")
                    if pattern.type == "identifier":
                        if text(pattern) == name:
                            return Symbol("param", at.at(parameter), index, owner=at.at(node))
                    elif name in _names(pattern):
                        return Symbol("value")
            elif kind in _SCOPES:
                if (found := self.table(at.at(node)).get(name)) is not None:
                    return found
            elif kind in ("for_in_statement", "catch_clause"):
                target = child(node, "left") or child(node, "parameter")
                if target is not None and name in _names(target):
                    return Symbol("value")
            node = node.parent
        return None

    def parameters(self, function: Ref) -> list[Node]:
        if (single := child(function.node, "parameter")) is not None:
            return [single]
        holder = child(function.node, "parameters")
        return [p for p in named(holder) if p.type != "decorator"] if holder is not None else []

    def follow(self, symbol: Symbol, at: Ref, depth: int) -> Symbol:
        """Resolve an import to the declaration in the imported file."""
        if symbol.kind != "import" or depth > _DEPTH:
            return symbol
        target = self.module_of(at.file, symbol.source)
        if target is None:
            return symbol
        exported = self.exports(target).get(symbol.name)
        root = self.modules[target].root
        if isinstance(exported, str):
            found = self.table(root).get(exported)
            return self.follow(found, root, depth + 1) if found else symbol
        if isinstance(exported, Ref):
            if exported.node.type in _FUNCTIONS:
                return Symbol("func", exported)
            if exported.node.type in _CLASSES:
                return Symbol("class", exported)
            return Symbol("var", exported, owner=root)
        return symbol

    def resolve(self, name: str, at: Ref) -> Symbol | None:
        found = self._asked_symbol(name, at) or self.lookup(name, at)
        return self.follow(found, at, 0) if found else None

    def of_module(self, access: Ref) -> Symbol | None:
        """What `Net.send` is when `Net` is a whole module: `import * as Net from "./net"`."""
        holder, name = required(access.node, "object"), child(access.node, "property")
        if name is None or holder.type != "identifier":
            return None
        module = self.lookup(text(holder), access)
        if module is None:
            return None
        if module.kind != "import" or module.name != "*":
            space = self.follow(module, access, 0)
            if space.kind != "namespace" or space.ref is None:
                return None
            exports: dict[str, object] = {}
            for statement in named(space.ref.node):
                if statement.type == "export_statement":
                    self._export(exports, space.ref, statement)
            local = exports.get(text(name))
            return self.table(space.ref).get(local) if isinstance(local, str) else None
        found = self.follow(replace(module, name=text(name)), access, 0)
        return found if found.kind != "import" else None

    def assignments(self, scope: Ref, name: str) -> list[Node]:
        return [
            n for n in walk(scope.node)
            if n.type in ("assignment_expression", "augmented_assignment_expression")
            and text(child(n, "left")) == name
        ]

    # ---- classes and objects ----------------------------------------------

    def enclosing_class(self, at: Ref) -> Ref | None:
        node = at.node
        while node is not None and node.type not in _CLASSES:
            node = node.parent
        return at.at(node) if node is not None else None

    def member_of_class(self, cls: Ref, name: str) -> tuple[str, Ref] | None:
        """("method" | "value" | "type", node) for `this.name` inside the class."""
        value = None
        for member in named(child(cls.node, "body")):
            if member.type == "method_definition":
                method = text(required(member, "name"))
                if method == name:
                    return "method", cls.at(member)
                if method != "constructor":
                    continue
                for parameter in self.parameters(cls.at(member)):
                    pattern = child(parameter, "pattern")
                    declares = any(c.type in ("accessibility_modifier", "readonly") for c in parameter.children)
                    if declares and pattern is not None and text(pattern) == name:
                        return "type", cls.at(parameter)
            elif member.type in ("public_field_definition", "field_definition"):
                label = child(member, "name") or child(member, "property")
                if label is None or text(label) != name:
                    continue
                value = child(member, "value")
                if value is None and _type_name(member):
                    return "type", cls.at(member)
        assigned = self.assignments(cls, f"this.{name}")
        if value is None and len(assigned) == 1:
            value = child(assigned[0], "right")
        elif assigned:
            return None
        if value is None:
            return None
        return ("method" if value.type in _FUNCTIONS else "value"), cls.at(value)

    def member(self, access: Ref) -> tuple[str, Ref] | None:
        """What `a.name` is: the server's answer, else a member of the class around `this`."""
        if (asked := self._asked_member(access)) is not None:
            return asked
        if required(access.node, "object").type != "this":
            return None
        cls = self.enclosing_class(access)
        return self.member_of_class(cls, text(child(access.node, "property"))) if cls else None

    def object_literal(self, at: Ref, depth: int = 0) -> Ref | None:
        if depth > _DEPTH:
            return None
        node = _unwrap(at.node)
        if node.type == "object":
            return at.at(node)
        if node.type == "call_expression" and _callee(node) == "Object.freeze" and _arguments(node):
            return self.object_literal(at.at(_arguments(node)[0]), depth + 1)
        if node.type in ("identifier", "shorthand_property_identifier"):
            found = self.resolve(text(node), at.at(node))
            if found and found.kind == "var" and found.ref:
                return self.object_literal(found.ref, depth + 1)
        if node.type == "member_expression":
            if (named_there := self.of_module(at.at(node))) is not None:
                return self.object_literal(named_there.ref, depth + 1) if named_there.kind == "var" and named_there.ref else None
            if holder := self.object_literal(at.at(child(node, "object")), depth + 1):
                if entry := self.entries(holder)[0].get(text(child(node, "property"))):
                    return self.object_literal(entry, depth + 1)
        return None

    def entries(self, literal: Ref) -> tuple[dict[str, Ref], list[Ref]]:
        """Properties of an object literal and its spread operands.

        A property written before a spread may be overridden by it, so it is left out.
        """
        found: dict[str, Ref] = {}
        spreads: list[Ref] = []
        for entry in named(literal.node):
            if entry.type == "spread_element":
                found.clear()
                spreads.append(literal.at(named(entry)[0]))
            elif (value := self.property_of(literal, entry)) is not None:
                found[value[0]] = value[1]
        return found, spreads

    def property_of(self, literal: Ref, entry: Node) -> tuple[str, Ref] | None:
        if entry.type == "pair":
            label = required(entry, "key")
            if label.type == "computed_property_name":
                return None
            return _label(label), literal.at(child(entry, "value"))
        if entry.type == "shorthand_property_identifier":
            return text(entry), literal.at(entry)
        if entry.type == "method_definition":
            return text(child(entry, "name")), literal.at(entry)
        return None

    def class_named(self, name: str, at: Ref) -> Ref | None:
        found = self.resolve(name, at)
        return found.ref if found and found.kind == "class" else None

    def instance_class(self, at: Ref, depth: int = 0) -> Ref | None:
        """Class of the object an expression stands for."""
        node = _unwrap(at.node)
        if depth > _DEPTH:
            return None
        if node.type == "this":
            return self.enclosing_class(at)
        if node.type == "new_expression":
            return self.class_named(text(child(node, "constructor")), at.at(node))
        if node.type == "call_expression" and _callee(node) == "inject" and _arguments(node):
            return self.class_named(text(_arguments(node)[0]), at.at(node))
        if node.type == "identifier":
            found = self.resolve(text(node), at.at(node))
            if found is None:
                return None
            if found.kind == "class":
                return found.ref
            if found.kind == "var" and found.ref:
                return self.instance_class(found.ref, depth + 1)
            if found.kind == "param":
                return self.class_named(_type_name(found.declared.node), found.declared)
        if node.type == "member_expression":
            member = self.member(at.at(node))
            if member and member[0] == "type":
                return self.class_named(_type_name(member[1].node), member[1])
            if member and member[0] == "value":
                return self.instance_class(member[1], depth + 1)
        return None

    def function_of(self, at: Ref, depth: int = 0) -> Ref | None:
        """The function of this repository that a callee expression names."""
        node = _unwrap(at.node)
        if depth > _DEPTH:
            return None
        if node.type in _FUNCTIONS:
            return at.at(node)
        if node.type in ("identifier", "shorthand_property_identifier"):
            found = self.resolve(text(node), at.at(node))
            if found and found.kind == "func":
                return found.ref
            if found and found.kind == "var" and found.ref:
                return self.function_of(found.ref, depth + 1)
            return None
        if node.type != "member_expression":
            return None
        if (there := self.of_module(at.at(node))) is not None:
            if there.kind == "func":
                return there.ref
            return self.function_of(there.ref, depth + 1) if there.kind == "var" and there.ref else None
        if (asked := self._asked_member(at.at(node))) is not None:
            if asked[0] == "value":
                return self.function_of(asked[1], depth + 1)
            return asked[1] if asked[0] == "method" else None
        target, name = required(node, "object"), text(required(node, "property"))
        if holder := self.object_literal(at.at(target)):
            entry = self.entries(holder)[0].get(name)
            return self.function_of(entry, depth + 1) if entry else None
        cls = self.instance_class(at.at(target))
        member = self.member_of_class(cls, name) if cls else None
        return member[1] if member and member[0] == "method" else None

    # ---- clients -----------------------------------------------------------

    def client_of(self, at: Ref, depth: int = 0) -> Client | None:
        node = _unwrap(at.node)
        if depth > _DEPTH:
            return None
        if node.type == "identifier":
            return self._named_client(text(node), at.at(node), depth)
        if node.type == "call_expression":
            function, args = _unwrap(required(node, "function")), _arguments(node)
            if _callee(node) == "inject" and args:
                return self._angular(text(args[0]), at.at(node))
            if function.type == "member_expression":
                base = self.client_of(at.at(child(function, "object")), depth + 1)
                method = text(child(function, "property"))
                if base and base.kind == "superagent" and method == "agent":
                    return base
                if base and base.kind == "axios" and method == "create":
                    return self._created(at, args[0] if args else None, base)
                return None
            if function.type == "identifier" and args:
                found = self.lookup(text(function), at.at(node))
                if found and found.kind == "import" and found.source == "superagent-promise":
                    return self.client_of(at.at(args[0]), depth + 1)
            return None
        if node.type == "member_expression":
            member = self.member(at.at(node))
            if member and member[0] == "type":
                return self._angular(_type_name(member[1].node), member[1])
            if member and member[0] == "value":
                return self.client_of(member[1], depth + 1)
        return None

    def _named_client(self, name: str, at: Ref, depth: int) -> Client | None:
        found = self.resolve(name, at)
        if found is None:
            return Client("axios") if name == "axios" else None
        if found.kind == "import":
            if found.source == "axios" and found.name == "default":
                return Client("axios")
            return Client("superagent") if found.source == "superagent" else None
        if found.kind == "param":
            return self._angular(_type_name(found.declared.node), found.declared)
        if found.kind != "var" or not found.ref:
            return None
        client = self.client_of(found.ref, depth + 1)
        if client is None:
            return None
        if found.owner and self.assignments(found.owner, name):
            return Client(client.kind, OPAQUE)
        own = self.assignments(self.modules[found.ref.file].root, f"{name}.defaults.baseURL")
        if not own:
            return client
        return Client(client.kind, self.value(found.ref.at(child(own[0], "right"))) if len(own) == 1 else OPAQUE)

    def _angular(self, type_name: str, at: Ref) -> Client | None:
        found = self.resolve(type_name, at) if type_name else None
        imported = found and found.kind == "import" and (found.source, found.name) == (
            "@angular/common/http", "HttpClient")
        return Client("angular") if imported else None

    def _created(self, at: Ref, config: Node | None, parent: Client) -> Client:
        if config is None:
            return Client("axios", parent.base)
        literal = self.object_literal(at.at(config))
        if literal is None:
            return Client("axios", OPAQUE)
        entries, spreads = self.entries(literal)
        if "baseURL" in entries:
            return Client("axios", self.value(entries["baseURL"]))
        return Client("axios", OPAQUE if spreads else parent.base)

    # ---- values ------------------------------------------------------------

    def value(self, at: Ref, depth: int = 0) -> Value:
        node = _unwrap(at.node)
        at = at.at(node)
        if depth > _DEPTH:
            return OPAQUE
        kind = node.type
        if kind == "string":
            return lit(_string(node))
        if kind == "number":
            return lit(text(node))
        if kind in ("undefined", "null"):
            return (("undef", ""),)
        if kind == "template_string":
            found: list = []
            for part in node.named_children:
                if part.type == "template_substitution":
                    found += self.value(at.at(named(part)[0]), depth + 1)
                elif part.type in ("string_fragment", "escape_sequence"):
                    found.append(("lit", text(part)))
            return tuple(found) or lit("")
        if kind == "binary_expression":
            operator = text(child(node, "operator"))
            left = self.value(at.at(child(node, "left")), depth + 1)
            if operator == "+":
                return left + self.value(at.at(child(node, "right")), depth + 1)
            fallback = operator in ("||", "??") and len(left) == 1 and left[0][0] in ("name", "base", "lit")
            return left if fallback else OPAQUE
        if kind == "ternary_expression":
            test, then, other = (
                self.value(at.at(child(node, part)), depth + 1)
                for part in ("condition", "consequence", "alternative")
            )
            return (("choice", test, then, other),)
        if kind in ("identifier", "shorthand_property_identifier"):
            return self._identifier(text(node), at, depth)
        if kind in ("member_expression", "subscript_expression"):
            return self._member(at, depth)
        if kind == "call_expression":
            args = _arguments(node)
            if _callee(node) in ("encodeURIComponent", "encodeURI", "String", "Number") and len(args) == 1:
                return self.value(at.at(args[0]), depth + 1)
            if self._gives_query(at.at(_function(node)), depth):
                return lit("?")
        return OPAQUE

    def _gives_query(self, called: Ref, depth: int) -> bool:
        """Whether a function of this repository returns only the part of an address after `?`."""
        function = self.function_of(called, depth + 1)
        if function is None or (body := child(function.node, "body")) is None:
            return False
        given = [body]
        if body.type == "statement_block":
            given = [part for n in walk(body) if n.type == "return_statement" for part in named(n)[:1] or [n]]
        firsts = [self.value(function.at(each), depth + 1)[:1] for each in given]
        return bool(firsts) and all(first and first[0][0] == "lit" and first[0][1].startswith("?") for first in firsts)

    def _identifier(self, name: str, at: Ref, depth: int) -> Value:
        found = self.resolve(name, at)
        if found is None or found.kind == "import":
            return (("name", name),)
        if found.kind == "param":
            return (("arg", found.scope.ident, found.index, name),)
        if found.kind != "var" or found.ref is None:
            return (("value", name),)
        for change in self.assignments(found.owner, name) if found.owner else []:
            added = self.value(found.ref.at(child(change, "right")), depth + 1)
            operator = child(change, "operator")
            query_only = added[0][0] == "lit" and added[0][1][:1] in ("?", "&")
            if operator is None or text(operator) != "+=" or not query_only:
                return (("value", name),)
        value = self.value(found.ref, depth + 1)
        whole = literal_text(value)
        if whole is not None and (
            whole.startswith(_FULL_ADDRESS) or (whole.startswith("/") and len(whole) > 1 and is_baseish(name))
        ):
            return (("base", whole),)
        if value == OPAQUE or (len(value) == 1 and value[0][0] == "value"):
            return (("value", name),)
        return value

    def _member(self, at: Ref, depth: int) -> Value:
        node = at.node
        chain = "".join(text(node).split()).replace("?.", ".")
        if node.type == "subscript_expression":
            return (("value", chain),)
        target, name = required(node, "object"), text(required(node, "property"))
        head = node
        while head.type in ("member_expression", "subscript_expression", "call_expression"):
            head = child(head, "object") or required(head, "function")
        if target.type == "this":
            member = self.member(at)
            if member and member[0] == "value":
                return self.value(member[1], depth + 1)
            return (("value", chain),)
        if head.type == "this":
            return (("value", chain),)
        found = self.lookup(text(head), at) if head.type == "identifier" else None
        if found and found.kind in ("param", "value"):
            return (("value", chain),)
        # A setting read from an environment object stays symbolic: the binding decides it.
        if not chain.rsplit(".", 1)[0].lower().endswith(_ENV_OBJECTS):
            there = self.of_module(at)
            asked = self._asked_member(at) if there is None else None
            holder = self.object_literal(at.at(target)) if asked is None and there is None else None
            entry = asked[1] if asked and asked[0] == "value" else None
            if there is not None and there.kind == "var":
                entry = there.ref
            if holder is not None:
                entry = self.entries(holder)[0].get(name)
            if entry is not None:
                value = self.value(entry, depth + 1)
                whole = literal_text(value)
                return (("base", whole),) if whole and whole.startswith(_FULL_ADDRESS) else value
            if found and found.kind == "var":
                return (("value", chain),)
        return (("name", chain),)

    # ---- requests ----------------------------------------------------------

    def _option(self, at: Ref, prop: str, default: Value, depth: int = 0) -> Value:
        """Property `prop` of a request options expression."""
        node = _unwrap(at.node)
        if depth > _DEPTH:
            return OPAQUE
        if node.type == "identifier":
            name = text(node)
            found = self.resolve(name, at.at(node))
            if found and found.kind == "param":
                return self._passed_option(found, name, prop, default, depth)
            if found and found.kind == "var" and found.owner:
                later = self.assignments(found.owner, f"{name}.{prop}")
                if whole := self.assignments(found.owner, name):
                    return OPAQUE if later else self._reassigned_option(found, name, whole, prop, default, depth)
                if later:
                    return self.value(found.owner.at(child(later[0], "right"))) if len(later) == 1 else OPAQUE
        literal = self.object_literal(at.at(node))
        if literal is None:
            return default if node.type in ("undefined", "null") else OPAQUE
        return self._literal_option(literal, prop, default, depth)

    def _literal_option(
        self, literal: Ref, prop: str, default: Value, depth: int, name: str = "", before: Callable[[Value], Value] | None = None,
    ) -> Value:
        """`before` gives the option as it was in `name`, for `name = { ...name, more }`."""
        found = default
        for entry in named(literal.node):
            if entry.type == "spread_element":
                spread = named(entry)[0]
                found = before(found) if before is not None and text(spread) == name else self._option(literal.at(spread), prop, found, depth + 1)
            elif (value := self.property_of(literal, entry)) is not None and value[0] == prop:
                found = self.value(value[1], depth + 1)
        return found

    def _assigned_option(
        self, owner: Ref, change: Node, name: str, prop: str, default: Value, depth: int, before: Callable[[Value], Value],
    ) -> Value:
        """The option after `name = ...`."""
        right = _unwrap(child(change, "right"))
        if child(change, "operator") is not None:
            return OPAQUE
        if right.type == "object":
            return self._literal_option(owner.at(right), prop, default, depth, name, before)
        return OPAQUE if text(right) == name else self._option(owner.at(right), prop, default, depth + 1)

    def _reassigned_option(self, found: Symbol, name: str, whole: list[Node], prop: str, default: Value, depth: int) -> Value:
        """An option of a variable that gets several values: known when all of them agree."""
        first = found.ref

        def before(given: Value) -> Value:
            literal = self.object_literal(first) if first is not None else None
            return self._literal_option(literal, prop, given, depth + 1) if literal is not None else OPAQUE

        values = {self._assigned_option(found.scope, change, name, prop, default, depth, before) for change in whole}
        if first is not None:
            values.add(before(default))
        return values.pop() if len(values) == 1 else OPAQUE

    def _passed_option(self, found: Symbol, name: str, prop: str, default: Value, depth: int) -> Value:
        """An option of a parameter, after what the function itself does with it."""
        owner = found.scope

        def before(given: Value) -> Value:
            return (("prop", owner.ident, found.index, prop, given),)

        def always(change: Node) -> bool:
            around = change.parent
            return around is not None and around.type == "expression_statement" and around.parent == child(owner.node, "body")

        member = f"{name}.{prop}"
        whole, single = self.assignments(owner, name), self.assignments(owner, member)
        values = {self._assigned_option(owner, change, name, prop, default, depth, before) for change in whole}
        for change in single:
            right = _unwrap(child(change, "right"))
            if child(change, "operator") is not None:
                values.add(OPAQUE)
            elif right.type == "binary_expression" and text(child(right, "left")) == member and (
                    text(child(right, "operator")) in ("||", "??")):
                values.add(before(self.value(owner.at(child(right, "right")), depth + 1)))
            else:
                values.add(self.value(owner.at(right), depth + 1))
        changes = whole + single
        if not changes:
            return before(default)
        if len(changes) > 1 or not always(changes[0]):
            values.add(before(default))
        return values.pop() if len(values) == 1 else OPAQUE

    def _with_base(self, client: Client, options: Ref) -> Client:
        base = self._option(options, "baseURL", ())
        return Client(client.kind, base) if base and base[0][0] != "prop" else client

    def _configured(self, call: Ref, url: Value | None, options: Node | None, client: Client) -> Request:
        """A request whose verb (and maybe URL) come from an options object."""
        verb = lit("GET")
        if options is not None:
            where = call.at(options)
            verb = self._option(where, "method", verb)
            if client.kind == "axios":
                client = self._with_base(client, where)
            if url is None:
                url = self._option(where, "url", OPAQUE)
        return Request(verb, url if url is not None else OPAQUE, client, call)

    def _by_the_browser(self, call: Ref) -> Request | None:
        function = _function(call.node)
        holder = child(function, "object") if function is not None and function.type == "member_expression" else None
        made = self.lookup(text(holder), call) if holder is not None and holder.type == "identifier" else None
        if (found := asked(call.node, made is not None and made.ref is not None and is_xhr(made.ref.node))) is None:
            return None
        verb, address = found
        return Request(lit(verb) if isinstance(verb, str) else self.value(call.at(verb)), self.value(call.at(address)), Client("fetch"), call)

    def primitive(self, call: Ref) -> Request | None:
        if (browser := self._by_the_browser(call)) is not None:
            return browser
        function = _function(call.node)
        args = _arguments(call.node)
        if function is None or not args:
            return None
        first = call.at(args[0])
        member = function.type == "member_expression"
        is_fetch = function.type == "identifier" and text(function) == "fetch" and not self.lookup("fetch", call)
        if member and text(child(function, "property")) == "fetch":
            is_fetch = text(child(function, "object")) in ("window", "globalThis", "self")
        if is_fetch:
            return self._configured(call, self.value(first), args[1] if len(args) > 1 else None, Client("fetch"))

        if member:
            method = text(child(function, "property"))
            if method not in _VERBS and method != "request":
                return None
            library = self.library_of(call.at(function))
            if library == "":
                return None  # a method of this repository that happens to be called `get`
            client = self.client_of(call.at(child(function, "object")))
            if client is None and library:
                client = Client(library, OPAQUE if library == "axios" else None)
            if client is None:
                return None
            if method == "request":
                if client.kind != "angular":
                    return self._configured(call, None, args[0], client)
                if len(args) < 2:
                    return None
                return Request(self.value(first), self.value(call.at(args[1])), client, call)
            if client.kind == "axios":
                position = 2 if method in ("post", "put", "patch") else 1
                if len(args) > position:
                    client = self._with_base(client, call.at(args[position]))
            verb = lit("DELETE" if method == "del" else method.upper())
            return Request(verb, self.value(first), client, call)

        client = self.client_of(call.at(function))
        if client is None or client.kind != "axios":
            return None
        value = self.value(first)
        lone = len(args) == 1 and len(value) == 1 and value[0][0] == "arg"
        if self.object_literal(first) or (lone and value[0][3].lower() not in ("url", "path")):
            return self._configured(call, None, args[0], client)
        return self._configured(call, value, args[1] if len(args) > 1 else None, client)

    def requests(self, call: Ref) -> list[Request]:
        """The HTTP requests one call expression sends, directly or through a wrapper."""
        if call.ident in self._requests:
            return self._requests[call.ident]
        direct = self.primitive(call)
        found = [direct] if direct is not None else []
        function, args = _function(call.node), _arguments(call.node)
        if direct is None and function is not None:
            wrapper = self.function_of(call.at(function))
            if wrapper is None and text(function).startswith("useSWR") and len(args) > 1:
                wrapper, args = self.function_of(call.at(args[1])), args[:1]
            if wrapper is not None and (templates := self.templates(wrapper)):
                self.applied.add(wrapper.ident)
                found = [self.substitute(t, wrapper, call, args) for t in templates]
        self._requests[call.ident] = found
        return found

    def is_template(self, request: Request, function: Ref) -> bool:
        fn = function.ident
        return (
            mentions(request.verb, fn)
            or mentions(request.client.base or (), fn)
            or passes_through(request.url, fn)
        )

    def templates(self, function: Ref) -> list[Request]:
        if function.ident in self._templates:
            return self._templates[function.ident]
        if function.ident in self._busy:
            return []
        self._busy.add(function.ident)
        found = [
            request
            for node in walk(function.node) if node.type == "call_expression"
            for request in self.requests(function.at(node))
            if self.is_template(request, function)
        ]
        self._busy.discard(function.ident)
        self._templates[function.ident] = found
        return found

    def substitute(self, template: Request, wrapper: Ref, call: Ref, args: list[Node]) -> Request:
        parameters = self.parameters(wrapper)
        spread = any(a.type == "spread_element" for a in args)

        def argument(index: int) -> Ref | None:
            if index < len(args):
                return call.at(args[index])
            parameter = parameters[index]
            default = child(parameter, "value") or child(parameter, "right")
            return wrapper.at(default) if default is not None else None

        def fill(value: Value) -> Value:
            found: list = []
            for part in value:
                if part[0] == "choice":
                    found.append(("choice", fill(part[1]), fill(part[2]), fill(part[3])))
                elif part[0] not in ("arg", "prop") or part[1] != wrapper.ident:
                    found.append(part)
                elif spread:
                    found += OPAQUE
                elif (given := argument(part[2])) is None:
                    found += fill(part[4]) if part[0] == "prop" else (("undef", ""),)
                elif part[0] == "arg":
                    found += self.value(given)
                else:
                    found += self._option(given, part[3], fill(part[4]))
            return tuple(found)

        client = template.client
        if client.base is not None:
            client = replace(client, base=fill(client.base))
        inner = template.via or f"{template.site.file}:{_site_line(template.site)}"
        return Request(fill(template.verb), fill(template.url), client, call, inner)

    # ---- repository wide settings -----------------------------------------

    def settings(self) -> None:
        """`axios.defaults.baseURL` and the Angular interceptor that prefixes URLs."""
        registered: set[str] = set()
        candidates: list[tuple[str, Ref]] = []
        for module in self.modules.values():
            for node in walk(module.root.node):
                ref = module.root.at(node)
                if node.type == "assignment_expression" and text(child(node, "left")) == "axios.defaults.baseURL":
                    self.default_bases.append(self.value(ref.at(child(node, "right"))))
                elif node.type == "call_expression" and _callee(node) == "withInterceptors":
                    registered |= {text(n) for n in walk(child(node, "arguments")) if n.type == "identifier"}
                elif node.type == "pair" and _label(child(node, "key")) == "useClass":
                    registered.add(text(child(node, "value")))
                elif node.type == "variable_declarator" and _type_name(node) == "HttpInterceptorFn":
                    if (value := child(node, "value")) is not None:
                        candidates.append((text(child(node, "name")), ref.at(value)))
                elif node.type == "method_definition" and text(child(node, "name")) == "intercept":
                    cls = self.enclosing_class(ref)
                    if cls and child(cls.node, "name") is not None:
                        candidates.append((text(child(cls.node, "name")), ref))
        found = [i for n, f in candidates if n in registered and (i := self._interceptor(f)) is not None]
        if len(found) == 1:
            self.interceptor = found[0]
        elif found:
            self.interceptor = Interceptor(problem="several_interceptors")

    def _interceptor(self, function: Ref) -> Interceptor | None:
        """What a registered interceptor does to request URLs; None when it leaves them."""
        parameters = self.parameters(function)
        if not parameters:
            return None
        request = text(child(parameters[0], "pattern") or parameters[0])
        urls, conditions = [], []
        for node in walk(function.node):
            if node.type in ("if_statement", "ternary_expression", "switch_statement"):
                conditions.append(child(node, "condition") or node)
            elif node.type == "call_expression" and _callee(node) == f"{request}.clone":
                for argument in _arguments(node)[:1]:
                    literal = self.object_literal(function.at(argument))
                    entries = self.entries(literal)[0] if literal else {}
                    if "url" in entries:
                        urls.append(entries["url"])
        if not urls:
            return None
        guarded = bool(conditions) and all(map(_asks_for_a_full_address, conditions))
        if len(urls) != 1 or (conditions and not guarded):
            return Interceptor(problem="conditional_interceptor")
        node = _unwrap(urls[0].node)
        parts: list[Node] = []
        if node.type == "template_string":
            parts = [c for c in node.named_children if c.type in ("string_fragment", "template_substitution")]
        elif node.type == "binary_expression":
            parts = [child(node, "left"), child(node, "right")]
        if len(parts) == 2 and parts[1].type == "template_substitution":
            parts[1] = named(parts[1])[0]
        if len(parts) != 2 or text(parts[1]) != f"{request}.url":
            return Interceptor(problem="unreadable_interceptor")
        first = parts[0]
        if first.type == "template_substitution":
            prefix = self.value(urls[0].at(named(first)[0]))
        elif first.type == "string_fragment":
            prefix = lit(text(first))
        else:
            prefix = self.value(urls[0].at(first))
        if len(prefix) != 1 or prefix[0][0] not in ("lit", "base", "name"):
            return Interceptor(problem="unreadable_interceptor")
        return Interceptor(prefix[0][1] if prefix[0][0] == "name" else clean_base(prefix[0][1]), guarded)


def _asks_for_a_full_address(condition: Node) -> bool:
    """`url.startsWith('http')`, or a pattern that begins `^https?`."""
    for node in walk(condition):
        if node.type in ("regex_pattern", "string_fragment") and text(node).startswith("^https?"):
            return True
        if node.type == "call_expression" and _callee(node).endswith(".startsWith"):
            if any(text(given)[1:].startswith("http") for given in _arguments(node)[:1]):
                return True
    return False


def _enclosing(call: Ref) -> Iterator[Ref]:
    node = call.node.parent
    while node is not None:
        if node.type in _FUNCTIONS:
            yield call.at(node)
        node = node.parent


def _may_wrap(node: Node) -> bool:
    value = child(node, "value")
    return value is not None and any(n.type == "call_expression" for n in (value, _unwrap(value)))


def enclosing_function(call: Ref) -> tuple[str, Lines]:
    """Dotted name and lines of the nearest named function around a node; ("", (0, 0)) outside one.

    The name includes the functions, classes and objects around that function.
    """
    names: list[str] = []
    where = (0, 0)
    node = call.node.parent
    while node is not None:
        label, value = None, node
        made = wrapped(node, names_around(node)) if _may_wrap(node) else None
        if node.type in ("function_declaration", "class_declaration", "method_definition", "internal_module", "module"):
            label = child(node, "name")
        elif node.type == "variable_declarator":
            value = child(node, "value")
            if value is not None and value.type in (*_FUNCTIONS, "object"):
                label = child(node, "name")
        elif node.type == "pair" and (value := required(node, "value")).type in (*_FUNCTIONS, "object"):
            label = child(node, "key")
        elif node.type in ("public_field_definition", "field_definition"):
            label, value = child(node, "name") or child(node, "property"), child(node, "value")
        if made is not None and made.inside.type in _FUNCTIONS:
            label, value = made.name, made.inside
        if label is not None and label.type != "object_pattern":
            if not names and value is not None and value.type in _FUNCTIONS:
                where = lines(value if node.type == "export_statement" else node)
            if where != (0, 0):
                names.append(_label(label))
        node = node.parent
    return ".".join(reversed(names)), where


def _site_property(node: Node) -> Node | None:
    function = _function(node)
    return child(function, "property") if function is not None and function.type == "member_expression" else None


def _site_position(call: Ref) -> tuple[int, int]:
    prop = _site_property(call.node)
    target = prop if prop is not None else call.node
    return line(target), target.start_point.column


def _site_line(call: Ref) -> int:
    return _site_position(call)[0]


def _finish(project: Project, repo: str, request: Request) -> Call | Gap:
    site, client = request.site, request.client
    site_line, site_column = _site_position(site)
    where = (repo, site.file, site_line)
    function, function_lines = enclosing_function(site)
    line_end = lines(site.node)[1]
    verb = ""
    try:
        parts = settle(request.verb)
        verb = (literal_text(parts) or "").upper() if parts else ""
        if not verb:
            raise Unreadable("dynamic_verb")
        base = client.base
        if client.kind == "axios" and base is None and project.default_bases:
            bases = set(project.default_bases)
            base = bases.pop() if len(bases) == 1 else OPAQUE
        interceptor = project.interceptor if client.kind == "angular" else None
        env = environment_base(base) if client.kind == "axios" else ""
        front, path = assemble(request.url, base, interceptor, env)
    except Unreadable as error:
        return Gap("call", error.reason, *where, verb, "", error.detail, line_end=line_end,
                   function=function, function_lines=function_lines)
    return Call(*where, verb, path, front, function, request.via, line_end, function_lines,
                env_base=bool(env and front == env), column=site_column)


def _unknown_client(project: Project, repo: str, call: Ref, result: ReadResult) -> None:
    """A call that looks like HTTP but whose client is not one that is read."""
    function, args = _function(call.node), _arguments(call.node)
    if function is None:
        return
    counted = _is_site(call.node)
    if function.type == "member_expression":
        verb = text(child(function, "property"))
        if not counted and verb not in _VERBS and verb != "request":
            return
        label = text(child(function, "object"))
        if label == "axios" and verb == "create":
            result.excluded.append(("client-setup", call.file, _site_line(call)))
            return
    elif function.type == "identifier" and (counted or any(word in text(function).lower() for word in _HTTPISH)):
        verb, label = "", text(function)
    else:
        return
    if project.function_of(call.at(function)) is not None:
        if counted:
            result.excluded.append(("local-call", call.file, _site_line(call)))
        return
    value = project.value(call.at(args[0])) if args else ()
    if any(p[0] == "lit" and p[1].startswith("/") for p in value[:2]):
        label = label if all(c.isalnum() or c in "_$." for c in label) else ""
        verb = verb.upper() if verb != "request" else ""
        name, name_lines = enclosing_function(call)
        result.gaps.append(Gap("call", "unknown_client", repo, call.file, _site_line(call), verb, "", label,
                               line_end=lines(call.node)[1], function=name, function_lines=name_lines))
    elif counted:
        owner, span = enclosing_function(call)
        fetch = verb == "fetch" or label == "fetch"
        reason = "dynamic_url" if fetch or label == "axios" else "unrecognized_site"
        result.gaps.append(Gap("call", reason, repo, call.file, _site_line(call), detail="fetch" if fetch else "HTTP request",
                               line_end=lines(call.node)[1], function=owner, function_lines=span))


class TsCallReader:
    name = "ts-calls"
    version = f"12+{grammar_version('tree-sitter-typescript')}+{grammar_version('tree-sitter-html')}"
    side = "call"
    servers: tuple[str, ...] = ("typescript",)

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers

    def count_sites(self, files: dict[str, str]) -> int:
        total = 0
        for name, source in files.items():
            if name.endswith(".json"):
                continue
            script, grammar = script_of(source) if name.endswith(".vue") else (source, grammar_of(name))
            try:
                root, _ = recover_ts(grammar, script)
            except ParseFailed:
                continue
            total += sum(_is_site(node) for node in walk(root))
            total += sum(bool(verb) for verb, _ in form_requests(root).values())
        return total

    def language(self, rel_path: str) -> str | None:
        if self._servers is not None and configures_typescript(rel_path):
            return "typescript-config"  # path aliases, for the language server
        if rel_path.endswith((".d.ts", ".min.js")) or not rel_path.endswith(_EXTENSIONS):
            return None
        if rel_path.endswith(".vue"):
            return "vue"
        return "typescript" if rel_path.endswith((".ts", ".tsx", ".mts", ".cts")) else "javascript"

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        if self._servers is None:
            return self._read(repo, files, None)
        server = self._servers.open(repo, "typescript", files)
        if server is None:
            return self._read(repo, files, None)
        try:
            return self._read(repo, files, server)
        except ServerFailed:
            return self._read(repo, files, None)  # nothing of a failed server is kept
        finally:
            self._servers.done(server)

    def _read(self, repo: str, files: dict[str, str], server: LanguageServer | None) -> ReadResult:
        from gungye_wiki.adapters.route_map.ts_screens import ScreenWords  # it reads with the `Project` of this file
        from gungye_wiki.adapters.route_map.vue_screens import vue_buttons, vue_screens

        result = ReadResult()
        project = Project(server)
        for name, source in one_by_one(sorted(files.items())):
            if name.endswith(".json"):
                continue
            grammar = "typescript" if name.endswith((".ts", ".mts", ".cts")) else "tsx"
            if name.endswith(".vue"):
                source, grammar = script_of(source)
            try:
                root, broken = recover_ts(grammar, source)
                project.load(name, root)
                result.unread.extend(Unread(repo, name, "parse_error: syntax error", span) for span in broken)
            except ParseFailed as error:
                result.unread.append(Unread(repo, name, f"parse_error: {error}"))
        project.settings()
        for name, number, specifier in project.unresolved_imports(result.excluded):
            result.gaps.append(Gap("import", "unresolved_import", repo, name, number, detail=specifier))

        forms = {name: form_requests(module.root.node) for name, module in project.modules.items()}
        calls = [
            module.root.at(node)
            for name, module in project.modules.items()
            for node in walk(module.root.node) if node.type == "call_expression" or may_ask(node, forms[name])
        ]
        sent: list[Request] = []
        sends: dict[tuple[str, int, int], set[Call | Gap]] = {}  # call expression -> what it sends
        for call in calls:
            if call.node.type.startswith("jsx_"):
                verb, address = forms[call.file][call.node.start_byte]
                if not verb:
                    result.excluded.append(("form", call.file, line(call.node)))
                elif address is None:
                    owner, span = enclosing_function(call)
                    result.gaps.append(Gap("call", "dynamic_url", repo, call.file, line(call.node), detail="form action",
                                           line_end=lines(call.node)[1], function=owner, function_lines=span))
                else:
                    sent.append(Request(lit(verb), project.value(call.at(address)), Client("fetch"), call))
                continue
            requests = project.requests(call)
            around = list(_enclosing(call))
            sent += [r for r in requests if not any(project.is_template(r, f) for f in around)]
            if not requests:
                known = len(result.gaps)
                _unknown_client(project, repo, call, result)
                if len(result.gaps) > known:
                    sends[call.ident] = {result.gaps[-1]}
        # A wrapper nobody here calls still sends its own request: report it where it is.
        for call in calls:
            if call.node.type.startswith("jsx_"):
                continue
            for function in _enclosing(call):
                mine = [r for r in project.requests(call) if project.is_template(r, function)]
                if mine and function.ident not in project.applied:
                    sent += mine
                    break

        finished = [(request.site.ident, _finish(project, repo, request)) for request in sent]
        for ident, item in finished:
            sends.setdefault(ident, set()).add(item)
        words = ScreenWords(project, sends)
        parsed = {n: t for n, t in files.items() if n in project.modules}
        said = words.said(vue_buttons(parsed))
        result.screens = words.screens(repo) + vue_screens(repo, parsed)
        seen: set[tuple[tuple[str, int, int], Call | Gap]] = set()
        for ident, item in finished:
            if isinstance(item, Call):
                item = replace(item, said=said.get((ident, item), ()))
            if (ident, item) not in seen:
                seen.add((ident, item))
                result.request(item)
        return result

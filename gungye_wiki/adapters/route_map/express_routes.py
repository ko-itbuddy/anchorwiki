"""API paths of an Express service, written with `import` or with `require`.

An address is put together from the app, every router on the way and the route itself. A router that no
app takes in, and a part that is not a plain text, gives a gap and never a shorter path.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace

from gungye_wiki.adapters.route_map.backend import with_server
from gungye_wiki.adapters.route_map.colon_address import colon_segments
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, grammar_version, lines, named, outermost, recover_ts, parse_loosely, point, registration, text, walk, required
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import (
    _FUNCTIONS, Project, Ref, Symbol, TsCallReader, _arguments, _callee, _function, _site_line, _string, _unwrap,
    enclosing_function, grammar_of,
)
from gungye_wiki.adapters.route_map.ts_values import literal_text
from gungye_wiki.domain.nameless import name_of, numbered
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.route_map import Before, ANY_VERB, Gap, Lines, MapConfig, Nameless, Registration, Route, Unread
from gungye_wiki.ports.lsp import LanguageServer, Servers
from gungye_wiki.ports.route_map import ReadResult

READS = {"npm": ("express",)}  # the libraries it reads, as adapters/libraries/known.toml names them

_VERBS = {**{v: v.upper() for v in "get post put patch delete head options".split()}, "all": ANY_VERB}
_NAMED_SO = ("app", "router", "route", "routes", "server")  # how the name of an app or router ends
_WRAPS = ("async", "catch", "wrap", "handle")  # `asyncHandler(list)` hands the request on to `list`
_GIVES_TEXT = ("path", "url", "prefix", "join", "concat", "resolve")
_WHOLE = "module.exports"
_DEPTH = 12


@dataclass(frozen=True)
class _Made:
    """An app or a router, known by the call that makes it."""

    ident: tuple[str, int, int]
    app: bool


@dataclass(frozen=True)
class _Joined:
    parent: _Made | None  # None = not known
    prefix: str | None


@dataclass(frozen=True)
class _Handler:
    """`name` is "closure" for a function without a name; it has no file then."""

    name: str
    made: tuple[str, int, int]  # where the function begins
    itself: Lines  # the lines of the function alone
    file: str = ""
    lines: Lines = (0, 0)


def _each(node: Node) -> list[Node]:
    """The parts of a list, and of the lists in it: Express takes the functions of a route in both ways."""
    node = _unwrap(node)
    return [part for one in named(node) for part in _each(one)] if node.type == "array" else [node]


class ExpressRouteReader:
    name = "express-routes"
    version = f"5+{grammar_version('tree-sitter-typescript')}"
    side = "route"
    servers: tuple[str, ...] = ("typescript",)

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers
        self._wanted = TsCallReader(servers)

    def language(self, rel_path: str) -> str | None:
        return None if rel_path.endswith(".vue") else self._wanted.language(rel_path)

    @staticmethod
    def _uses_express(files: dict[str, str]) -> bool:
        return any(
            any(map(_takes_express, nodes)) and any(map(_makes_app, nodes))
            for nodes in (_nodes(name, source) for name, source in files.items()))

    def count_sites(self, files: dict[str, str]) -> int:
        if not self._uses_express(files):
            return 0
        return sum(
            sum(map(_is_site, nodes))
            for nodes in (_nodes(name, source) for name, source in files.items()) if any(map(_takes_express, nodes)))

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        if not self._uses_express(files):
            return ReadResult()
        return with_server(self._servers, repo, "typescript", files, lambda server: self._read(repo, files, config, server))

    @staticmethod
    def _read(repo: str, files: dict[str, str], config: MapConfig, server: LanguageServer | None) -> ReadResult:
        result, project = ReadResult(), _CommonProject(server)
        for name, source in one_by_one(sorted(files.items())):
            if name.endswith(".json"):
                continue
            try:
                root, broken = recover_ts(grammar_of(name), source)
                project.load(name, root)
                result.unread.extend(Unread(repo, name, "parse_error: syntax error", span) for span in broken)
            except ParseFailed as error:
                result.unread.append(Unread(repo, name, f"parse_error: {error}"))
        _Reading(repo, project, config, result).run()
        return result


def _nodes(name: str, source: str) -> list[Node]:
    """The nodes of a file that can have to do with Express."""
    if name.endswith(".json") or "express" not in source:
        return []  # cheap: without the word nothing is taken from the package
    return list(walk(parse_loosely(grammar_of(name), source.encode("utf-8"))))


def _takes_express(node: Node) -> bool:
    """`import .. from 'express'`, `export .. from 'express'`, `require('express')`."""
    if node.type in ("import_statement", "export_statement", "import_require_clause"):
        source = child(node, "source")
        return source is not None and _string(source) == "express"
    return _required(node) == "express"


def _makes_app(node: Node) -> bool:
    """`express()`, `Router()`, `express.Router()`, `require('express')()`."""
    if node.type not in ("call_expression", "new_expression"):
        return False
    made = child(node, "function") or child(node, "constructor")
    return made is not None and (_required(made) == "express" or text(made).rpartition(".")[2] in ("express", "Router"))


def _is_site(node: Node) -> bool:
    """`app.get('/a', ..)`: what a route looks like, to notice a reader that reads too few."""
    function = child(node, "function") if node.type == "call_expression" else None
    if function is None or function.type != "member_expression" or text(child(function, "property")) not in _VERBS:
        return False
    holder = text(child(function, "object")).rpartition(".")[2].lower()
    given = _arguments(node)
    return (holder.endswith(("app", "router")) and len(given) > 1 and given[0].type in ("string", "template_string")
            and text(given[0])[1:2] == "/")


def _exported(target: str) -> str:
    """`a` of `exports.a` and `module.exports.a`; "" for any other target."""
    name = target.removeprefix("module.").removeprefix("exports.")
    written = target in (f"exports.{name}", f"module.exports.{name}")
    return name if written and name and all(c.isalnum() or c == "_" for c in name) else ""


def _required(node: Node | None) -> str:
    """`./orders` of `require('./orders')`"""
    node = _unwrap(node) if node is not None else None
    if node is None or node.type != "call_expression" or _callee(node) != "require":
        return ""
    given = _arguments(node)
    return _string(given[0]) if len(given) == 1 and given[0].type == "string" else ""


class _CommonProject(Project):
    """Follows `require` and `module.exports` as well as `import` and `export`."""

    def _declare(self, scope: Ref, node: Node, found: dict[str, Symbol]) -> None:
        super()._declare(scope, node, found)
        if node.type == "export_statement" or node.type not in ("lexical_declaration", "variable_declaration"):
            return
        for item in named(node):
            if item.type != "variable_declarator" or not (source := _required(child(item, "value"))):
                continue
            target = required(item, "name")
            if target.type == "identifier":
                found[text(target)] = Symbol("import", source=source, name=_WHOLE)
            elif target.type == "object_pattern":
                for part in named(target):
                    if part.type == "shorthand_property_identifier_pattern":
                        found[text(part)] = Symbol("import", source=source, name=text(part))
                    elif part.type == "pair_pattern" and required(part, "value").type == "identifier":
                        found[text(child(part, "value"))] = Symbol("import", source=source, name=text(child(part, "key")))

    def exports(self, name: str) -> dict[str, object]:
        module = self.modules[name]
        if module.exports is not None:
            return module.exports
        found = super().exports(name)
        whole: list[Ref] = []
        for node in named(module.root.node):
            one = named(node)[0] if node.type == "expression_statement" else None
            while one is not None and one.type == "assignment_expression":
                target, value = text(child(one, "left")), required(one, "right")
                last = value
                while last.type == "assignment_expression":  # `exports = module.exports = x`
                    last = required(last, "right")
                if target == _WHOLE:
                    whole.append(module.root.at(last))
                elif part := _exported(target):
                    self._add(found, part, module.root.at(last))
                one = value if value.type == "assignment_expression" else None
        if len(whole) == 1:
            self._add(found, _WHOLE, whole[0])
            if (literal := self.object_literal(whole[0])) is not None:
                for label, value in self.entries(literal)[0].items():
                    self._add(found, label, value)
        if _WHOLE in found:
            found.setdefault("default", found[_WHOLE])
        elif "default" not in found and not whole:
            found.setdefault(_WHOLE, module.root)  # only names are given out; a member finds them
        return found

    @staticmethod
    def _add(found: dict[str, object], name: str, value: Ref) -> None:
        plain = value.node.type in ("identifier", "shorthand_property_identifier")
        found[name] = text(value.node) if plain else value

    def given_by(self, at: Ref, name: str) -> Symbol | None:
        """What `holder.name` is when `holder` stands for a module."""
        node = _unwrap(at.node)
        where, source = at, _required(node)
        if not source and node.type == "identifier" and (found := self.lookup(text(node), at.at(node))) is not None:
            if found.kind == "import" and found.name in (_WHOLE, "*"):
                source = found.source
            elif (given := self.follow(found, at, 0)).kind == "var" and given.ref is not None:
                where, source = given.ref, _required(given.ref.node)  # `exports.orders = require('./orders')`
        return self.follow(Symbol("import", source=source, name=name), where, 0) if source else None


class _Reading:
    def __init__(self, repo: str, project: _CommonProject, config: MapConfig, result: ReadResult) -> None:
        self.repo, self.project, self.config, self.result = repo, project, config.source(repo), result
        self.joined: dict[_Made, list[_Joined]] = {}
        self.given: dict[tuple[tuple[str, int, int], int], set[_Made]] = {}  # (function, parameter) -> what calls pass

    def run(self) -> None:
        calls = [m.root.at(n) for m in self.project.modules.values() for n in walk(m.root.node) if n.type == "call_expression"]
        for _ in range(3):  # a function that is given an app may give it to the next one
            before = sum(map(len, self.given.values()))
            for call in calls:
                self._passes(call)
            if sum(map(len, self.given.values())) == before:
                break
        for call in calls:
            function = _function(call.node)
            if function is not None and function.type == "member_expression" and text(child(function, "property")) == "use":
                self._use(call, call.at(child(function, "object")))
        for call in calls:
            function = _function(call.node)
            if function is not None and function.type == "member_expression" and text(child(function, "property")) in _VERBS:
                self._route(call, call.at(child(function, "object")), text(child(function, "property")))
        self.result.nameless = numbered(self.result.nameless)

    # which app or router an expression means

    def _is_express(self, at: Ref, node: Node, name: str = "") -> bool:
        """`node` stands for the library itself, or for `name` of it."""
        node = _unwrap(node)
        if _required(node) == "express":
            return not name
        if node.type == "member_expression":
            return bool(name) and text(child(node, "property")) == name and self._is_express(at, child(node, "object"))
        if node.type != "identifier":
            return False
        found = self.project.lookup(text(node), at.at(node))
        return found is not None and found.kind == "import" and found.source == "express" \
            and found.name in ((name,) if name else ("default", "*", _WHOLE))

    def _made(self, at: Ref | None, depth: int = 0) -> _Made | None:
        if at is None or depth > _DEPTH:
            return None
        node = _unwrap(at.node)
        if node.type in ("call_expression", "new_expression"):
            function = _function(node) if node.type == "call_expression" else child(node, "constructor")
            if function is None:
                return None
            if self._is_express(at, function, "Router"):
                return _Made(at.at(node).ident, False)
            if node.type == "call_expression" and self._is_express(at, function):
                return _Made(at.at(node).ident, True)
            if source := _required(node):
                return self._of_symbol(self.project.follow(Symbol("import", source=source, name=_WHOLE), at, 0), at, depth)
            if node.type == "call_expression" and function.type == "member_expression" \
                    and text(child(function, "property")) in (*_VERBS, "use") and _arguments(node):
                return self._made(at.at(child(function, "object")), depth + 1)  # `Router().use(a)` gives the router back
            inner = self._function(at.at(function)) if node.type == "call_expression" else None
            results = list(self._results(inner)) if inner is not None else []
            return self._made(results[0], depth + 1) if len(results) == 1 else None
        if node.type == "identifier":
            return self._of_symbol(self.project.resolve(text(node), at.at(node)), at.at(node), depth)
        if node.type == "member_expression":
            holder, name = at.at(child(node, "object")), text(child(node, "property"))
            if text(holder.node) == "this":
                cls = self.project.enclosing_class(at)
                member = self.project.member_of_class(cls, name) if cls is not None else None
                return self._made(member[1], depth + 1) if member is not None and member[0] == "value" else None
            if (given := self.project.given_by(holder, name)) is not None:
                return self._of_symbol(given, at, depth)
            literal = self.project.object_literal(holder)
            return self._made(self.project.entries(literal)[0].get(name), depth + 1) if literal is not None else None
        return None

    def _of_symbol(self, found: Symbol | None, at: Ref, depth: int) -> _Made | None:
        if found is None or found.ref is None:
            return None
        if found.kind == "var":
            if found.owner is not None and at.node.type == "identifier" and self.project.assignments(found.owner, text(at.node)):
                return None  # it may be another one by then
            return self._made(found.ref, depth + 1)
        if found.kind == "param" and found.owner is not None:
            passed = self.given.get((found.owner.ident, found.index), set())
            return next(iter(passed)) if len(passed) == 1 else None
        return None

    @staticmethod
    def _results(function: Ref) -> Iterator[Ref]:
        body = child(function.node, "body")
        if body is None:
            return
        if body.type != "statement_block":
            yield function.at(body)
            return
        stack = list(named(body))
        while stack:
            node = stack.pop()
            if node.type == "return_statement" and named(node):
                yield function.at(named(node)[0])
            elif node.type not in _FUNCTIONS:
                stack += named(node)

    def _function(self, at: Ref, depth: int = 0) -> Ref | None:
        """The function of this repository that an expression names, also through `require`."""
        node = _unwrap(at.node)
        if depth > _DEPTH:
            return None
        found: Symbol | None = None
        if source := _required(node):
            found = self.project.follow(Symbol("import", source=source, name=_WHOLE), at, 0)
        elif node.type == "member_expression":
            found = self.project.given_by(at.at(child(node, "object")), text(child(node, "property")))
        if found is not None and found.ref is not None:
            return found.ref if found.kind == "func" else self._function(found.ref, depth + 1) if found.kind == "var" else None
        return self.project.function_of(at)

    def _passes(self, call: Ref) -> None:
        """Remember an app that is given to a function: `require('./routes')(app)`."""
        given = _arguments(call.node)
        found = [(i, made) for i, one in enumerate(given) if (made := self._made(call.at(one))) is not None]
        callee = _function(call.node)
        function = self._function(call.at(callee)) if found and callee is not None else None
        if function is not None:
            for index, made in found:
                self.given.setdefault((function.ident, index), set()).add(made)

    # how they are put together

    def _texts(self, at: Ref) -> list[str] | None:
        """One address or a list of them; None when one is not a plain text."""
        node = _unwrap(at.node)
        found = [literal_text(self.project.value(at.at(n))) for n in (named(node) if node.type == "array" else [node])]
        return None if node.type == "regex" or None in found else [one for one in found if one is not None]

    def _use(self, call: Ref, holder: Ref) -> None:
        if (listed := self._from_table(call)) is not None:
            for prefix, child_made in listed:
                self.joined.setdefault(child_made, []).append(_Joined(self._made(holder), prefix))
            return
        given = [call.at(n) for one in _arguments(call.node) for n in (named(one) if one.type == "array" else [one])]
        children = [(i, made) for i, one in enumerate(given) if (made := self._made(one)) is not None]
        if not children:
            return
        prefixes = self._prefixes(call.at(_arguments(call.node)[0]))
        parent = self._made(holder)
        for _, made in children:
            self.joined.setdefault(made, []).extend(_Joined(parent, prefix) for prefix in prefixes)

    def _from_table(self, call: Ref) -> list[tuple[str | None, _Made]] | None:
        """`[{ path, route }, ..].forEach((one) => router.use(one.path, one.route))`"""
        given = [_unwrap(n) for n in _arguments(call.node)]
        if len(given) != 2 or any(n.type != "member_expression" for n in given):
            return None
        names = {text(child(n, "object")) for n in given}
        found = self.project.lookup(names.pop(), call) if len(names) == 1 else None
        each = found.owner.node.parent.parent if found is not None and found.kind == "param" and found.owner is not None else None
        function = _function(each) if each is not None and each.type == "call_expression" else None
        if found is None or function is None or function.type != "member_expression" or text(child(function, "property")) != "forEach" or found.index:
            return None
        rows = self._rows(call.at(child(function, "object")))
        if rows is None:
            return None
        listed: list[tuple[str | None, _Made]] = []
        for row in rows:
            literal = self.project.object_literal(row)
            entries = self.project.entries(literal)[0] if literal is not None else {}
            front, to = (entries.get(text(child(n, "property"))) for n in given)
            if (made := self._made(to)) is not None:
                texts = self._texts(front) if front is not None else None
                listed += [(text_, made) for text_ in texts or (None,)]
        return listed

    def _rows(self, at: Ref) -> list[Ref] | None:
        node = _unwrap(at.node)
        if node.type == "identifier":
            found = self.project.resolve(text(node), at)
            at = found.ref if found is not None and found.kind == "var" and found.ref is not None else at
            node = _unwrap(at.node)
        return [at.at(n) for n in named(node)] if node.type == "array" else None

    def _prefixes(self, first: Ref) -> list[str | None]:
        """The addresses that the first argument of `use` gives; [""] when it is a handler or a router."""
        node = _unwrap(first.node)
        members = [first.at(n) for n in named(node)] if node.type == "array" else [first]
        if any(self._made(m) is not None or self._function(m) is not None for m in members):
            return [""]
        if node.type == "call_expression":  # `cors()` makes a handler, `join(..)` an address
            return [None] if any(w in _callee(node).lower() for w in _GIVES_TEXT) else [""]
        return list(self._texts(first) or (None,))

    def _fronts(self, made: _Made, seen: tuple[_Made, ...] = ()) -> set[str | None]:
        """Every address under which an app or router answers; None for one that is not known."""
        if made in seen or len(seen) > _DEPTH:
            return {None}
        if not made.app and (declared := self.config.file_prefixes.get(made.ident[0])) is not None:
            return {declared}
        joined = self.joined.get(made, [])
        if not joined:
            return {self.config.prefix or "" if made.app else None}
        found: set[str | None] = set()
        for one in joined:
            above = self._fronts(one.parent, (*seen, made)) if one.parent is not None else {None}
            found |= {None if a is None or one.prefix is None else f"{a}/{one.prefix}" for a in above}
        return found

    # routes

    def _route(self, call: Ref, holder: Ref, method: str) -> None:
        verb, given = _VERBS[method], [call.at(n) for n in _arguments(call.node)]
        chain = self._chain(holder)
        if chain is not None:
            holder, given = call.at(child(_function(chain.node), "object")), [call.at(_arguments(chain.node)[0]), *given]
        made = self._made(holder)
        if made is not None:
            self._register(call, verb)
        if len(given) < 2:
            return  # `app.get('name')` reads a setting
        paths = self._texts(given[0])
        # Whatever stands around them, such as `asyncHandler(..)` or a list, is a part of the route.
        inline = [found for one in given[1:] for found in outermost(one.node, _FUNCTIONS)]
        nameless = tuple((call.file, *point(found)) for found in inline)
        if made is None:
            name = text(_unwrap(holder.node)).rpartition(".")[2]
            if name.lower().endswith(_NAMED_SO) and paths and all(p.startswith("/") for p in paths):
                self._register(call, verb)
                self._gap("unknown_router", call, verb, paths[0], name)
                self._name(call, inline)
            return
        self._name(call, inline)
        if paths is None:
            self._gap("path_not_literal", call, verb)
            return
        handler = self._handler(given[-1])
        if handler is None:
            self._gap("handler_unresolved", call, verb, paths[0], text(_unwrap(given[-1].node)))
            return
        name = handler.name
        before, elsewhere = self._before(call, given[1:])
        nameless = (*(made for made in elsewhere if made not in nameless), *nameless)
        if handler.made not in nameless:
            self._written_elsewhere(call, handler)
            nameless = nameless if handler.file else (*nameless, handler.made)
        at = self._lines(call, chain)
        for front in sorted(self._fronts(made), key=str):
            for written in paths:
                path = colon_segments(f"{front}/{written}") if front is not None else None
                if path is None:
                    self._gap("unmapped_route_prefix" if front is None else "path_parameter_not_one_part", call, verb, written, name)
                    continue
                route = Route(self.repo, call.file, at[0], verb, path, name, ordered=True, lines=at, handler_file=handler.file,
                              handler_lines=handler.lines, nameless=nameless, before=before)
                if route not in self.result.routes:
                    self.result.routes.append(route)

    def _before(self, call: Ref, given: list[Ref]) -> tuple[tuple[Before, ...], list[tuple[str, int, int]]]:
        """The functions that a route names before its handler, and where those of them begin that have no name of their own."""
        flat = [one.at(node) for one in given for node in _each(one.node)]
        found: list[Before] = []
        elsewhere = []
        for one in flat[:-1]:
            if _unwrap(one.node).type == "call_expression":
                found.append(Before(text(_unwrap(one.node))))
                continue
            if _unwrap(one.node).type not in ("identifier", "member_expression"):
                continue  # written here, or made by a call
            function = self._handler(one)
            if function is None:
                found.append(Before(text(_unwrap(one.node))))
                continue
            self._written_elsewhere(call, function)
            if function.file:
                found.append(Before(function.name, function.file, function.lines))
            else:
                elsewhere.append(function.made)
        return tuple(dict.fromkeys(found)), elsewhere

    def _written_elsewhere(self, call: Ref, function: _Handler) -> None:
        """Keep the name of a function that the route takes and that is not written in it."""
        name = function.name if function.file else name_of(registration(call.node, None, _FUNCTIONS))
        self.result.nameless.append(
            Nameless(self.repo, *function.made, name, function.lines if function.file else function.itself, bool(function.file)))

    def _name(self, call: Ref, functions: list[Node]) -> None:
        self.result.nameless += [Nameless(self.repo, call.file, *point(one), name_of(registration(call.node, one, _FUNCTIONS)), lines(one)) for one in functions]

    def _register(self, call: Ref, verb: str) -> None:
        holder = text(child(_function(call.node), "object"))
        self.result.registered.append(
            Registration(call.file, _site_line(call), verb, holder if holder and all(c.isalnum() or c in "_$." for c in holder) else ""))

    @staticmethod
    def _chain(holder: Ref) -> Ref | None:
        """The call `x.route('/a')` at the front of `x.route('/a').get(f).post(g)`."""
        node = _unwrap(holder.node)
        while node.type == "call_expression" and (function := _function(node)) is not None and function.type == "member_expression":
            name = text(child(function, "property"))
            if name == "route" and len(_arguments(node)) == 1:
                return holder.at(node)
            if name not in _VERBS:
                return None
            node = _unwrap(child(function, "object"))
        return None

    @staticmethod
    def _lines(call: Ref, chain: Ref | None) -> Lines:
        """The lines of this route alone, not those of the calls before it in a chain."""
        first, last = lines(call.node)
        return (required(_unwrap(required(call.node, "function")), "property").start_point[0] + 1, last) if chain is not None else (first, last)

    def _handler(self, at: Ref, depth: int = 0) -> _Handler | None:
        node = _unwrap(at.node)
        if node.type == "array" and named(node):
            return self._handler(at.at(named(node)[-1]), depth)
        if node.type in _FUNCTIONS:
            return _Handler("closure", (at.file, *point(node)), lines(node))
        if node.type == "call_expression" and depth < 3:
            function, given = _unwrap(required(node, "function")), _arguments(node)
            if function.type == "member_expression" and text(child(function, "property")) == "bind":
                return self._handler(at.at(child(function, "object")), depth + 1)
            if len(given) == 1 and any(w in _callee(node).lower() for w in _WRAPS):
                return self._handler(at.at(given[0]), depth + 1)
            return None
        found = self._function(at.at(node))
        if found is None:
            return self._wrapped(at.at(node), depth)
        made = (found.file, *point(found.node))
        name, where = enclosing_function(found.at(child(found.node, "body") or found.node))
        if not name:  # `exports.list = (request, response) => ..`
            holder = found.node.parent
            if holder is None or holder.type != "assignment_expression":
                return _Handler("closure", made, lines(found.node))
            name, where = text(child(holder, "left")).rpartition(".")[2], lines(holder)
        return _Handler(name, made, lines(found.node), found.file, where)

    def _wrapped(self, at: Ref, depth: int) -> _Handler | None:
        """`const list = catchAsync(async (request, response) => ..)`"""
        if at.node.type == "member_expression":
            found = self.project.given_by(at.at(child(at.node, "object")), text(child(at.node, "property")))
        else:
            found = self.project.resolve(text(at.node), at) if at.node.type == "identifier" else None
        if found is None or found.kind != "var" or found.ref is None or depth > 3:
            return None
        inner = self._handler(found.ref, depth + 1)
        if inner is None or inner.file:
            return inner
        holder = found.ref.node.parent
        label = child(holder, "name") or child(holder, "left") if holder is not None else None
        return replace(inner, name=text(label).rpartition(".")[2], file=found.ref.file, lines=lines(holder)) if label is not None else inner

    def _gap(self, reason: str, call: Ref, verb: str, path: str = "", detail: str = "") -> None:
        first, last = lines(call.node)
        gap = Gap("route", reason, self.repo, call.file, first, verb, path, detail, line_end=last)
        if gap not in self.result.gaps:
            self.result.gaps.append(gap)

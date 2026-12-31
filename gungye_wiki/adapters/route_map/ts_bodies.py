"""Bodies in TypeScript: NestJS handlers, Express and Next.js handlers with a written type, and requests.

Of a request, the answer has a type when the call has a type argument, or when what is made of
`json()` or `.data` is given one; the body has one when the variable or parameter handed over has.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, lines, named, parse, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import (
    _FUNCTIONS, Project, Ref, Request, _arguments, _callee, _function, _site_line, _unwrap, grammar_of, script_of,
)
from gungye_wiki.adapters.route_map.ts_types import Out, Rule, Type, Types, annotated, called, decorators, imported, shown
from gungye_wiki.domain.bodies import REQUEST, RESPONSE, Body, BodyField, OpenBody
from gungye_wiki.domain.route_map import Call, Lines, Route
from gungye_wiki.ports.lsp import LanguageServer

_NEST = "@nestjs/common"
_BODILESS = ("GET", "HEAD", "OPTIONS", "DELETE")
_HARMLESS = frozenset({"whitelist", "transform", "forbidNonWhitelisted", "transformOptions", "forbidUnknownValues", "stopAtFirstError", "errorHttpStatusCode"})
_WITH_DATA = ("post", "put", "patch")
_ANSWERS = {"AxiosResponse": "axios", "NextResponse": "next/server"}
_DEPTH = 12


@dataclass(frozen=True)
class _Flow:
    """Where a value goes: to a written type, or out of the function around it."""

    type: Type | None = None
    returned_by: tuple[str, int, int] | None = None  # the function it leaves
    raw: bool = False  # what goes out is still the whole answer, not its body


@dataclass(frozen=True)
class _Sent:
    """What a call sends: an expression with a type of its own, nothing, or something not known."""

    kind: str  # typed | none | open
    ref: Ref | None = None
    type: Type | None = None


@dataclass
class _App:
    """What the start of a NestJS app says about every body."""

    pipes: list[Ref] = field(default_factory=list)  # `new ValidationPipe(..)` for all handlers
    apps: int = 0
    serializes: bool = False


def _enclosing(at: Ref) -> Ref | None:
    node = at.node.parent
    while node is not None and node.type not in _FUNCTIONS:
        node = node.parent
    return at.at(node) if node is not None else None


def _type_arguments(at: Node) -> list[Node]:
    holder = child(at, "type_arguments")
    return named(holder) if holder is not None else []


class TsBodies:
    def __init__(self, repo: str, files: dict[str, str], server: LanguageServer | None = None) -> None:
        self.repo, self.project = repo, Project(server)
        for name, source in files.items():
            grammar = grammar_of(name)
            if name.endswith(".vue"):
                source, grammar = script_of(source)
            try:
                self.project.load(name, parse(grammar, source))
            except ParseFailed:
                continue  # what is asked of it becomes an open place
        self.types = Types(repo, self.project)
        self._app: _App | None = None

    def _body(self, side: str, at: Type | None, where: Ref, detail: str, rule: Rule | None = None) -> Body | None:
        """The body of one written type; None when that says there is none."""
        out = Out()
        if at is None:
            out.gap(where, (), detail)
            return Body(side, "", (), tuple(out.open))
        if self.types.items(at, (), rule or Rule(side), out).kind == "void":
            return None
        return Body(side, shown(at.ref.node), tuple(out.fields), tuple(out.open))

    # ---- routes --------------------------------------------------------------

    def of_route(self, route: Route) -> tuple[Body, ...]:
        handler = self._handler(route.handler_file, route.handler_lines) if route.handler_file else self._handler(route.file, (route.line, route.line))
        if handler is None:
            where = route.handler_lines if route.handler_file else route.lines
            there = OpenBody(route.handler_file or route.file, *where, (), "the handler was not read")
            return tuple(Body(side, "", (), (there,)) for side in (REQUEST, RESPONSE))
        nest = handler.node.type == "method_definition" and any(
            imported(self.project, d, called(d))[0] == _NEST for d in decorators(handler) if called(d))
        found = self._nest(route, handler) if nest else self._plain(route, handler)
        return tuple(b for b in found if b is not None)

    def _handler(self, file: str, where: Lines) -> Ref | None:
        """The outermost function that begins on the first of these lines, else the one around them."""
        module = self.project.modules.get(file)
        if module is None:
            return None
        every = [n for n in walk(module.root.node) if n.type in _FUNCTIONS]
        begins = [n for n in every if where[0] <= lines(n)[0] <= where[1] and lines(n)[1] <= max(where)]
        around = [n for n in every if lines(n)[0] <= where[0] <= lines(n)[1]]
        found = begins[:1] or around[-1:]
        return module.root.at(found[0]) if found else None

    # NestJS

    def _started(self) -> _App:
        if self._app is None:
            self._app = _App()
            for module in self.project.modules.values():
                for node in walk(module.root.node):
                    at = module.root.at(node)
                    if node.type == "call_expression" and _callee(node) == "NestFactory.create":
                        self._app.apps += 1
                    elif node.type == "call_expression" and _callee(node).endswith((".useGlobalPipes", ".useGlobalInterceptors")):
                        self._global(at, self._app)
                    elif node.type == "identifier" and text(node) in ("APP_PIPE", "APP_INTERCEPTOR") and node.parent.type == "pair":
                        self._app.apps += 2  # given as a provider: which class it is, is not followed
        return self._app

    def _global(self, call: Ref, app: _App) -> None:
        for one in _arguments(call.node):
            if one.type != "new_expression":
                app.apps += 2  # something else that may change a body
                continue
            name = text(child(one, "constructor"))
            if imported(self.project, call, name) == (_NEST, "ValidationPipe"):
                app.pipes.append(call.at(one))
            elif _callee(call.node).endswith("Pipes"):
                app.apps += 2
            app.serializes = app.serializes or imported(self.project, call, name) == (_NEST, "ClassSerializerInterceptor")

    def _pipe(self, handler: Ref, body: Ref) -> dict[str, str] | None:
        """The options of the `ValidationPipe` that surely checks this body; None without one."""
        cls = handler.node.parent.parent
        near = [n for d in (body, *(m for at in (handler, handler.at(cls)) for m in decorators(at) if called(m) == "UsePipes"))
                for n in _arguments(d.node) if n.type != "string"]
        found = [handler.at(n) for n in near if "ValidationPipe" in (text(n), text(child(n, "constructor")) if n.type == "new_expression" else "")
                 and imported(self.project, handler, "ValidationPipe")[0] == _NEST]
        app = self._started()
        if len(found) < len(near):
            return None  # another pipe may put something in place of an empty value
        if not found and app.apps == 1 and len(app.pipes) == 1:
            found = app.pipes
        if len(found) != 1:
            return None
        given = _arguments(found[0].node) if found[0].node.type == "new_expression" else []
        if not given:
            return {}
        literal = self.project.object_literal(found[0].at(given[0]))
        if literal is None:
            return None
        entries, spreads = self.project.entries(literal)
        return None if spreads or not entries.keys() <= _HARMLESS else {k: text(v.node) for k, v in entries.items()}

    def _nest(self, route: Route, handler: Ref) -> Iterator[Body | None]:
        marked = [(handler.at(p), d) for p in self.project.parameters(handler) for d in decorators(handler.at(p))
                  if imported(self.project, d, called(d))[0] == _NEST]
        bodies = [(p, d) for p, d in marked if called(d) == "Body"]
        out, shapes = Out(), []
        for parameter, mark in bodies:
            kind, given = annotated(parameter.node), _arguments(mark.node)
            pipe = self._pipe(handler, mark)
            at = Type(parameter.at(kind)) if kind is not None else None
            shapes.append(shown(kind) if kind is not None else "")
            path = (text(given[0])[1:-1],) if given and given[0].type == "string" else ()
            if at is None:
                out.gap(parameter, path, text(child(parameter.node, "pattern")))
                continue
            meant = self.types.meaning(at)
            if path:
                symbol = f"{text(child(handler.node, 'name'))}.{path[0]}"
                nullable = None if meant.kind == "open" else meant.null or meant.missing or parameter.node.type == "optional_parameter"
                out.fields.append(BodyField(self.repo, parameter.file, *lines(parameter.node), symbol, path, shown(at.ref.node), nullable))
            rule = Rule(REQUEST, False, pipe is not None and meant.kind == "items", pipe is not None and pipe.get("transform") == "true")
            self.types.items(at, path, rule, out)
        if bodies:
            yield Body(REQUEST, ", ".join(shapes), tuple(out.fields), tuple(out.open))
        elif route.verb not in _BODILESS and (whole := [p for p, d in marked if called(d) in ("Req", "Request", "UploadedFile", "UploadedFiles")]):
            yield self._body(REQUEST, None, whole[0], text(child(whole[0].node, "pattern")))
        kind = annotated(handler.node, "return_type")
        own = any(called(d) in ("Res", "Response") for _, d in marked)
        cls = handler.node.parent.parent
        serializes = self._started().serializes or any(
            called(d) == "UseInterceptors" and "ClassSerializerInterceptor" in [text(a) for a in _arguments(d.node)]
            for at in (handler, handler.at(cls)) for d in decorators(at))
        yield self._body(RESPONSE, Type(handler.at(kind)) if kind is not None and not own else None, handler,
                         text(required(handler.node, "name")), Rule(RESPONSE, transformed=serializes))

    # Express and Next.js

    def _plain(self, route: Route, handler: Ref) -> Iterator[Body | None]:
        parameters = self.project.parameters(handler)
        kinds = [annotated(p) for p in parameters]
        incoming, answer = self._express(handler, kinds)
        taken = self._typed_reading(handler, parameters[0]) if incoming is None and parameters else None
        if (incoming or taken) is not None:
            yield self._body(REQUEST, incoming or taken, handler, "")
        elif route.verb not in _BODILESS:
            yield self._body(REQUEST, None, handler, "no type is written for its body")
        if answer is None:
            answer = self._answer_type(handler, annotated(handler.node, "return_type"), ("NextResponse",))
        yield self._body(RESPONSE, answer, handler, "no type is written for its answer")

    def _of_library(self, at: Ref, node: Node | None, name: str, module: str, number: int) -> Type | None:
        """The type argument `number` of a type that a library exports."""
        if node is None or node.type != "generic_type":
            return None
        given = _type_arguments(node)
        if imported(self.project, at, shown(required(node, "name"))) != (module, name) or len(given) <= number:
            return None
        return Type(at.at(given[number]))

    def _express(self, handler: Ref, kinds: list[Node | None]) -> tuple[Type | None, Type | None]:
        """(type of the body, type of the answer) that the parameters or the variable around the function say."""
        first, second = [*kinds, None, None][:2]
        incoming = self._of_library(handler, first, "Request", "express", 2)
        answer = self._of_library(handler, second, "Response", "express", 0) or self._of_library(handler, second, "NextApiResponse", "next", 0)
        around = handler.node.parent
        if around is not None and around.type == "variable_declarator" and not any(kinds):
            kind = annotated(around)
            incoming = incoming or self._of_library(handler, kind, "RequestHandler", "express", 2)
            answer = answer or self._of_library(handler, kind, "RequestHandler", "express", 1)
        return incoming, answer

    def _typed_reading(self, handler: Ref, parameter: Node) -> Type | None:
        """The one type given to `req.body` or `await req.json()` in the handler."""
        pattern = child(parameter, "pattern") or parameter
        found: dict[str, Type] = {}
        for node in walk(required(handler.node, "body")):
            if node.type != "member_expression" or not self._means(handler.at(required(node, "object")), pattern):
                continue
            name = text(required(node, "property"))
            source = node if name == "body" else node.parent if name == "json" and node.parent.type == "call_expression" else None
            if source is not None and (kind := self._flow(handler.at(source), False).type) is not None:
                found[shown(kind.ref.node)] = kind
        return next(iter(found.values())) if len(found) == 1 else None

    def _answer_type(self, at: Ref, node: Node | None, names: tuple[str, ...]) -> Type | None:
        """`T` of `Promise<NextResponse<T>>`, for the named types of a library."""
        while node is not None and node.type == "generic_type" and shown(required(node, "name")) == "Promise" and _type_arguments(node):
            node = _type_arguments(node)[0]
        return next((t for n in names if (t := self._of_library(at, node, n, _ANSWERS[n], 0)) is not None), None)

    # ---- where a value goes ----------------------------------------------------

    def _written(self, at: Ref, kind: Node, raw: bool) -> Type | None:
        """The type of the body in a type that is written for a value; `raw`: for the whole answer."""
        if raw:
            return self._answer_type(at, kind, ("AxiosResponse",))
        while kind.type == "generic_type" and shown(required(kind, "name")) == "Promise" and len(_type_arguments(kind)) == 1:
            kind = _type_arguments(kind)[0]
        return Type(at.at(kind)) if text(kind) not in ("unknown", "any", "const") else None

    def _flow(self, at: Ref, raw: bool, depth: int = 0) -> _Flow:
        node = at.node
        while (above := node.parent) is not None and depth < _DEPTH:
            kind = above.type
            if kind in ("parenthesized_expression", "non_null_expression", "await_expression"):
                node = above
            elif kind in ("as_expression", "satisfies_expression"):
                if (found := self._written(at, named(above)[-1], raw)) is not None:
                    return _Flow(found)
                node = above
            elif kind == "member_expression" and child(above, "object") == node:
                name, use = text(required(above, "property")), above.parent
                if raw and name == "data":
                    node, raw = above, False
                elif raw and name == "json" and use.type == "call_expression":
                    node, raw = use, False
                elif name == "then" and use.type == "call_expression" and _arguments(use):
                    return self._then(at, use, raw, depth)
                else:
                    return _Flow()
            elif kind == "variable_declarator":
                return self._variable(at, above, raw, depth)
            elif kind == "return_statement" or kind == "arrow_function" and child(above, "body") == node:
                return self._leaves(at, node, raw, depth)
            else:
                return _Flow()
        return _Flow()

    def _leaves(self, at: Ref, node: Node, raw: bool, depth: int) -> _Flow:
        """A value that a function gives back."""
        function = _enclosing(at.at(node))
        if function is None:
            return _Flow()
        told = annotated(function.node, "return_type")
        if told is not None and (found := self._written(function, told, raw)) is not None:
            return _Flow(found)
        holder = function.node.parent
        if holder.type == "arguments" and _callee(holder.parent).endswith(".then") and named(holder)[0] == function.node:
            return self._flow(at.at(holder.parent), raw, depth + 1)
        return _Flow(None, function.ident if told is None or raw else None, raw)

    def _then(self, at: Ref, call: Node, raw: bool, depth: int) -> _Flow:
        """`.then((answer) => ...)`: the value goes on as the parameter."""
        function = _arguments(call)[0]
        parameters = self.project.parameters(at.at(function)) if function.type in _FUNCTIONS else []
        if len(parameters) != 1:
            return _Flow()
        kind, pattern = annotated(parameters[0]), child(parameters[0], "pattern") or parameters[0]
        if kind is not None and (found := self._written(at, kind, raw)) is not None:
            return _Flow(found)
        return self._uses(at, required(function, "body"), pattern, raw, depth) if pattern.type == "identifier" else _Flow()

    def _variable(self, at: Ref, declarator: Node, raw: bool, depth: int) -> _Flow:
        kind, name = annotated(declarator), required(declarator, "name")
        if kind is not None and (found := self._written(at, kind, raw)) is not None:
            return _Flow(found)
        function = _enclosing(at.at(declarator))
        if kind is not None and not raw or name.type != "identifier" or function is None:
            return _Flow()
        return self._uses(at, required(function.node, "body"), name, raw, depth)

    def _means(self, use: Ref, name: Node) -> bool:
        """Whether a name stands for the variable or parameter declared at `name`, and not for another one that is called the same."""
        found = self.project.lookup(text(use.node), use) if text(use.node) == text(name) else None
        if found is None or found.ref is None:
            return False
        holder = found.ref.node if found.kind == "param" else found.ref.node.parent
        return holder.start_byte <= name.start_byte < holder.end_byte

    def _uses(self, at: Ref, scope: Node, name: Node, raw: bool, depth: int) -> _Flow:
        """The one type that every use of a variable leads to, as far as one has a type."""
        found: dict[str, _Flow] = {}
        for node in walk(scope):
            if node.type == "identifier" and node.start_byte != name.start_byte and self._means(at.at(node), name):
                flow = self._flow(at.at(node), raw, depth + 1)
                if flow.type is not None or flow.returned_by is not None:
                    found[shown(flow.type.ref.node) if flow.type is not None else f"{flow.returned_by} {flow.raw}"] = flow
        return next(iter(found.values())) if len(found) == 1 else _Flow()

    # ---- requests ----------------------------------------------------------------

    def of_call(self, call: Call) -> tuple[Body, ...]:
        module = self.project.modules.get(call.file)
        sites = [module.root.at(n) for n in walk(module.root.node) if n.type == "call_expression"
                 and _site_line(module.root.at(n)) == call.line] if module is not None else []
        sites = [s for s in sites if len(self.project.requests(s)) == 1]
        if len(sites) != 1:
            there = OpenBody(call.file, call.line, call.line_end or call.line, (), "the request was not read")
            return tuple(Body(side, "", (), (there,)) for side in (REQUEST, RESPONSE) if side == RESPONSE or call.verb not in _BODILESS)
        site, request = sites[0], self.project.requests(sites[0])[0]
        found: list[Body | None] = []
        sent = self._sent(site, request, 0)
        if sent.kind == "typed" and sent.type is not None:
            found.append(self._body(REQUEST, sent.type, site, "", Rule(REQUEST, sent=True)))
        elif sent.kind == "open":
            found.append(self._body(REQUEST, None, sent.ref or site, "no type is written for what is sent"))
        flow = self._answered(site, request, 0)
        found.append(self._body(RESPONSE, flow.type, site, "no type is written for the answer"))
        return tuple(b for b in found if b is not None)

    def _inside(self, site: Ref) -> tuple[Ref, Request] | None:
        """(the function of this repository that a call goes to, the one request in it that it fills)."""
        function = _function(site.node)
        wrapper = self.project.function_of(site.at(function)) if function is not None else None
        found = self.project.templates(wrapper) if wrapper is not None else []
        return (wrapper, found[0]) if wrapper is not None and len(found) == 1 else None

    def _answered(self, site: Ref, request: Request, depth: int) -> _Flow:
        """The type of the answer of a request that is sent here or in the function called here."""
        if self.project.primitive(site) is not None:
            given = _type_arguments(site.node)
            if given and request.client.kind in ("axios", "angular"):
                return _Flow(Type(site.at(given[0])))
            return self._flow(site, request.client.kind in ("fetch", "axios"))
        inside = self._inside(site)
        if inside is None or depth > _DEPTH:
            return _Flow()
        wrapper, inner = inside
        flow = self._answered(inner.site, inner, depth + 1)
        if flow.type is None:
            return self._flow(site, flow.raw) if flow.returned_by == wrapper.ident else _Flow()
        holder = child(wrapper.node, "type_parameters")
        names = [text(child(p, "name")) for p in named(holder)] if holder is not None else []
        given = _type_arguments(site.node)
        if not names:
            return flow
        if len(given) == len(names):
            return _Flow(Type(flow.type.ref, {**flow.type.given, **dict(zip(names, (Type(site.at(g)) for g in given)))}))
        if shown(flow.type.ref.node) not in names:
            return flow
        told = annotated(wrapper.node, "return_type")
        whole = self._written(wrapper, told, False) if told is not None else None
        return self._flow(site, False) if whole is not None and shown(whole.ref.node) == shown(flow.type.ref.node) else _Flow()

    # what is sent

    def _entry(self, options: Ref, name: str) -> tuple[bool, Ref | None]:
        """(whether it is certain, the value of an option)."""
        literal = self.project.object_literal(options)
        if literal is None:
            return False, None
        entries, spreads = self.project.entries(literal)
        return name in entries or not spreads, entries.get(name)

    def _stringified(self, options: Ref) -> tuple[bool, Ref | None]:
        """`order` of `{ body: JSON.stringify(order) }`."""
        sure, value = self._entry(options, "body")
        if value is None:
            return sure, None
        node = _unwrap(value.node)
        given = _arguments(node) if node.type == "call_expression" and _callee(node) == "JSON.stringify" else []
        return (True, value.at(given[0])) if len(given) == 1 else (False, None)

    def _handed_options(self, wrapper: Ref, inner: Ref, site: Ref) -> tuple[bool, Ref | None]:
        """What `fetch(url, options)` or `fetch(url, { ...options, more })` in a wrapper sends of the options given to the wrapper here."""
        args, own = _arguments(site.node), _arguments(inner.node)
        if len(own) < 2 or self.project.primitive(inner) is None or any(a.type == "spread_element" for a in args):
            return False, None
        node = _unwrap(own[1])
        if node.type == "object":
            entries, spreads = self.project.entries(inner.at(node))
            if "body" in entries or len(spreads) != 1:
                return False, None
            node = _unwrap(spreads[0].node)
        found = self.project.lookup(text(node), inner.at(node)) if node.type == "identifier" else None
        if found is None or found.kind != "param" or found.scope.ident != wrapper.ident or self.project.assignments(wrapper, text(node)):
            return False, None
        return self._stringified(site.at(args[found.index])) if found.index < len(args) else (True, None)

    def _expression(self, site: Ref, request: Request) -> tuple[bool, Ref | None]:
        """(whether it is certain, the expression that a plain request sends)."""
        args, kind = _arguments(site.node), request.client.kind
        function = _function(site.node)
        method = text(child(function, "property")) if function is not None and function.type == "member_expression" else ""
        if kind == "fetch":
            if len(args) < 2:
                return True, None
            return self._stringified(site.at(args[1]))
        if kind in ("axios", "angular") and method in _WITH_DATA:
            return True, site.at(args[1]) if len(args) > 1 else None
        if method == "delete" and len(args) == 1:
            return True, None
        if kind == "axios" and args:
            return self._entry(site.at(args[0] if method in ("request", "") and len(args) == 1 else args[-1]), "data") if (
                method in ("request", "", "delete") and _unwrap(args[-1]).type == "object") else (method in ("get", "head", "options"), None)
        return method in ("get", "head", "options"), None

    def _sent(self, site: Ref, request: Request, depth: int) -> _Sent:
        if self.project.primitive(site) is not None:
            sure, value = self._expression(site, request)
            if value is None or value.node.type in ("null", "undefined"):
                return _Sent("none" if sure else "open", site)
            kind = self._type_of(value)
            return _Sent("typed", value, kind) if kind is not None else _Sent("open", value)
        inside = self._inside(site)
        if inside is None or depth > _DEPTH:
            return _Sent("open", site)
        wrapper, inner = inside
        if inner.client.kind == "fetch" and (handed := self._handed_options(wrapper, inner.site, site))[0]:
            sure_type = self._type_of(handed[1]) if handed[1] is not None else None
            return _Sent("none" if handed[1] is None else "typed" if sure_type is not None else "open", handed[1] or site, sure_type)
        sent = self._sent(inner.site, inner, depth + 1)
        if sent.kind == "none" or sent.ref is None:
            return sent
        # A parameter of the wrapper: what is handed over here has the narrower type.
        node = _unwrap(sent.ref.node)
        found = self.project.lookup(text(node), sent.ref.at(node)) if node.type == "identifier" else None
        if found is None or found.kind != "param" or found.scope.ident != wrapper.ident:
            return sent
        args = _arguments(site.node)
        if any(a.type == "spread_element" for a in args):
            return _Sent("open", site)
        if found.index >= len(args):
            return _Sent("none" if child(found.declared.node, "value") is None else "open", site)
        given = site.at(args[found.index])
        kind = self._type_of(given)
        if kind is not None:
            return _Sent("typed", given, kind)
        names = [text(child(p, "name")) for p in named(child(wrapper.node, "type_parameters") or wrapper.node.children[0]) if child(p, "name") is not None]
        open_type = sent.type is None or shown(sent.type.ref.node) in names or self.types.meaning(sent.type).kind == "open"
        return _Sent("open", given) if open_type else sent

    def _type_of(self, at: Ref, depth: int = 0) -> Type | None:
        """The type that is written for an expression."""
        node = at.node
        while node.type in ("parenthesized_expression", "non_null_expression"):
            node = named(node)[0]
        if depth > _DEPTH:
            return None
        if node.type in ("as_expression", "satisfies_expression"):
            return self._written(at, named(node)[-1], False)
        if node.type == "new_expression" and required(node, "constructor").type == "identifier":
            return Type(at.at(required(node, "constructor")))
        if node.type not in ("identifier", "shorthand_property_identifier"):
            return None
        found = self.project.lookup(text(node), at.at(node))
        if found is None or found.kind not in ("param", "var") or found.ref is None:
            return None
        if found.kind == "param":
            kind = annotated(found.ref.node)
            return Type(found.ref.at(kind)) if kind is not None else None
        kind = annotated(found.ref.node.parent) if found.ref.node.parent.type == "variable_declarator" else None
        return Type(found.ref.at(kind)) if kind is not None else self._type_of(found.ref, depth + 1)


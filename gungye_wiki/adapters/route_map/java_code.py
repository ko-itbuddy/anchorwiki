"""Types, values and beans of a Java source, as far as its text or the language server settles them."""

from __future__ import annotations

from collections.abc import Collection, Iterator

from gungye_wiki.adapters.route_map.backend import Spot, placeholders, variables
from gungye_wiki.adapters.route_map.spring_routes import _annotation_nodes, _arguments, _Java, _simple
from gungye_wiki.adapters.route_map.syntax import Node, lines, named, text, walk, required
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_values import OPAQUE, Value, lit
from gungye_wiki.domain.signs import at_humps, begins_with

_WEB = "org.springframework.web."
REST_TEMPLATE = _WEB + "client.RestTemplate"
REST_CLIENT = _WEB + "client.RestClient"
WEB_CLIENT = _WEB + "reactive.function.client.WebClient"
_BUILDERS = {
    "org.springframework.boot.web.client.RestTemplateBuilder": REST_TEMPLATE,
    "org.springframework.boot.restclient.RestTemplateBuilder": REST_TEMPLATE,
    REST_CLIENT + ".Builder": REST_CLIENT,
    WEB_CLIENT + ".Builder": WEB_CLIENT,
}
_URI = _WEB + "util.UriComponentsBuilder"
_CLASSES = ("class_declaration", "interface_declaration", "record_declaration", "enum_declaration")
_METHODS = ("method_declaration", "constructor_declaration", "compact_constructor_declaration")
_DEPTH = 20


def invocations(root: Node) -> Iterator[Node]:
    return (n for n in walk(root) if n.type == "method_invocation")


def args(call: Node) -> list[Node]:
    holder = child(call, "arguments")
    return named(holder) if holder is not None else []


def label(call: Node) -> str:
    return text(child(call, "name"))


def around(node: Node, kinds: Collection[str]) -> Node | None:
    node = node.parent
    while node is not None and node.type not in kinds:
        node = node.parent
    return node


def kebab(name: str) -> str:
    """`baseUrl` -> `base-url`, the form Spring compares setting names in."""
    return at_humps(name, "-").lower()


class JavaCode(_Java):
    """`_Java` and what clients and queues need: types of receivers, text values, beans."""

    def __init__(self, server) -> None:  # noqa: ANN001 - LanguageServer | None
        super().__init__(server)
        self._imports: dict[str, tuple[dict[str, str], list[str], str]] = {}
        self._types: dict[str, set[str]] = {}  # package -> types the source declares in it
        self._beans: list[tuple[str, Node]] | None = None

    def load(self, name: str, root: Node) -> None:
        super().load(name, root)
        single: dict[str, str] = {}
        wild: list[str] = []
        package = ""
        for node in named(root):
            if node.type == "package_declaration":
                package = text(named(node)[-1])
            elif node.type == "import_declaration" and "static" not in [c.type for c in node.children]:
                full = text(next(n for n in named(node) if n.type in ("scoped_identifier", "identifier")))
                if any(c.type == "asterisk" for c in node.children):
                    wild.append(full)
                else:
                    single[full.rpartition(".")[2]] = full
        self._imports[name] = single, wild, package
        self._types.setdefault(package, set()).update(text(child(n, "name")) for n in walk(root) if n.type in _CLASSES)

    # ---- types -------------------------------------------------------------

    def full(self, file: str, written: str, wanted: Collection[str]) -> str:
        """The one of `wanted` that a type name stands for in this file, else ""."""
        written = written.partition("<")[0].strip()
        if written in wanted:
            return written
        head, _, rest = written.partition(".")
        single, wild, package = self._imports[file]
        tail = f".{rest}" if rest else ""
        if head in single:
            found = single[head] + tail
        elif head in self._types.get(package, ()):
            return ""
        else:
            found = next((f"{p}.{head}{tail}" for p in wild if f"{p}.{head}{tail}" in wanted), "")
        return found if found in wanted else ""

    def variable(self, file: str, name: Node) -> tuple[str, Node] | None:
        """(file, declarator or parameter) of a variable: the server's answer, else the scopes around it."""
        for place in self.declared(file, name):
            found = self.node_at(place)
            return (place.file, found) if found is not None else None
        wanted, node = text(name), name
        while node.parent is not None:
            before, node = node, node.parent
            if node.type in ("block", "constructor_body", "switch_block_statement_group"):
                for item in named(node):
                    if item.start_byte >= before.start_byte:
                        break
                    if item.type == "local_variable_declaration":
                        for one in named(item):
                            if one.type == "variable_declarator" and text(child(one, "name")) == wanted:
                                return file, one
            elif node.type == "lambda_expression":
                given = child(node, "parameters")
                if given is not None and any(n.type == "identifier" and text(n) == wanted for n in walk(given)):
                    return file, given
            elif node.type in _METHODS and (holder := child(node, "parameters")) is not None:
                for one in named(holder):
                    if child(one, "name") is not None and text(child(one, "name")) == wanted:
                        return file, one
            elif node.type in ("enhanced_for_statement", "catch_clause", "for_statement", "resource",
                               "try_with_resources_statement", "instanceof_expression"):
                if any(n.type == "identifier" and text(n) == wanted and n.parent.type in (
                        "enhanced_for_statement", "catch_formal_parameter", "resource", "variable_declarator")
                       for n in walk(node) if n.start_byte < before.start_byte):
                    return None
            elif node.type in ("class_body", "record_declaration"):
                if (own := self._field(node, wanted)) is not None:
                    return file, own
                if node.type == "class_body" and child(node.parent, "superclass") is not None:
                    return None  # it may be inherited
        return None

    @staticmethod
    def _field(body: Node, wanted: str) -> Node | None:
        for item in named(body):
            for one in named(item) if item.type == "field_declaration" else ():
                if one.type == "variable_declarator" and text(child(one, "name")) == wanted:
                    return one
        return None

    @staticmethod
    def _type_node(declared: Node) -> Node | None:
        return child(declared.parent if declared.type == "variable_declarator" else declared, "type")

    def _name_in(self, node: Node) -> Node | None:
        """The name to look up in `x` or `this.x`."""
        if node.type == "identifier":
            return node
        if node.type == "field_access" and required(node, "object").type == "this":
            return child(node, "field")
        return None

    def _named(self, file: str, node: Node) -> tuple[str, Node] | None:
        name = self._name_in(node)
        if name is None:
            return None
        if node.type == "identifier" or self.declared(file, name):
            return self.variable(file, name)
        cls = around(node, ("class_body",))
        found = self._field(cls, text(name)) if cls is not None else None
        return (file, found) if found is not None else None

    def kind(self, file: str, node: Node, wanted: Collection[str], depth: int = 0) -> str:
        """The one of `wanted` that is the type of an expression; "" when that is not certain."""
        if depth > _DEPTH:
            return ""
        if node.type == "parenthesized_expression":
            return self.kind(file, named(node)[0], wanted, depth + 1)
        if node.type in ("object_creation_expression", "cast_expression"):
            return self.full(file, text(child(node, "type")), wanted)
        if (found := self._named(file, node)) is not None:
            where, declared = found
            written = self._type_node(declared)
            if written is None:
                return ""
            if text(written) == "var" and (value := child(declared, "value")) is not None:
                return self.kind(where, value, wanted, depth + 1)
            return self.full(where, text(written), wanted)
        if node.type != "method_invocation":
            return ""
        holder = child(node, "object")
        if holder is None:
            method = self.method(file, node)
            return self.full(method[0], text(child(method[1], "type")), wanted) if method is not None else ""
        made = _BUILDERS.get(self._builder(file, node, depth), "") if label(node) == "build" else ""
        if not made and label(node) == "create":
            made = self.full(file, text(holder), (REST_CLIENT, WEB_CLIENT))
        return made if made in wanted else ""

    def _builder(self, file: str, node: Node, depth: int) -> str:
        """Type of the builder a chain of calls starts from."""
        while node.type == "method_invocation" and child(node, "object") is not None:
            holder = child(node, "object")
            if label(node) == "builder" and (made := self.full(file, text(holder), (REST_CLIENT, WEB_CLIENT))):
                return made + ".Builder"
            node = holder
        return self.kind(file, node, _BUILDERS, depth + 1)

    def method(self, file: str, call: Node) -> tuple[str, Node] | None:
        """Declaration of a method that is called: by the server, else the only one of the class around."""
        for place in self.declared(file, child(call, "name")):
            found = self.node_at(place)
            return (place.file, found) if found is not None and found.type == "method_declaration" else None
        cls = around(call, ("class_body",))
        if child(call, "object") is not None or cls is None:
            return None
        found = [m for m in named(cls) if m.type == "method_declaration" and text(child(m, "name")) == label(call)]
        return (file, found[0]) if len(found) == 1 else None

    # ---- values ------------------------------------------------------------

    def value(self, file: str, node: Node, depth: int = 0) -> Value:
        """What a text expression is made of; see `ts_values`."""
        if depth > _DEPTH:
            return OPAQUE
        again = depth + 1
        if node.type == "string_literal":
            return lit("".join(text(c) for c in node.named_children))
        if node.type in ("parenthesized_expression", "cast_expression"):
            return self.value(file, named(node)[-1], again)
        if node.type == "binary_expression" and text(child(node, "operator")) == "+":
            return self.value(file, child(node, "left"), again) + self.value(file, child(node, "right"), again)
        if node.type == "decimal_integer_literal":
            return lit(text(node))
        if (found := self._named(file, node)) is not None:
            return self._held(*found, again)
        if node.type in ("identifier", "field_access"):
            constant = self.literal(file, node)
            return lit(constant) if constant is not None else (("value", text(node)),) if node.type == "identifier" else OPAQUE
        if node.type == "method_invocation":
            return self._made(file, node, again)
        return OPAQUE

    def _held(self, file: str, declared: Node, depth: int) -> Value:
        name = text(child(declared, "name")) if child(declared, "name") is not None else ""
        holder = declared.parent if declared.type == "variable_declarator" else declared
        if (setting := self._setting(file, holder)) is not None:
            return setting
        value = child(declared, "value") if declared.type == "variable_declarator" else None
        scope = around(declared, ("class_body",) if holder.type == "field_declaration" else (*_METHODS, "class_body"))
        given = self.assigned(scope, name, holder.type == "field_declaration") if scope is not None else []
        if value is not None:
            return self.value(file, value, depth) if not given else (("value", name),)
        if holder.type == "field_declaration":
            return self.value(file, given[0], depth) if len(given) == 1 else OPAQUE
        return (("value", name),)

    def _setting(self, file: str, holder: Node) -> Value | None:
        """`@Value("${key}")` on a field or a parameter."""
        modifiers = _annotation_nodes(holder)
        for node in modifiers:
            if _simple(node) == "Value" and _arguments(node):
                written = self.literal(file, _arguments(node)[0][1][0])
                return placeholders(written) if written is not None else OPAQUE
        return None

    @staticmethod
    def assigned(scope: Node, name: str, is_field: bool) -> list[Node]:
        """Right sides of the assignments to a variable in its scope."""
        names = {f"this.{name}"} if is_field else {name}
        found = []
        for node in walk(scope):
            if node.type != "assignment_expression":
                continue
            left = text(child(node, "left"))
            if left in names:
                found.append(child(node, "right"))
            elif is_field and left == name:
                method = around(node, _METHODS)
                given = child(method, "parameters") if method is not None else None
                if given is None or not any(text(child(p, "name") or p) == name for p in named(given)):
                    found.append(child(node, "right"))
        return found

    def _made(self, file: str, node: Node, depth: int) -> Value:
        holder, given, name = child(node, "object"), args(node), label(node)
        written = text(holder) if holder is not None else ""
        if written == "String" and name == "format" and given:
            return self._formatted(file, self.value(file, given[0], depth), given[1:], depth)
        if name == "formatted" and holder is not None:
            return self._formatted(file, self.value(file, holder, depth), given, depth)
        if written == "URI" and name == "create" and len(given) == 1:
            return self.value(file, given[0], depth)
        if holder is not None and (built := self._uri(file, node, None, depth)) is not None:
            return built
        found = self.method(file, node)
        if found is None:
            return OPAQUE
        where, method = found
        cls = around(method, ("class_declaration", "record_declaration"))
        if cls is not None and not given:  # a getter of a settings class
            for mark in _annotation_nodes(cls):
                if _simple(mark) == "ConfigurationProperties":
                    prefix = next((self.literal(where, v[0]) for k, v in _arguments(mark) if k in ("value", "prefix")), None)
                    part = next((name[len(w):] for w in ("get", "is") if name != w and begins_with(name, (w,))), name)
                    return (("name", f"{prefix}.{kebab(part[:1].lower() + part[1:])}"),) if prefix else OPAQUE
        body = child(method, "body")
        returned = [n for n in walk(body) if n.type == "return_statement" and named(n)] if body is not None else []
        if len(returned) == 1 and not given and len(named(body)) == 1:
            return self.value(where, named(returned[0])[0], depth)
        return OPAQUE

    def _formatted(self, file: str, pattern: Value, given: list[Node], depth: int) -> Value:
        if len(pattern) != 1 or pattern[0][0] != "lit":
            return OPAQUE
        parts = pattern[0][1].replace("%d", "%s").split("%s")
        if len(parts) != len(given) + 1 or any("%" in p for p in parts):
            return OPAQUE
        found: Value = lit(parts[0])
        for node, after in zip(given, parts[1:]):
            found += self.value(file, node, depth) + lit(after)
        return found

    def _uri(self, file: str, node: Node, builder: str | None, depth: int) -> Value | None:
        """A chain on `UriComponentsBuilder`, or on the parameter `builder` of `uri(b -> ..)`."""
        chain = []
        while node.type == "method_invocation":
            chain.append((label(node), args(node)))
            node = child(node, "object")
            if node is None:
                return None
        chain.reverse()
        if builder is not None:
            if node.type != "identifier" or text(node) != builder:
                return None
            found: Value = ()
        elif chain[0][0] in ("fromHttpUrl", "fromUriString") and self.full(file, text(node), (_URI,)):
            found = self.value(file, chain[0][1][0], depth) if chain[0][1] else OPAQUE
            chain = chain[1:]
        else:
            return None
        for name, given in chain:
            if name == "path" and len(given) == 1:
                found += self.value(file, given[0], depth)
            elif name == "pathSegment":
                for one in given:
                    found += lit("/") + self.value(file, one, depth)
            elif name not in ("queryParam", "queryParams", "queryParamIfPresent", "query", "build", "buildAndExpand",
                              "encode", "toUriString", "toUri", "toString", "uriVariables", "expand"):
                return OPAQUE
        return found

    def url(self, file: str, node: Node) -> Value:
        """A URL argument; `{id}` in it is a variable."""
        if node.type == "lambda_expression":
            parameter, body = child(node, "parameters"), required(node, "body")
            if body.type == "block" or parameter is None:
                return OPAQUE
            built = self._uri(file, body, text(parameter).strip("()"), 0)
            return variables(built) if built is not None else OPAQUE
        return variables(self.value(file, node))

    # ---- beans and the base URL of a client ---------------------------------

    def beans(self) -> list[tuple[str, Node]]:
        if self._beans is None:
            self._beans = [
                (file, n) for file, root in self.roots.items() for n in walk(root)
                if n.type == "method_declaration" and any(_simple(a) == "Bean" for a in _annotation_nodes(n))]
        return self._beans

    def bean(self, file: str, declared: Node, type_name: str) -> tuple[str, Node] | None:
        """The @Bean method that fills a variable: the only one of its type, or the one of its name."""
        holder = declared.parent if declared.type == "variable_declarator" else declared
        qualifier = next((
            self.literal(file, _arguments(a)[0][1][0]) for a in _annotation_nodes(holder)
            if _simple(a) == "Qualifier" and _arguments(a)), None)
        found = [(f, m) for f, m in self.beans() if self.full(f, text(child(m, "type")), (type_name,))]
        if len(found) > 1 or qualifier is not None:
            if qualifier is None and any(_simple(a) == "Primary" for _, m in found for a in _annotation_nodes(m)):
                return None
            wanted = qualifier or text(child(declared, "name"))
            found = [(f, m) for f, m in found if wanted in self._bean_names(f, m)]
        return found[0] if len(found) == 1 else None

    def _bean_names(self, file: str, method: Node) -> set[str]:
        mark = next(a for a in _annotation_nodes(method) if _simple(a) == "Bean")
        given = {self.literal(file, v) or "" for k, vs in _arguments(mark) if k in ("value", "name") for v in vs}
        return given or {text(child(method, "name"))}

    @staticmethod
    def returned(method: Node) -> Node | None:
        body = child(method, "body")
        found = [n for n in walk(body) if n.type == "return_statement"] if body is not None else []
        return named(found[0])[0] if len(found) == 1 and named(found[0]) else None

    def base(self, file: str, node: Node, type_name: str, depth: int = 0) -> Value | None:
        """Base URL of a client: None = it has none, OPAQUE = not certain."""
        if depth > _DEPTH:
            return OPAQUE
        if node.type == "parenthesized_expression":
            return self.base(file, named(node)[0], type_name, depth + 1)
        if node.type == "object_creation_expression":
            return None if type_name == REST_TEMPLATE and not args(node) else OPAQUE
        if (found := self._named(file, node)) is not None:
            return self._base_of(*found, type_name, depth + 1)
        if node.type != "method_invocation":
            return OPAQUE
        if label(node) == "create" and self.full(file, text(child(node, "object")), (type_name,)):
            return self.value(file, args(node)[0]) if args(node) else None
        if label(node) == "build":
            return self._built(file, node, type_name)
        method = self.method(file, node)
        inner = self.returned(method[1]) if method is not None else None
        return self.base(method[0], inner, type_name, depth + 1) if method is not None and inner is not None else OPAQUE

    def _built(self, file: str, node: Node, type_name: str) -> Value | None:
        while node.type == "method_invocation" and child(node, "object") is not None:
            if label(node) in ("baseUrl", "rootUri") and len(args(node)) == 1:
                return self.value(file, args(node)[0])
            if label(node) == "uriBuilderFactory" or label(node) == "uriTemplateHandler":
                return OPAQUE
            if label(node) == "builder" and self.full(file, text(child(node, "object")), (type_name,)):
                return None
            node = child(node, "object")
        return OPAQUE  # a builder from elsewhere may have a base already

    def _base_of(self, file: str, declared: Node, type_name: str, depth: int) -> Value | None:
        name = text(child(declared, "name")) if child(declared, "name") is not None else ""
        holder = declared.parent if declared.type == "variable_declarator" else declared
        value = child(declared, "value") if declared.type == "variable_declarator" else None
        is_field = holder.type == "field_declaration"
        scope = around(declared, ("class_body",) if is_field else (*_METHODS, "class_body"))
        given = self.assigned(scope, name, is_field) if scope is not None else []
        made = [value, *given] if value is not None else given
        if len(made) > 1:
            return OPAQUE
        if made:
            return self.base(file, made[0], type_name, depth)
        method = around(declared, _METHODS)
        injected = is_field or (method is not None and (
            method.type != "method_declaration" or any(_simple(a) == "Bean" for a in _annotation_nodes(method))))
        found = self.bean(file, declared, type_name) if injected else None
        inner = self.returned(found[1]) if found is not None else None
        return self.base(found[0], inner, type_name, depth) if found is not None and inner is not None else OPAQUE

    # ---- places ------------------------------------------------------------

    def spot(self, repo: str, file: str, node: Node, at: Node | None = None) -> Spot:
        """The statement of `node` and the named method around it."""
        names: list[str] = []
        where = (0, 0)
        inside: Node | None = node
        while inside is not None:
            if inside.type in _METHODS and not names:
                names.append(text(child(inside, "name")))
                where = lines(inside)
            elif inside.type in _CLASSES and where != (0, 0):
                names.append(text(child(inside, "name")))
            elif inside.type == "object_creation_expression" and names:
                names, where = [], (0, 0)  # a method of an anonymous class: the method around it counts
            inside = inside.parent
        target = at or node
        first = target.start_point.row + 1
        return Spot(repo, file, first, lines(node)[1], ".".join(reversed(names)), where,
                    column=target.start_point.column)

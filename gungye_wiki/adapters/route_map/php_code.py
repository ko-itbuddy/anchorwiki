"""Names, types and values of a PHP source, as far as its text settles them."""

from __future__ import annotations

from collections.abc import Collection

from gungye_wiki.adapters.route_map.backend import Spot
from gungye_wiki.adapters.route_map.laravel_routes import _arguments, _array, _string
from gungye_wiki.adapters.route_map.syntax import Node, lines, named, text, walk, required
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_values import OPAQUE, Value, lit
from gungye_wiki.domain.signs import is_word
from gungye_wiki.ports.lsp import LanguageServer

FUNCTIONS = ("method_declaration", "function_definition", "anonymous_function", "arrow_function",
             "anonymous_function_creation_expression")
CLASSES = ("class_declaration", "trait_declaration", "enum_declaration", "interface_declaration")
_CALLS = ("member_call_expression", "nullsafe_member_call_expression", "scoped_call_expression")
_DEPTH = 20


def around(node: Node, kinds: Collection[str]) -> Node | None:
    node = node.parent
    while node is not None and node.type not in kinds:
        node = node.parent
    return node


def label(call: Node) -> str:
    return text(child(call, "name"))


def chain(node: Node) -> tuple[list[tuple[str, list[Node], Node]], Node]:
    """((name, arguments, node) of `a()->b()->c()` from the left, what it starts from).

    A static call `X::a()` is the first link and the start is the name `X`.
    """
    found = []
    while node.type in _CALLS[:2]:
        found.append((label(node), _arguments(node), node))
        node = child(node, "object")
    if node.type == "scoped_call_expression":
        found.append((label(node), _arguments(node), node))
        node = child(node, "scope")
    return found[::-1], node


class PhpCode:
    def __init__(self, server: LanguageServer | None = None) -> None:
        self._server = server
        self.roots: dict[str, Node] = {}
        self._imports: dict[str, tuple[dict[str, str], str]] = {}
        self.classes: dict[str, tuple[str, Node]] = {}  # full name -> declaration
        self._defaults: dict[str, str | None] = {}  # `config` key -> literal default in config/*.php

    def load(self, name: str, root: Node) -> None:
        self.roots[name] = root
        space = next((text(child(n, "name")) for n in walk(root) if n.type == "namespace_definition"), "")
        found: dict[str, str] = {}
        for node in walk(root):
            if node.type != "namespace_use_declaration":
                continue
            group = next((n for n in named(node) if n.type == "namespace_use_group"), None)
            front = text(named(node)[0]).strip("\\") + "\\" if group is not None else ""
            for clause in named(group if group is not None else node):
                if clause.type not in ("namespace_use_clause", "namespace_use_group_clause"):
                    continue
                written = named(clause)[0]
                found[text(child(clause, "alias") or written).rsplit("\\", 1)[-1]] = front + text(written).lstrip("\\")
        self._imports[name] = found, space
        for node in walk(root):
            if node.type in CLASSES and child(node, "name") is not None:
                self.classes[f"{space}\\{text(child(node, 'name'))}".lstrip("\\")] = name, node
        folder, _, stem = f"/{name}".removesuffix(".php").rpartition("/")
        if folder.endswith("/config") and name.endswith(".php") and is_word(stem, "_-"):
            for node in walk(root):
                if node.type == "return_statement" and named(node):
                    self._settings(named(node)[0], stem)

    def _settings(self, node: Node, path: str) -> None:
        items = _array(node)
        if items is not None:
            for item in items:
                if len(item) == 2 and (key := _string(item[0])) is not None:
                    self._settings(item[1], f"{path}.{key}")
            return
        value = _string(node)
        if value is None and node.type == "function_call_expression" and text(child(node, "function")) == "env":
            given = _arguments(node)
            value = _string(given[1]) if len(given) > 1 else None
        self._defaults[path] = value if path not in self._defaults else None

    def default(self, value: Value) -> str | None:
        """What the source itself gives the setting that `value` is."""
        return self._defaults.get(value[0][1]) if len(value) == 1 and value[0][0] == "name" else None

    def full(self, file: str, node: Node) -> str:
        """Full name of a class as PHP resolves it in this file."""
        if node.type not in ("name", "qualified_name", "named_type", "relative_scope"):
            return ""
        written = text(node)
        if written.startswith("\\"):
            return written[1:]
        if written in ("self", "static", "parent"):
            cls = around(node, CLASSES)
            return self.name_of(file, cls) if cls is not None and written != "parent" else ""
        imports, space = self._imports[file]
        head, slash, rest = written.partition("\\")
        return imports[head] + slash + rest if head in imports else f"{space}\\{written}".lstrip("\\")

    def name_of(self, file: str, cls: Node) -> str:
        return f"{self._imports[file][1]}\\{text(child(cls, 'name'))}".lstrip("\\") if child(cls, "name") else ""

    # ---- variables ---------------------------------------------------------

    def _declared(self, file: str, name: Node) -> tuple[str, Node] | None:
        """Where the server says a member that the class itself does not have is declared."""
        places = self._server.definition(file, *name.start_point) if self._server is not None else []
        if len(places) != 1 or places[0].file not in self.roots:
            return None
        at = places[0].row, places[0].column
        return places[0].file, self.roots[places[0].file].descendant_for_point_range(at, at)

    def inherited(self, file: str, node: Node) -> tuple[str, list[Node]] | None:
        """The property of a parent or a trait, and everything that class gives it."""
        found = self._declared(file, child(node, "name"))
        if found is None:
            return None
        cls = around(found[1], CLASSES)
        own = around(node, CLASSES)
        name = text(child(node, "name"))
        given = self._given(cls, name) if cls is not None and cls != own else []
        return (found[0], given) if given else None

    def sources(self, node: Node) -> list[Node] | None:
        """Everything that gives a variable or a `$this->property` its value: right sides and
        declarations; None when some of it cannot be seen."""
        if node.type == "variable_name":
            return self._local(node)
        if node.type != "member_access_expression" or text(child(node, "object")) != "$this":
            return None
        cls, name = around(node, CLASSES), text(child(node, "name"))
        return self._given(cls, name) if cls is not None else None

    @staticmethod
    def _given(cls: Node, name: str) -> list[Node]:
        found = []
        for item in walk(child(cls, "body")):
            if item.type == "property_element" and text(named(item)[0]) == f"${name}":
                given = child(item, "default_value")
                if given is not None and text(given).lower() != "null":
                    found.append(given)
            elif item.type == "property_promotion_parameter" and text(child(item, "name")) == f"${name}":
                found.append(item)
            elif item.type in ("assignment_expression", "augmented_assignment_expression") and \
                    text(child(item, "left")) == f"$this->{name}":
                found.append(child(item, "right") if item.type == "assignment_expression" else item)
        return found

    @staticmethod
    def _local(node: Node) -> list[Node] | None:
        scope, name = around(node, FUNCTIONS), text(node)
        root = scope
        if root is None:
            root = node
            while root.parent is not None:
                root = root.parent
        found = []
        holder = child(scope, "parameters") if scope is not None else None
        for one in named(holder) if holder is not None else ():
            if text(child(one, "name") or one) == name:
                found.append(one)
        for item in walk(root):
            if item.type == "assignment_expression" and text(child(item, "left")) == name \
                    and around(item, FUNCTIONS) == scope:
                found.append(child(item, "right"))
            elif item.type in ("augmented_assignment_expression", "foreach_statement", "by_ref", "list_literal",
                               "update_expression", "global_declaration", "static_variable_declaration") and any(
                    n.type == "variable_name" and text(n) == name for part in named(item)[:3] for n in walk(part)
                    if part.type != "compound_statement") and around(item, FUNCTIONS) == scope:
                return None
        if not found and scope is not None and scope.type not in ("method_declaration", "function_definition"):
            uses = next((n for n in named(scope) if n.type == "anonymous_function_use_clause"), None)
            if scope.type == "arrow_function" or (uses is not None and name in [text(n) for n in named(uses)]):
                outer = around(scope, (*FUNCTIONS, "program"))
                if outer is not None:
                    return PhpCode._from(outer, name)
        return found

    @staticmethod
    def _from(scope: Node, name: str) -> list[Node] | None:
        """The same variable in the function around a closure."""
        for item in walk(scope):
            if item.type == "assignment_expression" and text(child(item, "left")) == name \
                    and (around(item, FUNCTIONS) or item) in (scope, item):
                return PhpCode._local(child(item, "left"))
        holder = child(scope, "parameters")
        found = [p for p in named(holder) if text(child(p, "name") or p) == name] if holder is not None else []
        return found or None

    def made(self, node: Node, depth: int = 0) -> Node | None:
        """The one expression or parameter a variable stands for."""
        if depth > _DEPTH:
            return None
        while node.type == "parenthesized_expression":
            node = named(node)[0]
        if node.type not in ("variable_name", "member_access_expression"):
            return node
        found = self.sources(node)
        if found is None or len(found) != 1:
            return None
        return self.made(found[0], depth + 1)

    # ---- values ------------------------------------------------------------

    def value(self, file: str, node: Node, depth: int = 0) -> Value:
        if depth > _DEPTH:
            return OPAQUE
        again = depth + 1
        if (written := _string(node)) is not None:
            return lit(written)
        if node.type in ("string", "encapsed_string"):
            found: Value = ()
            for part in named(node):
                found += lit(text(part)) if part.type == "string_content" else self.value(file, part, again)
            return found
        if node.type == "parenthesized_expression":
            return self.value(file, named(node)[0], again)
        if node.type == "integer":
            return lit(text(node))
        if node.type == "binary_expression" and text(child(node, "operator")) == ".":
            return self.value(file, child(node, "left"), again) + self.value(file, child(node, "right"), again)
        if node.type == "function_call_expression":
            return self._called(file, node, again)
        if node.type == "class_constant_access_expression":
            return self._constant(file, node, again)
        if node.type in ("variable_name", "member_access_expression"):
            shown = text(node).lstrip("$").replace("$this->", "").replace("this->", "")
            found_in = self.sources(node)
            if node.type == "member_access_expression" and found_in is None:
                return (("value", shown),) if required(node, "object").type == "variable_name" else OPAQUE
            if not found_in and node.type == "member_access_expression" and (more := self.inherited(file, node)) is not None:
                file, found_in = more
            if found_in and len(found_in) == 1 and found_in[0].type not in (
                    "simple_parameter", "property_promotion_parameter", "variadic_parameter"):
                return self.value(file, found_in[0], again)
            return (("value", shown),)
        return OPAQUE

    def _called(self, file: str, node: Node, depth: int) -> Value:
        name, given = text(child(node, "function")).lstrip("\\"), _arguments(node)
        if name in ("config", "env") and given and (key := _string(given[0])) is not None:
            return (("name", key),)
        if name in ("rtrim", "trim", "strval") and given and (len(given) == 1 or _string(given[1]) == "/"):
            return self.value(file, given[0], depth)
        if name in ("urlencode", "rawurlencode"):
            return (("value", "encoded"),)
        if name == "sprintf" and given and (pattern := _string(given[0])) is not None:
            parts = pattern.replace("%d", "%s").split("%s")
            if len(parts) == len(given) and not any("%" in p for p in parts):
                found = lit(parts[0])
                for one, after in zip(given[1:], parts[1:]):
                    found += self.value(file, one, depth) + lit(after)
                return found
        return OPAQUE

    def _constant(self, file: str, node: Node, depth: int) -> Value:
        parts = named(node)
        if len(parts) != 2:
            return OPAQUE
        owner = self.classes.get(self.full(file, parts[0]))
        if (found := self._declared(file, parts[1])) is not None:
            cls = around(found[1], CLASSES)
            owner = (found[0], cls) if cls is not None else None
        if owner is None:
            return OPAQUE
        for item in walk(owner[1]):
            if item.type == "const_element" and text(named(item)[0]) == text(parts[1]):
                return self.value(owner[0], named(item)[-1], depth)
        return OPAQUE

    def spot(self, repo: str, file: str, node: Node, at: Node | None = None) -> Spot:
        names: list[str] = []
        where = (0, 0)
        inside: Node | None = node
        while inside is not None:
            if inside.type in ("method_declaration", "function_definition") and not names:
                names.append(text(child(inside, "name")))
                where = lines(inside)
            elif inside.type in CLASSES and names:
                names.append(text(child(inside, "name")))
            inside = inside.parent
        return Spot(repo, file, (at or node).start_point.row + 1, lines(node)[1], ".".join(reversed(names)), where)

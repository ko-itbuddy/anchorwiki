"""Tables used by PHP code: Eloquent models, Laravel's `DB` and the SQL text given to it.

A class name is resolved by its namespace and `use` lines. A model counts only when it extends
Eloquent's and names its `$table`: the plural that Laravel would derive is shown, not used.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from kagkit.adapters.route_map.syntax import Node, ParseFailed, grammar_version, lines, named, parse, text, walk
from kagkit.adapters.route_map.syntax import field as child
from kagkit.adapters.table_access.sql import VERSION as SQL_VERSION
from kagkit.adapters.table_access.sql import hole, looks_like_sql, read_sql
from kagkit.domain.db_schema import TableName
from kagkit.domain.table_access import DEFAULT_BASE, READ, WRITE, Access, Spot, TableUse, Unsure

_MODELS = frozenset({
    "Illuminate\\Database\\Eloquent\\Model", "Illuminate\\Database\\Eloquent\\Relations\\Pivot",
    "Illuminate\\Foundation\\Auth\\User",
})
_DB = frozenset({"Illuminate\\Support\\Facades\\DB", "DB"})
_SQL_CALLS = {
    **dict.fromkeys("select selectOne selectFromWriteConnection scalar cursor".split(), READ),
    **dict.fromkeys("insert update delete statement affectingStatement unprepared".split(), WRITE),
}
_WRITES = frozenset("""insert insertOrIgnore insertGetId insertUsing update upsert updateOrInsert delete forceDelete truncate
    increment decrement incrementEach decrementEach create createQuietly createMany forceCreate destroy restore save saveQuietly
    saveOrFail updateQuietly touch push""".split())
_BOTH = frozenset("firstOrCreate updateOrCreate createOrFirst".split())
_READS = frozenset("""get first firstOrFail firstWhere firstOr firstOrNew find findOrFail findMany findOr findOrNew all pluck
    value sole count exists doesntExist max min sum avg average paginate simplePaginate cursorPaginate cursor chunk chunkById
    each eachById lazy lazyById implode fresh refresh""".split())
# Static calls of a model that touch no rows.
_NO_ROWS = frozenset("""factory observe withoutEvents unguard reguard preventLazyLoading shouldBeStrict withoutTimestamps
    creating created updating updated saving saved deleting deleted retrieved booted boot addGlobalScope morphMap make
    resolveRelationUsing preventsLazyLoading getModel""".split())
_JOINS = frozenset("join leftJoin rightJoin crossJoin from".split())
_SUBQUERIES = frozenset("joinSub leftJoinSub rightJoinSub fromSub fromRaw union unionAll whereHas orWhereHas with load joinRelationship".split())
_SITES = re.compile(r"\bDB::(?:table|select|insert|update|delete|statement|connection)\b|extends\s+(?:Model|Authenticatable|Pivot)\b")
_ALIAS = re.compile(r"\s+(?:as\s+)?\w+\s*$", re.IGNORECASE)
_CLASS_NODES = ("class_declaration", "trait_declaration", "interface_declaration", "enum_declaration")
_ROUTINES = ("method_declaration", "function_definition")


@dataclass
class _Class:
    path: str
    node: Node
    qualname: str
    full_name: str
    parent: str  # full name; "" when it extends nothing

    def property(self, name: str) -> Node | None:
        """The declaration of `$name` in the class itself."""
        for member in named(child(self.node, "body")):
            if member.type == "property_declaration":
                for part in named(member):
                    if part.type == "property_element" and text(child(part, "name")) == f"${name}":
                        return part
        return None

    def has_method(self, name: str) -> bool:
        body = named(child(self.node, "body"))
        return any(m.type == "method_declaration" and text(child(m, "name")) == name for m in body)


@dataclass
class _File:
    path: str
    root: Node
    namespace: str = ""
    uses: dict[str, str] = field(default_factory=dict)  # lower-case alias -> full name


@dataclass(frozen=True)
class _Model:
    table: TableName | None
    base: str = DEFAULT_BASE
    why: str = ""


@dataclass
class _Around:
    file: _File
    owner: _Class | None
    name: str
    kind: str
    lines: tuple[int, int]
    node: Node


def _parts(node: Node) -> str:
    return "".join(text(node).split()).lstrip("\\")


def _string(node: Node | None) -> str | None:
    if node is not None and node.type in ("string", "encapsed_string") and all(
            c.type in ("string_content", "escape_sequence") for c in node.named_children):
        return "".join(text(c) for c in node.named_children)
    return None


def _given(call: Node) -> list[Node]:
    holder = child(call, "arguments")
    return [named(a)[-1] for a in named(holder) if a.type == "argument" and named(a)] if holder is not None else []


def plural_guess(name: str) -> str:
    """The table Laravel would most likely derive: a hint for whoever decides, never a link."""
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()
    if re.search(r"[^aeiou]y$", words):
        return words[:-1] + "ies"
    return words + ("es" if re.search(r"(s|x|z|ch|sh)$", words) else "s")


class PhpTableReader:
    name = "php-tables"
    version = f"1+{grammar_version('tree-sitter-php')}+{SQL_VERSION}"

    def language(self, rel_path: str) -> str | None:
        return "php" if rel_path.endswith(".php") and not rel_path.endswith(".blade.php") else None

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(len(_SITES.findall(t)) for t in files.values())

    def read(self, files: dict[str, str]) -> TableUse:
        return _Source(files).use


class _Source:
    def __init__(self, files: dict[str, str]) -> None:
        self.use = TableUse()
        self.files: list[_File] = []
        self.classes: dict[str, list[_Class]] = {}
        self.used_text: set[tuple[str, int]] = set()
        for name, source in sorted(files.items()):
            try:
                self._load(name, parse("php", source))
                self.use.files += 1
            except ParseFailed as error:
                self.use.unread[name] = f"parse_error: {error}"
        self.models = {n: self._model(c[0]) for n, c in self.classes.items() if len(c) == 1 and self._is_model(n)}
        for file in self.files:
            for around in self._routines(file):
                self._routine(around)
        self.use.accesses = list(dict.fromkeys(self.use.accesses))
        self.use.unsure = list(dict.fromkeys(self.use.unsure))

    # names

    def _load(self, path: str, root: Node) -> None:
        file = _File(path, root)
        self.files.append(file)
        for node in walk(root):
            if node.type == "namespace_definition" and child(node, "name") is not None:
                file.namespace = _parts(child(node, "name"))
            elif node.type == "namespace_use_declaration":
                group = next((c for c in named(node) if c.type == "namespace_name"), None)
                prefix = f"{_parts(group)}\\" if group is not None else ""
                for clause in walk(node):
                    if clause.type == "namespace_use_clause":
                        alias = child(clause, "alias")
                        full = prefix + _parts(named(clause)[0])
                        file.uses[(text(alias) if alias is not None else full.rpartition("\\")[2]).lower()] = full
        for node in walk(root):
            if node.type in _CLASS_NODES:
                name = text(child(node, "name"))
                full = f"{file.namespace}\\{name}".lstrip("\\")
                base = next((c for c in node.named_children if c.type == "base_clause"), None)
                parent = self._full(file, named(base)[0]) if base is not None and node.type == "class_declaration" else ""
                self.classes.setdefault(full, []).append(_Class(path, node, name, full, parent))

    @staticmethod
    def _full(file: _File, node: Node) -> str:
        written = "".join(text(node).split())
        if written.startswith("\\"):
            return written[1:]
        first, _, rest = written.partition("\\")
        head = file.uses.get(first.lower()) or f"{file.namespace}\\{first}".lstrip("\\")
        return f"{head}\\{rest}" if rest else head

    def _chain(self, name: str) -> Iterator[_Class]:
        """A class and the ones it extends, as far as this source defines them."""
        for _ in range(8):
            found = self.classes.get(name, [])
            if len(found) != 1:
                return
            yield found[0]
            name = found[0].parent

    def _is_model(self, name: str) -> bool:
        return any(c.parent in _MODELS for c in self._chain(name))

    def _model(self, kind: _Class) -> _Model:
        base = DEFAULT_BASE
        for item in self._chain(kind.full_name):
            if item.has_method("getTable") or item.has_method("getConnectionName"):
                return _Model(None, why=f"{kind.qualname} computes its table")
        connection = next((p for c in self._chain(kind.full_name) if (p := c.property("connection")) is not None), None)
        if connection is not None:
            name = _string(child(connection, "default_value"))
            if name is None:
                return _Model(None, why=f"{kind.qualname} has a connection that is no literal")
            base = f"db:{name}"
        declared = next((p for c in self._chain(kind.full_name) if (p := c.property("table")) is not None), None)
        if declared is None:
            return _Model(None, base, f"{kind.qualname} has no $table; by convention {plural_guess(kind.qualname)}")
        name = _string(child(declared, "default_value"))
        return _Model(self._table(name), base) if name else _Model(None, base, f"{kind.qualname} has a $table that is no literal")

    @staticmethod
    def _table(name: str) -> TableName:
        schema, _, table = _ALIAS.sub("", name.strip()).rpartition(".")
        return TableName(schema, table)

    # places

    def _routines(self, file: _File) -> Iterator[_Around]:
        """Every function and method with its own statements, and the file for what is outside."""

        def visit(node: Node, owner: _Class | None) -> Iterator[_Around]:
            for part in node.named_children:
                if part.type in _CLASS_NODES:
                    name = text(child(part, "name"))
                    found = [c for c in self.classes[f"{file.namespace}\\{name}".lstrip("\\")] if c.node.id == part.id]
                    yield from visit(part, found[0] if found else None)
                elif part.type in _ROUTINES:
                    name = text(child(part, "name"))
                    yield _Around(file, owner, f"{owner.qualname}.{name}" if owner else name, "function", lines(part), part)
                else:
                    yield from visit(part, owner)

        yield _Around(file, None, "", "function", (1, 1), file.root)
        yield from visit(file.root, None)

    def _own_nodes(self, around: _Around) -> Iterator[Node]:
        """The nodes of a routine; those of the file leave out what functions and classes hold."""
        if around.name:
            yield from walk(around.node)
            return
        stack = [around.node]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(c for c in reversed(node.named_children) if c.type not in (*_CLASS_NODES, *_ROUTINES))

    def _spot(self, around: _Around, node: Node) -> Spot:
        return Spot(around.file.path, around.name, around.kind, around.lines, *lines(node))

    # one routine

    def _routine(self, around: _Around) -> None:
        nodes = list(self._own_nodes(around))
        self.assigned: dict[str, list[Node]] = {}
        self.typed: dict[str, str] = {}
        for node in nodes:
            if node.type in ("assignment_expression", "augmented_assignment_expression", "reference_assignment_expression"):
                left = child(node, "left")
                if left is not None and left.type == "variable_name":
                    self.assigned.setdefault(text(left), []).append(node)
            elif node.type in ("simple_parameter", "property_promotion_parameter"):
                kind = child(node, "type")
                if kind is not None and kind.type == "named_type":
                    self.typed[text(child(node, "name"))] = self._full(around.file, named(kind)[0])
        for node in nodes:
            if node.type in ("scoped_call_expression", "member_call_expression", "nullsafe_member_call_expression") \
                    and not self._inside_chain(node):
                self._chain_call(node, around)
        for node in nodes:
            if node.type in ("string", "encapsed_string", "heredoc", "nowdoc") and (around.file.path, node.start_byte) not in self.used_text:
                body = "".join(text(c) for c in walk(node) if c.type in ("string_content", "nowdoc_string"))
                if looks_like_sql(body):
                    rel = READ if re.match(r"\s*(select|with)\b", body, re.IGNORECASE) else WRITE
                    self.use.unsure.append(Unsure(self._spot(around, node), rel, "SQL text that no known call runs"))

    @staticmethod
    def _inside_chain(node: Node) -> bool:
        """The call is the start of a longer chain, which is read as a whole."""
        parent = node.parent
        return parent is not None and parent.type in ("member_call_expression", "nullsafe_member_call_expression") \
            and child(parent, "object").id == node.id

    def _chain_call(self, node: Node, around: _Around) -> None:
        links: list[tuple[str, list[Node]]] = []
        root = node
        while root is not None and root.type in ("member_call_expression", "nullsafe_member_call_expression"):
            links.append((text(child(root, "name")), _given(root)))
            root = child(root, "object")
        if root is not None and root.type == "scoped_call_expression":
            links.append((text(child(root, "name")), _given(root)))
            scope = child(root, "scope")
            links.reverse()
            written = text(scope)
            if written in ("self", "static"):
                kind = around.owner.full_name if around.owner else ""
            elif scope.type in ("name", "qualified_name"):
                kind = self._full(around.file, scope)
            else:
                return
            spot = self._spot(around, node)
            if kind in _DB:
                self._facade(links, spot, around)
            elif kind in self.models:
                self._query(kind, links, spot, around)
            return
        links.reverse()
        while root is not None and root.type == "parenthesized_expression":
            root = named(root)[0]
        if root is not None and links:
            self._instance(root, links, self._spot(around, node), around)

    def _kind_of(self, node: Node, around: _Around, depth: int = 0) -> str:
        """The class of an expression that holds one model, when the code says it."""
        if node.type == "object_creation_expression":
            made = next((n for n in named(node) if n.type in ("name", "qualified_name")), None)
            return self._full(around.file, made) if made is not None else ""
        if node.type == "variable_name":
            name = text(node)
            if name == "$this":
                return around.owner.full_name if around.owner else ""
            values = self.assigned.get(name, [])
            if name in self.typed:
                return "" if values else self.typed[name]
            if len(values) == 1 and values[0].type == "assignment_expression" and depth < 3:
                return self._kind_of(child(values[0], "right"), around, depth + 1)
            return ""
        if node.type == "scoped_call_expression" and text(child(node, "name")) in ("find", "findOrFail", "firstOrFail", "create", "firstOrCreate", "updateOrCreate", "make"):
            scope = child(node, "scope")
            if scope.type in ("name", "qualified_name") and text(scope) not in ("self", "static"):
                given = _given(node)
                many = text(child(node, "name")).startswith("find") and given and given[0].type not in ("variable_name", "integer", "member_access_expression")
                return "" if many else self._full(around.file, scope)
        return ""

    def _instance(self, root: Node, links: list[tuple[str, list[Node]]], spot: Spot, around: _Around) -> None:
        method = links[0][0]
        kind = self._kind_of(root, around)
        if kind in self.models:
            own = next((c for c in self._chain(kind) if c.has_method(method)), None)
            if own is None and (method in _WRITES | _READS | _BOTH or method in ("newQuery", "query")):
                self._query(kind, links, spot, around)
        elif not kind and self.models and method in ("save", "forceDelete", "saveOrFail") and root.type == "variable_name" and text(root) != "$this":
            self.use.unsure.append(Unsure(spot, WRITE, f"{text(root)[:60]}->{method}"))

    def _query(self, kind: str, links: list[tuple[str, list[Node]]], spot: Spot, around: _Around) -> None:
        first = links[0][0]
        if first in _NO_ROWS:
            return
        own = next((c for c in self._chain(kind) if c.has_method(first)), None)
        if own is not None:
            return  # a method of this source; its own row says what it uses
        model = self.models[kind]
        self._builder(model, links, spot, around)

    def _builder(self, model: _Model, links: list[tuple[str, list[Node]]], spot: Spot, around: _Around) -> None:
        names = [name for name, _ in links]
        rels = [WRITE] if any(n in _WRITES for n in names) else [READ, WRITE] if any(n in _BOTH for n in names) else (
            [READ] if any(n in _READS for n in names) else [])
        if not rels:
            self.use.unsure.append(Unsure(spot, READ, model.why or f"{model.table.name if model.table else ''}: what the query does is decided elsewhere"))
            return
        for rel in rels:
            if model.table is None:
                self.use.unsure.append(Unsure(spot, rel, model.why))
            else:
                self.use.accesses.append(Access(spot, rel, model.table, model.base))
        for name, given in links:
            if name in _JOINS and given:
                other = _string(given[0])
                if other is None:
                    self.use.unsure.append(Unsure(spot, READ, f"{name} on a table from a variable"))
                else:
                    self.use.accesses.append(Access(spot, READ, self._table(other), model.base))
            elif name in _SUBQUERIES:
                self.use.unsure.append(Unsure(spot, READ, f"{name} may use more tables"))

    def _facade(self, links: list[tuple[str, list[Node]]], spot: Spot, around: _Around) -> None:
        base, rest = DEFAULT_BASE, links
        if rest[0][0] == "connection":
            name = _string(rest[0][1][0]) if rest[0][1] else "default"
            if name is None:
                self.use.unsure.append(Unsure(spot, READ, "connection from a variable"))
                return
            base, rest = f"db:{name}", rest[1:]
        if not rest:
            return
        method, given = rest[0]
        if method == "table" and given:
            name = _string(given[0])
            if name is None:
                self.use.unsure.append(Unsure(spot, WRITE if any(n in _WRITES for n, _ in rest) else READ, "table from a variable"))
            else:
                self._builder(_Model(self._table(name), base), rest[1:], spot, around)
        elif method in _SQL_CALLS and given:
            rel, value = _SQL_CALLS[method], self._text(given[0], around)
            if value is None:
                self.use.unsure.append(Unsure(spot, rel, "SQL from a variable"))
                return
            found = read_sql(value)
            self.use.accesses += [Access(spot, r, t, base) for r, t in found.uses]
            if found.unsure:
                self.use.unsure.append(Unsure(spot, rel, found.unsure))

    def _text(self, node: Node | None, around: _Around, depth: int = 0) -> str | None:
        """A string expression with holes for variables; None when nothing in it is a literal."""
        if node is None or depth > 10:
            return None
        if node.type in ("string", "encapsed_string", "heredoc", "nowdoc"):
            self.used_text.add((around.file.path, node.start_byte))
            holder = child(node, "value") if node.type in ("heredoc", "nowdoc") else node
            parts = [
                text(c) if c.type in ("string_content", "nowdoc_string", "escape_sequence") else hole(c.start_byte)
                for c in (holder.named_children if holder is not None else [])
            ]
            return re.sub(r"\\n|\\t", " ", "".join(parts))
        if node.type == "parenthesized_expression":
            return self._text(named(node)[0], around, depth + 1)
        if node.type == "binary_expression" and any(c.type == "." for c in node.children):
            sides = [self._text(child(node, s), around, depth + 1) for s in ("left", "right")]
            return "".join(hole(node.start_byte) if s is None else s for s in sides) if any(sides) else None
        if node.type == "variable_name":
            values = self.assigned.get(text(node), [])
            if len(values) == 1 and values[0].type == "assignment_expression":
                return self._text(child(values[0], "right"), around, depth + 1)
        return None

"""Tables used by PHP code: Eloquent models, Laravel's `DB` and the SQL text given to it.

A class name is resolved by its namespace and `use` lines. A model counts only when it extends
Eloquent's. One without `$table` has the plural that Laravel documents, unless a method or a
table prefix in the source says otherwise or the plural of the word has exceptions.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace

from gungye_wiki.adapters.call_graph.sites import nameless_around
from gungye_wiki.adapters.route_map.laravel_routes import LaravelRouteReader
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, grammar_version, lines, named, parse, parse_loosely, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.table_access.handlers import VERSION as HANDLERS
from gungye_wiki.adapters.table_access.handlers import with_handlers
from gungye_wiki.adapters.table_access.sql import VERSION as SQL_VERSION
from gungye_wiki.adapters.table_access.sql import hole, looks_like_sql, may_do_more, read_sql, rel_of
from gungye_wiki.adapters.table_access.sql_values import sql_at
from gungye_wiki.domain.db_schema import TableName
from gungye_wiki.domain.framework_names import laravel_pivot, laravel_table
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.signs import is_word
from gungye_wiki.domain.table_access import (
    CALL,
    CREATE,
    DEFAULT_BASE,
    DELETE,
    EITHER,
    READ,
    SOFT_DELETE,
    UPDATE,
    WRITE,
    Access,
    NamedAt,
    Spot,
    TableUse,
    Unsure,
    mark,
)

READS = {"php": ("Illuminate\\Database",)}  # the libraries it reads, as adapters/libraries/known.toml names them

_MODELS = frozenset({
    "Illuminate\\Database\\Eloquent\\Model", "Illuminate\\Database\\Eloquent\\Relations\\Pivot",
    "Illuminate\\Foundation\\Auth\\User",
})
_DB = frozenset({"Illuminate\\Support\\Facades\\DB", "DB"})
_DRIVER_CALLS = frozenset("exec query prepare multi_query real_query executeStatement executeQuery".split())  # PDO, mysqli, Doctrine
_DRIVER_FUNCTIONS = frozenset("mysqli_query mysqli_multi_query mysqli_prepare pg_query pg_send_query".split())
_SQL_CALLS = {
    **dict.fromkeys("select selectOne selectFromWriteConnection scalar cursor".split(), READ),
    **dict.fromkeys("insert update delete affectingStatement".split(), WRITE),
    **dict.fromkeys("statement unprepared".split(), EITHER),
}
# What a word does to the rows of the table. `save` makes a new row or changes an old one: known when it runs.
_EFFECTS = {
    **dict.fromkeys("insert insertOrIgnore insertGetId insertUsing create createQuietly createMany forceCreate".split(), (CREATE,)),
    **dict.fromkeys("update updateQuietly increment decrement incrementEach decrementEach touch restore".split(), (UPDATE,)),
    **dict.fromkeys("upsert updateOrInsert".split(), (CREATE, UPDATE)),
    **dict.fromkeys("delete forceDelete truncate destroy forceDestroy".split(), (DELETE,)),
    **dict.fromkeys("save saveQuietly saveOrFail saveMany push".split(), (WRITE,)),
}
_WRITES = frozenset(_EFFECTS)
_LOOK_FIRST = {"firstOrCreate": (CREATE,), "createOrFirst": (CREATE,), "updateOrCreate": (CREATE, UPDATE)}
_BOTH = frozenset(_LOOK_FIRST)
_MAY_MARK = frozenset("delete destroy".split())  # with `SoftDeletes` they keep the row
_SOFT_DELETES = "Illuminate\\Database\\Eloquent\\SoftDeletes"
_READS = frozenset("""get first firstOrFail firstWhere firstOr firstOrNew find findOrFail findMany findOr findOrNew all pluck
    value sole count exists doesntExist max min sum avg average paginate simplePaginate cursorPaginate cursor chunk chunkById
    each eachById lazy lazyById implode fresh refresh""".split())
# Static calls of a model that touch no rows.
_NO_ROWS = frozenset("""factory observe withoutEvents unguard reguard preventLazyLoading shouldBeStrict withoutTimestamps
    creating created updating updated saving saved deleting deleted retrieved booted boot addGlobalScope morphMap make
    resolveRelationUsing preventsLazyLoading getModel""".split())
_RELATIONS = "hasOne hasMany belongsTo belongsToMany morphOne morphMany morphToMany morphedByMany hasManyThrough hasOneThrough".split()
_PIVOT_EFFECTS = {
    "attach": (CREATE,), "detach": (DELETE,), "sync": (CREATE, DELETE), "syncWithoutDetaching": (CREATE,),
    "syncWithPivotValues": (CREATE, UPDATE, DELETE), "toggle": (CREATE, DELETE), "updateExistingPivot": (UPDATE,),
}
_PIVOT_WRITES = frozenset(_PIVOT_EFFECTS)
_NO_QUERY = frozenset("associate dissociate make".split())
_MAKES = frozenset("create createMany createQuietly forceCreate save saveMany saveQuietly firstOrCreate updateOrCreate createOrFirst".split())
_ONE = frozenset("find findOrFail first firstOrFail firstWhere create firstOrCreate updateOrCreate sole".split())
_BUILDERS = frozenset({"Illuminate\\Database\\Eloquent\\Builder", "Illuminate\\Database\\Query\\Builder"})
_JOINS = frozenset("join leftJoin rightJoin crossJoin from".split())
_SUBQUERIES = frozenset("joinSub leftJoinSub rightJoinSub fromSub fromRaw union unionAll whereHas orWhereHas with load joinRelationship".split())
_SITES = frozenset("table select insert update delete statement connection".split())
_KEEPING = ("delet", "trash", "archiv")  # what the name of a trait holds that may keep deleted rows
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
    named: NamedAt | None = None
    keeps: str = ""  # SOFT_DELETE, or why nobody can say whether a deleted row stays in the table


@dataclass(frozen=True)
class _Relation:
    """What `$model->items()` leads to; `pivot` is the table between two models."""

    related: str  # full name of a model
    pivot: TableName | None = None
    unsure: str = ""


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


_WRITTEN = {"\\n": "\n", "\\t": "\t", "\\r": "\r"}  # what a double-quoted string makes of these; others stay as written


def _string(node: Node | None) -> str | None:
    if node is not None and node.type in ("string", "encapsed_string") and all(
            c.type in ("string_content", "escape_sequence") for c in node.named_children):
        return "".join(text(c) for c in node.named_children)
    return None


def _body(node: Node, other: Callable[[Node], str]) -> str:
    """The text of a string or heredoc with its line ends: a written `\\n` is one, and so is each end of line that the parser leaves out."""
    holder = child(node, "value") if node.type in ("heredoc", "nowdoc") else node
    made, row = "", None
    for c in holder.named_children if holder is not None else []:
        made += "\n" * (0 if row is None else c.start_point[0] - row)
        row = c.end_point[0]
        if c.type == "escape_sequence":
            made += _WRITTEN.get(text(c), text(c))
        else:
            made += text(c) if c.type in ("string_content", "nowdoc_string") else other(c)
    return made


def _given(call: Node) -> list[Node]:
    holder = child(call, "arguments")
    return [named(a)[-1] for a in named(holder) if a.type == "argument" and named(a)] if holder is not None else []


def _value(given: Node) -> str | None:
    if given.type in ("null", "boolean", "integer"):
        return text(given)
    if given.type in ("string", "encapsed_string"):
        return text(given)[1:-1]
    return CALL if given.type.endswith(("call_expression", "creation_expression")) and not given.type.startswith("array") else None


def _marked(given: list[Node]) -> str:
    """` deleted_at` for `update(['deleted_at' => now()])`, see `mark`."""
    pairs = [named(i) for i in named(given[0])] if given and given[0].type == "array_creation_expression" else []
    return mark((text(pair[0]).strip("'\""), _value(pair[1])) for pair in pairs if len(pair) == 2)


def _effects(model: _Model, word: str) -> list[tuple[str, str, str]]:
    """(relation, word, why it is only `writes`) of one step on this model."""
    if word in _MAY_MARK and model.keeps:
        return [(UPDATE, SOFT_DELETE, "")] if model.keeps == SOFT_DELETE else [(WRITE, word, model.keeps)]
    return [(rel, word, "") for rel in _EFFECTS[word]]


def _does(links: list[tuple[str, list[Node]]]) -> str:
    """What the steps of a chain do to the table, as far as their names say."""
    names = {name for name, _ in links}
    if names & (_WRITES | {n for n, rel in _SQL_CALLS.items() if rel == WRITE}):
        return WRITE
    return READ if names & (_READS | {n for n, rel in _SQL_CALLS.items() if rel == READ}) and not names & _BOTH else EITHER


def _is_site(node: Node) -> bool:
    """`DB::table(..)`, `class Order extends Model`"""
    if node.type == "scoped_call_expression":
        return text(child(node, "scope")).rpartition("\\")[2] == "DB" and text(child(node, "name")) in _SITES
    return node.type == "base_clause" and any(text(n) in ("Model", "Authenticatable", "Pivot") for n in named(node))


def _relation_calls(method: Node) -> list[Node]:
    """`$this->hasMany(..)`"""
    return [n for n in walk(method) if n.type == "member_call_expression"
            and text(child(n, "object")) == "$this" and text(child(n, "name")) in _RELATIONS]


def _without_alias(table: str) -> str:
    """`orders` of `orders as o` and `orders o`."""
    words = table.split()
    if len(words) < 2 or not is_word(words[-1]):
        return table
    return " ".join(words[:-2] if len(words) > 2 and words[-2].lower() == "as" else words[:-1])


class PhpTableReader:
    name = "php-tables"
    version = f"6+{grammar_version('tree-sitter-php')}+{SQL_VERSION}+{HANDLERS}"

    def language(self, rel_path: str) -> str | None:
        return "php" if rel_path.endswith(".php") and not rel_path.endswith(".blade.php") else None

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(_is_site(node) for source in files.values() if "DB::" in source or "extends" in source
                   for node in walk(parse_loosely("php", source.encode("utf-8"))))

    def read(self, files: dict[str, str]) -> TableUse:
        return with_handlers(_Source(files).use, files, LaravelRouteReader())


class _Source:
    def __init__(self, files: dict[str, str]) -> None:
        self.use = TableUse()
        self.files: list[_File] = []
        self.by_path: dict[str, _File] = {}
        self.classes: dict[str, list[_Class]] = {}
        self.used_text: set[tuple[str, int]] = set()
        for name, source in one_by_one(sorted(files.items())):
            try:
                self._load(name, parse("php", source))
                self.use.files += 1
            except ParseFailed as error:
                self.use.unread[name] = f"parse_error: {error}"
        self.prefix = self._prefix()
        self.user = self._user_model()
        self.models = {n: replace(self._model(c[0]), keeps=self._keeps(n)) for n, c in self.classes.items() if len(c) == 1 and self._is_model(n)}
        self.relation_names = {
            text(child(n, "name")) for f in self.files for n in walk(f.root)
            if n.type == "method_declaration" and _relation_calls(n)
        }
        for file in self.files:
            for around in self._routines(file):
                self._routine(around)
        self.use.accesses = list(dict.fromkeys(self.use.accesses))
        self.use.unsure = list(dict.fromkeys(self.use.unsure))

    # names

    def _load(self, path: str, root: Node) -> None:
        file = _File(path, root)
        self.files.append(file)
        self.by_path[path] = file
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

    def _with_traits(self, name: str) -> Iterator[_Class]:
        """The class chain, each class followed by the traits of this source that it uses."""
        for kind in self._chain(name):
            yield kind
            waiting = [kind]
            for _ in range(20):
                if not waiting:
                    break
                current = waiting.pop()
                file = self.by_path[current.path]
                for member in named(child(current.node, "body")):
                    if member.type == "use_declaration":
                        for used in named(member):
                            found = self.classes.get(self._full(file, used), []) if used.type in ("name", "qualified_name") else []
                            if len(found) == 1:
                                yield found[0]
                                waiting.append(found[0])

    def _entry(self, node: Node, key: str) -> Iterator[Node]:
        """Values of `'key' => value` anywhere below a node."""
        for item in walk(node):
            if item.type == "array_element_initializer" and len(named(item)) == 2 and _string(named(item)[0]) == key:
                yield named(item)[1]

    def _config(self, name: str) -> Node | None:
        return next((f.root for f in self.files if f.path.endswith(f"config/{name}.php")), None)

    def _prefix(self) -> bool:
        """A database connection puts something before every table name."""
        root = self._config("database")
        for connections in self._entry(root, "connections") if root is not None else ():
            for value in self._entry(connections, "prefix"):
                given = _given(value) if value.type == "function_call_expression" else [value]
                if len(given) > 1 and text(child(value, "function")) == "env":
                    given = given[1:]
                elif value.type == "function_call_expression":
                    given = []  # `env('DB_PREFIX')`: nothing in the source sets one
                if any(_string(g) != "" for g in given):
                    return True
        return False

    def _user_model(self) -> str:
        """The model that `auth()->user()` returns, by config/auth.php."""
        file = next((f for f in self.files if f.path.endswith("config/auth.php")), None)
        if file is None:
            return ""
        found = {
            self._full(file, named(node)[0])
            for value in self._entry(file.root, "model")
            for node in walk(value) if node.type == "class_constant_access_expression"
        }
        return found.pop() if len(found) == 1 else ""

    def _keeps(self, name: str) -> str:
        """Whether `delete` on this model only marks the row. The chain of a model is read up to Eloquent's own class."""
        unread = ""
        for kind in self._with_traits(name):
            for member in named(child(kind.node, "body")):
                for used in named(member) if member.type == "use_declaration" else ():
                    if used.type not in ("name", "qualified_name"):
                        continue
                    full = self._full(self.by_path[kind.path], used)
                    if full == _SOFT_DELETES:
                        return SOFT_DELETE
                    name = full.rpartition("\\")[2]
                    if full not in self.classes and any(word in name.lower() for word in _KEEPING):
                        unread = f"trait {name} not read"
        return unread

    def _model(self, kind: _Class) -> _Model:
        base = DEFAULT_BASE
        if self.prefix:
            return _Model(None, why="a table prefix is configured")
        for item in self._with_traits(kind.full_name):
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
            pivot = any(c.parent.endswith("\\Pivot") for c in self._chain(kind.full_name))
            name = "" if pivot else laravel_table(kind.qualname)
            if not name:
                why = "it is a pivot model" if pivot else "the plural of its name is not settled"
                return _Model(None, base, f"{kind.qualname} has no $table; {why}")
            head = kind.node.start_point.row + 1
            return _Model(TableName("", name), base, named=NamedAt(kind.path, head, required(kind.node, "name").end_point.row + 1, kind.qualname))
        name = _string(child(declared, "default_value"))
        owner = next(c for c in self._chain(kind.full_name) if c.property("table") is declared or c.property("table") == declared)
        return _Model(self._table(name), base, named=NamedAt(owner.path, *lines(declared))) if name else _Model(None, base, f"{kind.qualname} has a $table that is no literal")

    @staticmethod
    def _table(name: str) -> TableName:
        schema, _, table = _without_alias(name.strip()).rpartition(".")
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
        return Spot(around.file.path, around.name, around.kind, around.lines, *lines(node), nameless=nameless_around(node))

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
            if node.type in ("member_call_expression", "nullsafe_member_call_expression", "function_call_expression"):
                self._driver(node, around)
            if node.type in ("scoped_call_expression", "member_call_expression", "nullsafe_member_call_expression") \
                    and not self._inside_chain(node):
                self._chain_call(node, around)
            elif node.type in ("member_access_expression", "nullsafe_member_access_expression"):
                self._property(node, around)
        for node in nodes:
            if node.type in ("string", "encapsed_string", "heredoc", "nowdoc") and (around.file.path, node.start_byte) not in self.used_text:
                body = _body(node, lambda held: "".join(text(c) for c in walk(held) if c.type == "string_content"))
                if looks_like_sql(body):
                    rel = rel_of(body)
                    self.use.unsure.append(Unsure(self._spot(around, node), rel, "SQL text that no known call runs"))

    @staticmethod
    def _inside_chain(node: Node) -> bool:
        """The call is the start of a longer chain, which is read as a whole."""
        parent = node.parent
        return parent is not None and parent.type in ("member_call_expression", "nullsafe_member_call_expression") \
            and required(parent, "object").id == node.id

    def _driver(self, node: Node, around: _Around) -> None:
        """`$db->exec($q)`, `mysqli_query($db, $q)`: SQL that is no literal, or one that runs what stands elsewhere. A literal statement is
        told with the other texts that no known call runs."""
        given = _given(node)
        if node.type == "function_call_expression":
            if text(child(node, "function")) not in _DRIVER_FUNCTIONS or not given:
                return
            sql = given[-1] if len(given) > 1 else given[0]
        else:
            if text(child(node, "name")) not in _DRIVER_CALLS or not given:
                return
            kind = self._kind_of(required(node, "object"), around)
            if kind and kind.rpartition("\\")[2] not in ("PDO", "mysqli", "Connection"):
                return
            sql = given[0]
        before = set(self.used_text)
        value = self._text(sql, around)
        self.used_text = before
        dynamic = value is None and sql.type not in ("array_creation_expression", "object_creation_expression", "anonymous_function", "arrow_function", "integer")
        if why := "SQL from a variable" if dynamic else "" if value is None or looks_like_sql(value) else may_do_more(value):
            self.use.unsure.append(Unsure(self._spot(around, node), EITHER, why))

    def _chain_call(self, node: Node, around: _Around) -> None:
        links: list[tuple[str, list[Node]]] = []
        root = node
        while root is not None and root.type in ("member_call_expression", "nullsafe_member_call_expression"):
            links.append((text(child(root, "name")), _given(root)))
            root = child(root, "object")
        if root is not None and root.type == "scoped_call_expression":
            links.append((text(child(root, "name")), _given(root)))
            scope = required(root, "scope")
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
                if around.owner is None or around.owner.node.type != "trait_declaration":
                    return around.owner.full_name if around.owner else ""
                users = [m for m in self.models if any(c is around.owner for c in self._with_traits(m))]
                return users[0] if len(users) == 1 else ""
            values = self.assigned.get(name, [])
            if name in self.typed:
                return "" if values else self.typed[name]
            if len(values) == 1 and values[0].type == "assignment_expression" and depth < 3:
                return self._kind_of(child(values[0], "right"), around, depth + 1)
            return ""
        if self._is_current_user(node, around):
            return self.user
        if node.type in ("member_call_expression", "scoped_call_expression"):
            call, start, links = node, node, set()
            while start.type == "member_call_expression":
                links.add(text(child(start, "name")))
                start = child(start, "object")
            if start is not node and start.type == "scoped_call_expression" and text(child(node, "name")) in ("first", "firstOrFail", "sole"):
                # `Order::where(...)->first()`: one order, unless a relation comes in between.
                model = self._full(around.file, child(start, "scope"))
                if model in self.models and not links & self.relation_names:
                    return model
            if text(child(call, "name")) in ("create", "find", "findOrFail", "first", "firstOrFail", "save") and call.type == "member_call_expression":
                holder = required(call, "object")
                if holder.type == "member_call_expression" and depth < 3:
                    owner = self._kind_of(child(holder, "object"), around, depth + 1)
                    relation = self._relation(owner, text(child(holder, "name"))) if owner in self.models else None
                    if relation is not None and text(child(call, "name")) in ("create", "first", "firstOrFail"):
                        return relation.related
        if node.type == "scoped_call_expression" and text(child(node, "name")) in ("find", "findOrFail", "firstOrFail", "create", "firstOrCreate", "updateOrCreate", "make"):
            scope = required(node, "scope")
            if scope.type in ("name", "qualified_name") and text(scope) not in ("self", "static"):
                given = _given(node)
                many = text(child(node, "name")).startswith("find") and given and given[0].type not in ("variable_name", "integer", "member_access_expression")
                return "" if many else self._full(around.file, scope)
        return ""

    def _property(self, node: Node, around: _Around) -> None:
        """`$order->items` without a call reads the related rows."""
        parent, name = node.parent, text(child(node, "name"))
        if name not in self.relation_names or parent.type == "assignment_expression" and child(parent, "left") == node:
            return
        kind = self._kind_of(child(node, "object"), around)
        relation = self._relation(kind, name) if kind in self.models else None
        if relation is not None:
            self._through(relation, [("get", [])], self._spot(around, node), around)

    def _is_current_user(self, node: Node, around: _Around) -> bool:
        if not self.user or not node.type.endswith("call_expression") or node.type == "function_call_expression" or text(child(node, "name")) != "user":
            return False
        if node.type == "scoped_call_expression":
            return self._full(around.file, child(node, "scope")) in ("Illuminate\\Support\\Facades\\Auth", "Auth")
        holder = required(node, "object")
        if holder.type == "function_call_expression":
            return text(child(holder, "function")) in ("auth", "request")
        kind = self.typed.get(text(holder), "") if holder.type == "variable_name" and text(holder) not in self.assigned else ""
        return any(k == "Illuminate\\Http\\Request" or k.startswith("Illuminate\\Foundation\\Http\\") for k in (kind, *(c.parent for c in self._chain(kind))))

    def _relation(self, model: str, name: str) -> _Relation | None:
        """The relation that a method of a model defines with one `return $this->hasMany(...)`."""
        for kind in self._with_traits(model):
            method = next((m for m in named(child(kind.node, "body")) if m.type == "method_declaration" and text(child(m, "name")) == name), None)
            if method is None:
                continue
            file = self.by_path[kind.path]
            calls = _relation_calls(method)
            returns = [n for n in walk(method) if n.type == "return_statement"]
            if len(calls) != 1 or len(returns) != 1:
                return None
            how, given = text(child(calls[0], "name")), _given(calls[0])
            if not given or given[0].type != "class_constant_access_expression" or not text(given[0]).endswith("::class"):
                return _Relation("", unsure=f"{name} leads to a model from a variable")
            related = self._full(file, named(given[0])[0])
            if how in ("hasManyThrough", "hasOneThrough", "morphToMany", "morphedByMany"):
                return _Relation(related, unsure=f"{name} goes through another table")
            if how != "belongsToMany":
                return _Relation(related)
            if len(given) > 1 and given[1].type != "null":
                table = _string(given[1])
                return _Relation(related, self._table(table)) if table else _Relation(related, unsure=f"{name}: the table between is no literal")
            return _Relation(related, TableName("", laravel_pivot(related.rpartition("\\")[2], model.rpartition("\\")[2])))
        return None

    def _through(self, relation: _Relation, links: list[tuple[str, list[Node]]], spot: Spot, around: _Around) -> None:
        """What `$model->items()->...` does."""
        names = [n for n, _ in links]
        model = self.models.get(relation.related)
        if any(n in _PIVOT_WRITES for n in names):
            # `sync([1 => ['note' => ..]])` also changes the rows that stay.
            rels = [(rel, n) for n, given in links if n in _PIVOT_WRITES for rel in (
                *_PIVOT_EFFECTS[n], *([UPDATE] if n.startswith("sync") and any(
                    a.type == "array_creation_expression" and any(len(named(i)) == 2 for i in named(a)) for a in given[:1]) else []))]
        elif any(n in _NO_QUERY for n in names):
            return
        else:
            if model is None:
                self.use.unsure.append(Unsure(spot, READ, relation.unsure or "a relation to a class that is no model here"))
                return
            self._builder(model, links, spot, around)
            if not any(n in _WRITES | _READS | _BOTH for n in names):
                return
            # Making a related row also makes the one between; changing rows only reads it.
            rels = [(CREATE, n) for n in names if n in _MAKES][:1] or [(READ, "")]
        base = model.base if model else DEFAULT_BASE
        for rel, word in dict.fromkeys(rels):
            if relation.unsure or relation.pivot is None and any(n in _PIVOT_WRITES for n in names):
                self.use.unsure.append(Unsure(spot, rel, relation.unsure or "a table between two models"))
            elif relation.pivot is not None and self.prefix:
                self.use.unsure.append(Unsure(spot, rel, "a table prefix is configured"))
            elif relation.pivot is not None:
                self.use.accesses.append(Access(spot, rel, relation.pivot, base, said=word))

    def _instance(self, root: Node, links: list[tuple[str, list[Node]]], spot: Spot, around: _Around) -> None:
        method = links[0][0]
        kind = self._kind_of(root, around)
        if kind in self.models and (relation := self._relation(kind, method)) is not None:
            if len(links) > 1:
                self._through(relation, links[1:], spot, around)
        elif kind in _BUILDERS or method == "newQuery" and kind not in self.models:
            if any(n in _READS | _WRITES | _BOTH for n, _ in links):
                self.use.unsure.append(Unsure(spot, _does(links), "a query that is built elsewhere"))
        elif kind in self.models:
            own = next((c for c in self._with_traits(kind) if c.has_method(method)), None)
            if own is None and (method in _WRITES | _READS | _BOTH or method in ("newQuery", "query")):
                self._query(kind, links, spot, around)
        elif not kind and method in self.relation_names and (
                done := next((n for n, _ in links[1:] if n in _WRITES | _READS | _BOTH | _PIVOT_WRITES), "")):
            rel = WRITE if done in _PIVOT_WRITES else _does([(done, [])])
            self.use.unsure.append(Unsure(spot, rel, f"{text(root)[:60]}->{method}()->{done}"))
        elif not kind and self.models and method in ("save", "forceDelete", "saveOrFail") and root.type == "variable_name" and text(root) != "$this":
            self.use.unsure.append(Unsure(spot, WRITE, f"{text(root)[:60]}->{method}"))

    def _query(self, kind: str, links: list[tuple[str, list[Node]]], spot: Spot, around: _Around) -> None:
        first = links[0][0]
        if first in _NO_ROWS:
            return
        # `Order::find(1)->items()->create()`: one model, then a relation of it.
        for index, (name, _) in enumerate(links[:-1]):
            if name in _ONE and (relation := self._relation(kind, links[index + 1][0])) is not None:
                self._query(kind, links[: index + 1], spot, around)
                if len(links) > index + 2:
                    self._through(relation, links[index + 2:], spot, around)
                return
        own = next((c for c in self._with_traits(kind) if c.has_method(first)), None)
        if own is not None:
            return  # a method of this source; its own row says what it uses
        model = self.models[kind]
        self._builder(model, links, spot, around)

    def _builder(self, model: _Model, links: list[tuple[str, list[Node]]], spot: Spot, around: _Around) -> None:
        names = [name for name, _ in links]
        marked = next(filter(None, (_marked(given) for n, given in links if n in ("update", "updateQuietly"))), "")
        rels = [(rel, word + marked if rel == UPDATE else word, why) for n in names if n in _WRITES for rel, word, why in _effects(model, n)] or [
            use for n in names if n in _BOTH for use in ((READ, "", ""), *((rel, n, "") for rel in _LOOK_FIRST[n]))] or (
            [(READ, "", "")] if any(n in _READS for n in names) else [])
        if not rels:
            self.use.unsure.append(Unsure(spot, EITHER, model.why or f"{model.table.name if model.table else ''}: what the query does is decided elsewhere"))
            return
        for rel, word, why in dict.fromkeys(rels):
            if model.table is None:
                self.use.unsure.append(Unsure(spot, rel, model.why))
            else:
                self.use.accesses.append(Access(spot, rel, model.table, model.base, model.named, word, why))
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
                self.use.unsure.append(Unsure(spot, _does(rest[1:]), "connection from a variable"))
                return
            base, rest = f"db:{name}", rest[1:]
        if not rest:
            return
        method, given = rest[0]
        if method == "table" and given:
            name = _string(given[0])
            if name is None:
                self.use.unsure.append(Unsure(spot, _does(rest[1:]), "table from a variable"))
            elif self.prefix:
                self.use.unsure.append(Unsure(spot, _does(rest[1:]), "a table prefix is configured"))
            else:
                self._builder(_Model(self._table(name), base), rest[1:], spot, around)
        elif method in _SQL_CALLS and given:
            rel, value = _SQL_CALLS[method], self._text(given[0], around)
            if value is None:
                self.use.unsure.append(Unsure(spot, rel, "SQL from a variable"))
                return
            found = read_sql(value)
            self.use.accesses += [Access(spot, r, t, base, said=word) for r, t, word in found.uses]
            self.use.statements.append(sql_at(spot, base, value))
            if found.unsure:
                self.use.unsure.append(Unsure(spot, found.open_rel(value, rel), found.unsure))

    def _text(self, node: Node | None, around: _Around, depth: int = 0) -> str | None:
        """A string expression with holes for variables; None when nothing in it is a literal."""
        if node is None or depth > 10:
            return None
        if node.type in ("string", "encapsed_string", "heredoc", "nowdoc"):
            self.used_text.add((around.file.path, node.start_byte))
            return _body(node, lambda c: hole(c.start_byte)).replace("\\n", " ").replace("\\t", " ")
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

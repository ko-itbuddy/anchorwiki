"""Tables that Laravel migrations make (extra `map`). The code is parsed, never run: what depends
on a condition, a loop or a variable is a gap."""

from __future__ import annotations

from collections.abc import Iterator

from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, grammar_version, lines, named, parse, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.domain.db_schema import (
    Action,
    AddColumn,
    AddForeignKey,
    AddKey,
    ChangeColumn,
    Column,
    DropColumn,
    DropForeignKey,
    DropKey,
    ForeignKey,
    Gap,
    Key,
    Place,
    RenameColumn,
    RenameKey,
    RenameTo,
    SetOptions,
    Statement,
    TableName,
)
from gungye_wiki.domain.framework_names import plural
from gungye_wiki.ports.ddl import FileDdl

_INTEGERS = {"integer": "int", "tinyInteger": "tinyint", "smallInteger": "smallint", "mediumInteger": "mediumint", "bigInteger": "bigint"}
_COUNTERS = {"increments": "int", "integerIncrements": "int", "tinyIncrements": "tinyint", "smallIncrements": "smallint",
             "mediumIncrements": "mediumint", "bigIncrements": "bigint", "id": "bigint"}
_UNSIGNED = {f"unsigned{k[0].upper()}{k[1:]}": v for k, v in _INTEGERS.items()} | {"foreignId": "bigint"}
_PLAIN = {
    "text": "text", "tinyText": "tinytext", "mediumText": "mediumtext", "longText": "longtext", "json": "json", "jsonb": "json",
    "date": "date", "dateTime": "datetime", "dateTimeTz": "datetime", "time": "time", "timeTz": "time", "timestamp": "timestamp",
    "timestampTz": "timestamp", "year": "year", "binary": "blob", "boolean": "tinyint(1)", "uuid": "char(36)", "foreignUuid": "char(36)",
    "ulid": "char(26)", "foreignUlid": "char(26)", "ipAddress": "varchar(45)", "macAddress": "varchar(17)", "float": "float", "double": "double",
    "geometry": "geometry", "point": "point",
}
_KEYS = {"primary": "primary", "unique": "unique", "index": "index", "fullText": "fulltext", "spatialIndex": "spatial"}
_DROPPED_KEYS = {"dropUnique": "unique", "dropIndex": "index", "dropFullText": "fulltext", "dropSpatialIndex": "spatialindex"}
_NO_EFFECT = frozenset("after first comment charset collation nullable default unsigned autoIncrement change useCurrent useCurrentOnUpdate "
                       "storedAs virtualAs invisible unique index primary constrained references on onDelete onUpdate cascadeOnDelete "
                       "cascadeOnUpdate nullOnDelete restrictOnDelete restrictOnUpdate noActionOnDelete noActionOnUpdate from".split())
_CONTROL = {"if_statement": "if", "foreach_statement": "loop", "for_statement": "loop", "while_statement": "loop",
            "switch_statement": "switch", "try_statement": "", "match_expression": "match", "conditional_expression": "?:"}
_SCHEMA_WORDS = frozenset({"create", "alter", "drop", "rename"})
Chain = list[tuple[str, list[Node]]]


class _Unread(Exception):
    pass


def is_migration(path: str) -> bool:
    return path.endswith(".php") and "migrations" in path.split("/")[:-1]


def _literal(node: Node | None) -> str | None:
    if node is not None and node.type in ("string", "encapsed_string") and all(c.type == "string_content" for c in node.named_children):
        return "".join(text(c) for c in node.named_children)
    return None


def _names(node: Node | None) -> tuple[str, ...]:
    """One name or an array of names."""
    if node is not None and node.type == "array_creation_expression":
        found = [_literal(named(e)[0]) if len(named(e)) == 1 else None for e in named(node)]
    else:
        found = [_literal(node)]
    if not found or None in found:
        raise _Unread("a name from a variable")
    return tuple(f for f in found if f is not None)


def _given(call: Node) -> list[Node]:
    return [named(a)[-1] for a in named(child(call, "arguments")) if a.type == "argument" and named(a)]


def _words(value: str) -> list[str]:
    return "".join(c if c.isalnum() or c == "_" else " " for c in value).split()


def _facade(node: Node) -> str:
    """The class a `Name::method()` call is made on, without its namespace."""
    scope = child(node, "scope") if node.type == "scoped_call_expression" else None
    return text(scope).rpartition("\\")[2] if scope is not None else ""


def _table_makers(body: Node) -> int:
    """`Schema::create(...)`, and `->create('name', function ...)` of a schema held in a variable."""
    count = 0
    for node in walk(body):
        if node.type == "scoped_call_expression":
            count += _facade(node) == "Schema" and text(child(node, "name")) == "create"
        elif node.type == "member_call_expression" and text(child(node, "name")) == "create":
            given = _given(node)
            name = _literal(given[0]) if len(given) > 1 else None
            count += bool(name and _words(name) == [name] and given[1].type == "anonymous_function")
    return count


def _guarded_table(condition: Node) -> str:
    """`x` of `(!Schema::hasTable('x'))`; "" for any other condition."""
    inside = named(condition)
    if condition.type != "parenthesized_expression" or len(inside) != 1 or inside[0].type != "unary_op_expression":
        return ""
    negation, call = inside[0], named(inside[0])[-1]
    if not text(negation).startswith("!") or call.type != "scoped_call_expression":
        return ""
    if text(child(call, "scope")) not in ("Schema", "\\Schema") or text(child(call, "name")) != "hasTable":
        return ""
    given = _given(call)
    name = _literal(given[0]) if len(given) == 1 else None
    return name if name and _words(name) == [name] else ""


def _chain(node: Node) -> tuple[Node, Chain]:
    """(what the first call is made on, the calls in order)."""
    links: Chain = []
    while node.type == "member_call_expression":
        links.append((text(child(node, "name")), _given(node)))
        node = child(node, "object")
    if node.type == "scoped_call_expression":
        links.append((text(child(node, "name")), _given(node)))
        node = child(node, "scope")
    return node, links[::-1]


class LaravelMigrationReader:
    name = f"laravel-migrations/2 tree-sitter-php/{grammar_version('tree-sitter-php')}"

    def read(self, source: str, file: str, text_: str) -> FileDdl:
        whole = Place(file, 1, 1, source)
        try:
            root = parse("php", text_)
        except ParseFailed:
            return FileDdl((Statement("unread", whole, "MIGRATION", gaps=(Gap("unsupported-syntax", whole, "MIGRATION", "syntax error"),)),), 0)
        up = [n for n in walk(root) if n.type == "method_declaration" and text(child(n, "name")) == "up"]
        if len(up) != 1 or "Migration" not in text_:
            gap = Gap("unsupported-statement", whole, "MIGRATION", "not a Laravel migration")
            return FileDdl((Statement("unread", whole, "MIGRATION", gaps=(gap,)),), 0)
        reader = _Reader(source, file)
        reader.block(child(up[0], "body"), "")
        return FileDdl(tuple(reader.statements), _table_makers(up[0]))


class _Reader:
    def __init__(self, source: str, file: str) -> None:
        self.source, self.file = source, file
        self.statements: list[Statement] = []

    def _place(self, node: Node) -> Place:
        return Place(self.file, *lines(node), self.source)

    def _unread(self, node: Node, kind: str, why: str, table: TableName | None = None, reason: str = "dynamic-ddl") -> None:
        place = self._place(node)
        words = frozenset(_words(text(node))) if table is None else frozenset()
        detail = ": ".join(p for p in (table.name if table else "", why) if p)
        self.statements.append(Statement("unread", place, kind, table, gaps=(Gap(reason, place, kind, detail),), mentions=words))

    def block(self, node: Node, under: str) -> None:
        """`under`: the condition or loop around, "" for what always runs once."""
        for part in named(node):
            if part.type in _CONTROL:
                guard = child(part, "condition") if part.type == "if_statement" else None
                # `if (!Schema::hasTable('x')) { Schema::create('x', ...) }` is CREATE ... IF NOT EXISTS.
                exists = _guarded_table(guard) if guard is not None else ""
                only = exists if child(part, "alternative") is None and not under else ""
                self.block(part, under if _CONTROL[part.type] == "" else f"unless:{only}" if only else _CONTROL[part.type])
            elif part.type in ("member_call_expression", "scoped_call_expression"):
                self._call(part, under)
            elif part.type not in ("anonymous_function", "arrow_function"):
                self.block(part, under)

    def _call(self, node: Node, under: str) -> None:
        root, links = _chain(node)
        scope = text(root).rpartition("\\")[2]
        if scope == "DB" and links[0][0] in ("statement", "unprepared", "insert", "update", "delete", "table", "transaction"):
            if links[0][0] in ("statement", "unprepared") and not _SCHEMA_WORDS.isdisjoint(_words(text(node).lower())):
                self._unread(node, "DB::statement", "SQL text in a migration", reason="unsupported-statement")
            elif links[0][0] == "transaction":
                self._unread(node, "DB::transaction", "statements inside a closure")
            return
        if scope != "Schema":
            if any(_facade(n) == "Schema" for n in walk(node)):
                self._unread(node, "MIGRATION", "statements inside a closure")
            return
        if links[0][0] == "connection":
            self._unread(node, "Schema::connection", "another connection", reason="unsupported-statement")
            return
        method, given = links[0]
        kind = {"create": "CREATE TABLE", "table": "ALTER TABLE", "rename": "RENAME TABLE", "drop": "DROP TABLE", "dropIfExists": "DROP TABLE"}.get(method)
        if kind is None:
            if method.startswith(("drop", "create", "disable", "enable")) and "ForeignKey" not in method:
                self._unread(node, f"Schema::{method}", "not read", reason="unsupported-statement")
            return
        name = _literal(given[0]) if given else None
        if name is None:
            self._unread(node, kind, "a table name from a variable")
            return
        schema, _, plain = name.rpartition(".")
        table = TableName(schema, plain)
        guarded = under == f"unless:{name}" and method == "create"
        if under and not guarded:
            self._unread(node, kind, "runs only under a condition", table)
            return
        place = self._place(node)
        if method in ("drop", "dropIfExists"):
            self.statements.append(Statement("drop", place, kind, table, if_exists=method == "dropIfExists"))
        elif method == "rename":
            target = _literal(given[1]) if len(given) > 1 else None
            if target is None:
                self._unread(node, kind, "a table name from a variable", table)
            else:
                self.statements.append(Statement("rename", place, kind, table, TableName(schema, target)))
        else:
            changes, gaps = _Blueprint(self, plain, kind).read(given[1] if len(given) > 1 else None, node)
            action = "create" if method == "create" else "alter"
            self.statements.append(Statement(action, place, kind, table, changes=tuple(changes), if_exists=guarded, gaps=tuple(gaps)))


class _Blueprint:
    """The closure that describes one table."""

    def __init__(self, reader: _Reader, table: str, kind: str) -> None:
        self.reader, self.table, self.kind = reader, table, kind
        self.changes: list[Action] = []
        self.gaps: list[Gap] = []

    def _gap(self, node: Node, why: str) -> None:
        self.gaps.append(Gap("dynamic-ddl", self.reader._place(node), self.kind, f"{self.table}: {why}"))

    def read(self, closure: Node | None, call: Node) -> tuple[list[Action], list[Gap]]:
        parameters = [p for p in walk(child(closure, "parameters")) if p.type == "variable_name"] if closure is not None and closure.type in (
            "anonymous_function", "arrow_function") else []
        if not parameters:
            self._gap(call, "its description is not a closure")
            return self.changes, self.gaps
        self.variable = text(parameters[0])
        self._block(child(closure, "body"), "")
        return self.changes, self.gaps

    def _block(self, node: Node, under: str) -> None:
        parts: Iterator[Node] = iter([node] if node.type == "member_call_expression" else named(node))
        for part in parts:
            uses = any(n.type == "variable_name" and text(n) == self.variable for n in walk(part))
            if part.type in _CONTROL and _CONTROL[part.type] and uses:
                self._gap(part, f"columns under a condition ({_CONTROL[part.type]})")
            elif part.type == "member_call_expression":
                root, links = _chain(part)
                if text(root) == self.variable:
                    try:
                        self._command(part, links)
                    except _Unread as unread:
                        self._gap(part, f"{links[0][0]}: {unread}")
                elif uses:
                    self._gap(part, "the table is passed on")
            elif part.type == "assignment_expression" and text(child(part, "left")).startswith(f"{self.variable}->"):
                option, value = text(child(part, "left")).partition("->")[2], _literal(child(part, "right"))
                if option in ("engine", "charset", "collation") and value is not None:
                    self.changes.append(SetOptions({option: value}))
            elif part.type in ("function_call_expression", "scoped_call_expression") and uses:
                self._gap(part, "the table is passed on")
            elif uses:
                self._block(part, under)

    def _column(self, name: str, kind: str, place: Place, **more: object) -> Column:
        return Column(name, kind, place, **{"nullable": False, **more})  # type: ignore[arg-type]

    def _key_name(self, columns: tuple[str, ...], kind: str) -> str:
        return f"{self.table}_{'_'.join(columns)}_{kind}".lower().replace("-", "_").replace(".", "_")

    def _key(self, kind: str, columns: tuple[str, ...], given: Node | None, place: Place) -> None:
        name = _literal(given) if given is not None else None
        label = "spatialindex" if kind == "spatial" else kind
        self.changes.append(AddKey(Key(kind, "PRIMARY" if kind == "primary" else name or self._key_name(columns, label), columns, place)))

    def _foreign(self, columns: tuple[str, ...], fluent: dict[str, list[Node]], place: Place, name: str = "") -> None:
        if "constrained" in fluent:
            given = fluent["constrained"]
            table = _names(given[0])[0] if given and given[0].type != "null" else ""
            if not table:
                head, sep, last = columns[0].removesuffix("_id").rpartition("_")
                table = f"{head}{sep}{plural(last)}" if columns[0].endswith("_id") and plural(last) else ""
            target = _names(given[1]) if len(given) > 1 else ("id",)
        else:
            table = _names(fluent["on"][0])[0] if fluent.get("on") else ""
            target = _names(fluent["references"][0]) if fluent.get("references") else ()
        if not table or not target:
            raise _Unread("the table it points at is not settled")
        self.changes.append(AddForeignKey(ForeignKey(name or self._key_name(columns, "foreign"), columns, "", table, target, place)))

    def _type(self, method: str, given: list[Node]) -> str:
        sizes = [text(g) for g in given[1:] if g.type == "integer"]
        if method in _INTEGERS:
            return _INTEGERS[method]
        if method in _UNSIGNED or method in _COUNTERS:
            return f"{(_UNSIGNED | _COUNTERS)[method]} unsigned"
        if method in ("string", "char"):  # the default length is a setting outside the migration
            return {"string": "varchar", "char": "char"}[method] + (f"({sizes[0]})" if sizes else "")
        if method in ("decimal", "unsignedDecimal"):
            size = ",".join((sizes + ["8", "2"][len(sizes):])[:2])
            return f"decimal({size})" + (" unsigned" if method.startswith("unsigned") else "")
        if method in ("enum", "set") and len(given) > 1 and given[1].type == "array_creation_expression":
            return f"{method}({len(named(given[1]))} values)"
        if method in _PLAIN:
            return _PLAIN[method]
        return ""

    def _command(self, node: Node, links: Chain) -> None:
        (method, given), *rest = links
        fluent = dict(rest)
        place = self.reader._place(node)
        if unknown := sorted(set(fluent) - _NO_EFFECT):
            self._gap(node, f"unknown modifier {unknown[0]}")
        if method in _KEYS:
            self._key(_KEYS[method], _names(given[0]), given[1] if len(given) > 1 else None, place)
        elif method == "foreign":
            self._foreign(_names(given[0]), fluent, place, (_literal(given[1]) or "") if len(given) > 1 else "")
        elif method in ("timestamps", "nullableTimestamps", "timestampsTz", "softDeletes", "softDeletesTz", "rememberToken"):
            names = {"s": ("created_at", "updated_at"), "d": ((_literal(given[0]) if given else None) or "deleted_at",), "r": ("remember_token",)}[
                "d" if method.startswith("soft") else "r" if method == "rememberToken" else "s"]
            kind = "varchar(100)" if method == "rememberToken" else "timestamp"
            self.changes += [AddColumn(self._column(n, kind, place, nullable=True)) for n in names]
        elif method.startswith("drop"):
            self._drop(method, given)
        elif method == "renameColumn":
            self.changes.append(RenameColumn(_names(given[0])[0], _names(given[1])[0]))
        elif method == "renameIndex":
            self.changes.append(RenameKey(_names(given[0])[0], _names(given[1])[0]))
        elif method == "rename":
            self.changes.append(RenameTo(TableName("", _names(given[0])[0])))
        elif method in ("engine", "charset", "collation", "comment"):
            self.changes.append(SetOptions({method: _names(given[0])[0]}))
        elif kind := self._type(method, given):
            self._add(method, kind, given, fluent, place)
        else:
            raise _Unread("not a known column type")

    def _add(self, method: str, kind: str, given: list[Node], fluent: dict[str, list[Node]], place: Place) -> None:
        name = "id" if method == "id" and not given else _names(given[0])[0]
        off = [g for g in fluent.get("nullable", []) if text(g).lower() == "false"]
        texts = {k: v for k in ("comment", "charset", "collation") if fluent.get(k) and (v := _literal(fluent[k][0]))}
        column = self._column(
            name, kind + (" unsigned" if "unsigned" in fluent and "unsigned" not in kind else ""), place,
            nullable="nullable" in fluent and not off, has_default=bool({"default", "useCurrent"} & set(fluent)),
            auto_increment=method in _COUNTERS or "autoIncrement" in fluent, generated=bool({"storedAs", "virtualAs"} & set(fluent)), **texts,
        )
        after = _literal(fluent["after"][0]) if fluent.get("after") else "" if "first" in fluent else None
        self.changes.append(ChangeColumn(name, column, after) if "change" in fluent else AddColumn(column, after))
        if method in _COUNTERS or "autoIncrement" in fluent and "change" not in fluent:
            self._key("primary", (name,), None, place)
        for word, key in _KEYS.items():
            if word in fluent and not (word == "primary" and method in _COUNTERS):
                self._key(key, (name,), fluent[word][0] if fluent[word] else None, place)
        if "constrained" in fluent or "references" in fluent:
            self._foreign((name,), fluent, place)

    def _drop(self, method: str, given: list[Node]) -> None:
        fixed = {"dropTimestamps": ("created_at", "updated_at"), "dropTimestampsTz": ("created_at", "updated_at"),
                 "dropSoftDeletes": ("deleted_at",), "dropRememberToken": ("remember_token",)}
        if method == "dropColumn":
            self.changes += [DropColumn(n) for g in given for n in _names(g)]
        elif method in fixed:
            self.changes += [DropColumn(n) for n in fixed[method]]
        elif method == "dropPrimary":
            self.changes.append(DropKey("PRIMARY"))
        elif method in _DROPPED_KEYS or method == "dropForeign":
            names = _names(given[0])
            array = given[0].type == "array_creation_expression"
            name = self._key_name(names, _DROPPED_KEYS.get(method, "foreign")) if array else names[0]
            self.changes.append(DropForeignKey(name) if method == "dropForeign" else DropKey(name))
        elif method == "dropConstrainedForeignId":
            columns = _names(given[0])
            self.changes += [DropForeignKey(self._key_name(columns, "foreign")), DropColumn(columns[0])]
        else:
            raise _Unread("not a known change")

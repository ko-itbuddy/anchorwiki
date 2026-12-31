"""Read static ORM table declarations and TypeScript up migrations."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import replace
from typing import Any

from gungye_wiki.adapters.ddl.routines import read_routines
from gungye_wiki.adapters.route_map.syntax import Node, parse_loosely, text, walk
from gungye_wiki.domain.db_schema import AddColumn, AddKey, Column, Gap, Key, POSTGRES, Place, Statement, TableName
from gungye_wiki.ports.ddl import DdlReader, FileDdl


def orm_kind(file: str) -> str:
    name = file.rsplit("/", 1)[-1]
    if name.endswith(".prisma"):
        return "prisma"
    if name.startswith(".snapshot-") and name.endswith(".json"):
        return "snapshot"
    return "typescript" if name.endswith(".ts") and not name.endswith(".d.ts") else ""


def _name(value: object) -> str:
    return value if isinstance(value, str) and value and all(c.isalnum() or c in "_$-" for c in value) else ""


def _string(node: Node | None) -> str:
    if node is None or node.type not in ("string", "template_string"):
        return ""
    raw = text(node)
    if not 2 <= len(raw) <= 1_048_576 or raw[0] != raw[-1] or any(
        child.type == "template_substitution" for child in node.children
    ):
        return ""
    escapes = {"'": "'", '"': '"', "\\": "\\", "n": "\n", "r": "\r", "t": "\t"}
    chars = iter(raw[1:-1])
    decoded = []
    for char in chars:
        if char == "\\":
            escaped = escapes.get(next(chars, ""))
            if escaped is None:
                return ""
            char = escaped
        decoded.append(char)
    return "".join(decoded)


def _table(place: Place, name: str, changes: Sequence[AddColumn | AddKey], dialect: str, schema: str = "") -> Statement:
    return Statement("create", place, "ORM TABLE", TableName(schema, name), changes=tuple(changes),
                     if_exists=True, dialect=dialect or POSTGRES)


def _column(place: Place, name: str, kind: str, nullable: bool, default: bool = False,
            primary: bool = False, unique: bool = False) -> AddColumn:
    keys = (AddKey(Key("primary" if primary else "unique", "", (name,), place)),) if primary or unique else ()
    return AddColumn(Column(name, kind, place, nullable, default), keys=keys)


def _mapped(line: str, attribute: str) -> str:
    _, found, tail = line.partition(attribute + '("')
    return _name(tail.partition('"')[0]) if found else ""


def _prisma_field(place: Place, line: str, scalars: set[str]) -> AddColumn | None:
    parts = line.split()
    if len(parts) < 2 or not _name(parts[0]):
        return None
    kind = parts[1].rstrip("?[]")
    if kind not in scalars or (parts[1].endswith("[]") and kind not in _PRISMA_SCALARS):
        return None
    name = _mapped(line, "@map") or parts[0]
    return _column(place, name, parts[1].removesuffix("?"), parts[1].endswith("?"), "@default(" in line,
                   "@id" in parts[2:], "@unique" in parts[2:])


_PRISMA_SCALARS = set("String Boolean Int BigInt Float Decimal DateTime Json Bytes Unsupported".split())


def _prisma(source: str, file: str, data: str, dialect: str) -> Iterator[Statement]:
    rows = [line.partition("//")[0].strip() for line in data.splitlines()]
    scalars = _PRISMA_SCALARS | {
        parts[1] for line in rows if len(parts := line.split()) >= 3 and parts[0] == "enum" and parts[2] == "{"
    }
    name, schema, start = "", "", 0
    columns: list[AddColumn | AddKey] = []
    for line, written in enumerate(rows, 1):
        place = Place(file, line, line, source)
        parts = written.split()
        if not name and len(parts) == 3 and parts[0] == "model" and parts[2] == "{":
            name, start, schema, columns = _name(parts[1]), line, "", []
        elif name and written == "}":
            yield _table(Place(file, start, line, source), name, columns, dialect, schema)
            name = ""
        elif name:
            name = _mapped(written, "@@map") or name
            schema = _mapped(written, "@@schema") or schema
            if field := _prisma_field(place, written, scalars):
                columns.append(field)
    if name:
        yield _gap(Place(file, start, start, source), "prisma-model")


def _gap(place: Place, kind: str) -> Statement:
    return Statement("skipped", place, kind, gaps=(Gap("orm-unread", place, kind, "확인하지 못함"),))


def _object(raw: object) -> dict[str, Any]:
    return raw if isinstance(raw, dict) else {}


def _snapshot(source: str, file: str, data: str, dialect: str) -> Iterator[Statement]:
    place = Place(file, 1, max(1, len(data.splitlines())), source)
    try:
        tables = _object(json.loads(data)).get("tables")
    except (ValueError, RecursionError):
        tables = None
    if not isinstance(tables, (list, dict)):
        yield _gap(place, "snapshot")
        return
    items = tables.items() if isinstance(tables, dict) else (("", item) for item in tables)
    for label, raw in items:
        table = _object(raw)
        name = _name(table.get("name", label))
        columns = _object(table.get("columns"))
        if not name or not columns:
            yield _gap(place, "snapshot-table")
            continue
        changes = []
        for key, spec in columns.items():
            col = _object(spec)
            column_name, kind = _name(col.get("name", key)), col.get("type")
            if column_name and isinstance(kind, str) and kind:
                changes.append(_column(place, column_name, kind, col.get("nullable") is True,
                                       col.get("default") is not None, col.get("primary") is True,
                                       col.get("unique") is True))
        yield _table(place, name, changes, dialect, _name(table.get("schema")))


def _decoration(node: Node) -> tuple[str, list[Node]]:
    call = next(iter(node.named_children), None)
    if call is None or call.type != "call_expression":
        return "", []
    function, args = call.child_by_field_name("function"), call.child_by_field_name("arguments")
    return (text(function), list(args.named_children)) if function is not None and args is not None else ("", [])


def _options(args: list[Node]) -> dict[str, Node]:
    obj = next((arg for arg in args if arg.type == "object"), None)
    if obj is None:
        return {}
    return {text(k).strip("'\""): v for pair in obj.named_children if pair.type == "pair"
            if (k := pair.child_by_field_name("key")) is not None if (v := pair.child_by_field_name("value")) is not None}


def _entity_field(source: str, file: str, node: Node, allowed: set[str]) -> AddColumn | None:
    name, annotation = node.child_by_field_name("name"), node.child_by_field_name("type")
    if name is None:
        return None
    for item in node.named_children:
        if item.type != "decorator":
            continue
        kind, args = _decoration(item)
        if kind not in allowed & {"Column", "PrimaryColumn", "PrimaryGeneratedColumn", "Property", "PrimaryKey"}:
            continue
        options = _options(args)
        column_name = _name(_string(options.get("name") or options.get("fieldName"))) or _name(text(name))
        column_type = _string(options.get("type")) or (_string(args[0]) if args else "")
        column_type = column_type or (text(annotation).lstrip(": ").strip() if annotation is not None else "")
        if not column_name or not column_type:
            continue
        place = Place(file, item.start_point.row + 1, node.end_point.row + 1, source)
        return _column(place, column_name, column_type, "nullable" in options and text(options["nullable"]) == "true",
                       "default" in options or "defaultRaw" in options, kind.startswith("Primary"),
                       "unique" in options and text(options["unique"]) == "true")
    return None


def _entity(source: str, file: str, node: Node, allowed: set[str], dialect: str) -> Statement | None:
    name, body = node.child_by_field_name("name"), node.child_by_field_name("body")
    if name is None or body is None or "Entity" not in allowed:
        return None
    decorators = [*node.named_children, *(node.parent.named_children if node.parent.type == "export_statement" else ())]
    for decorator in decorators:
        if decorator.type != "decorator":
            continue
        kind, args = _decoration(decorator)
        if kind != "Entity":
            continue
        options = _options(args)
        table = _name(_string(options.get("tableName") or options.get("name")))
        table = table or (_name(_string(args[0])) if args else "") or _name(text(name))
        place = Place(file, decorator.start_point.row + 1, node.end_point.row + 1, source)
        changes: list[AddColumn | AddKey] = []
        changes.extend(field for member in body.named_children if (field := _entity_field(source, file, member, allowed)))
        return _table(place, table, changes, dialect, _name(_string(options.get("schema")))) if changes else _gap(place, "entity")
    return None


def _imports(tree: Node) -> set[str]:
    allowed: set[str] = set()
    for stmt in tree.named_children:
        if stmt.type != "import_statement":
            continue
        package = _string(stmt.child_by_field_name("source"))
        if package != "typeorm" and not package.startswith("@mikro-orm/"):
            continue
        allowed.update(text(item) for item in walk(stmt) if item.type == "import_specifier" and len(item.named_children) == 1)
    return allowed


def _offset(statement: Statement, offset: int) -> Statement:
    def move(place: Place) -> Place:
        return replace(place, line=place.line + offset, line_end=place.line_end + offset)

    def shift(change: Any) -> Any:
        for attr in ("column", "key"):
            if (item := getattr(change, attr, None)) is not None and hasattr(item, "place"):
                return replace(change, **{attr: replace(item, place=move(item.place))})
        return change

    return replace(statement, place=move(statement.place), changes=tuple(map(shift, statement.changes)),
                   gaps=tuple(replace(g, place=move(g.place)) for g in statement.gaps))


def _migration(source: str, file: str, method: Node, sql: DdlReader, dialect: str) -> Iterator[Statement]:
    for call in walk(method):
        if call.type != "call_expression" or (function := call.child_by_field_name("function")) is None or text(function) != "this.addSql":
            continue
        args = call.child_by_field_name("arguments")
        arg = next(iter(args.named_children), None) if args is not None else None
        data = _string(arg)
        if not data or args is None or arg is None or len(args.named_children) != 1:
            place = Place(file, call.start_point.row + 1, call.end_point.row + 1, source)
            yield _gap(place, "migration-sql")
            continue
        own = sql.dialects(file, data)
        selected = dialect or (next(iter(own)) if len(own) == 1 else POSTGRES)
        statements = (*sql.read(source, file, data, selected).statements, *read_routines(source, file, data, selected))
        for statement in statements:
            yield _offset(statement, arg.start_point.row)


def _migration_methods(node: Node) -> Iterator[Node]:
    heritage = next((part for part in node.named_children if part.type == "class_heritage"), None)
    body = node.child_by_field_name("body")
    if heritage is None or body is None or text(heritage).split()[:2] != ["extends", "Migration"]:
        return
    for item in body.named_children:
        if item.type == "method_definition" and (name := item.child_by_field_name("name")) is not None and text(name) == "up":
            yield item


def read_orm(source: str, file: str, data: str, sql: DdlReader, dialect: str) -> FileDdl:
    kind = orm_kind(file)
    if kind == "prisma":
        found = tuple(_prisma(source, file, data, dialect))
    elif kind == "snapshot":
        found = tuple(_snapshot(source, file, data, dialect))
    elif "@Entity" in data or "addSql" in data:
        tree = parse_loosely("typescript", data.encode())
        allowed = _imports(tree)
        statements: list[Statement] = []
        for item in walk(tree):
            if item.type != "class_declaration":
                continue
            if entity := _entity(source, file, item, allowed, dialect):
                statements.append(entity)
            if "Migration" in allowed:
                for method in _migration_methods(item):
                    statements.extend(_migration(source, file, method, sql, dialect))
        found = tuple(statements)
    else:
        found = ()
    return FileDdl(found, sum(stmt.action in ("create", "like") for stmt in found))

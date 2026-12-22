"""Tables used by Java code: JPA entities and Spring Data repositories, MyBatis mappers, SQL text.

What a receiver is comes from its declared type, never from its name: `repository.save(x)` counts
only when `repository` is declared as a repository of an entity whose `@Table` names a table.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from kagkit.adapters.route_map.syntax import Node, ParseFailed, grammar_version, lines, named, parse, text, walk
from kagkit.adapters.route_map.syntax import field as child
from kagkit.adapters.table_access.java_types import (
    TYPE_NODES,
    JavaType,
    JavaTypes,
    annotations,
    argument,
    declared_inside,
    split_generic,
)
from kagkit.adapters.table_access.mybatis_xml import Mappers, MapperStatement, Texts, XmlUnread, parse_xml
from kagkit.adapters.table_access.sql import VERSION as SQL_VERSION
from kagkit.adapters.table_access.sql import UNREADABLE as _UNREADABLE
from kagkit.adapters.table_access.sql import hole, looks_like_sql, read_sql, rel_of
from kagkit.domain.db_schema import TableName
from kagkit.domain.table_access import DEFAULT_BASE, READ, WRITE, Access, Spot, TableUse, Unsure


def _names(prefixes: str, words: str) -> frozenset[str]:
    return frozenset(f"{p}.{w}" for p in prefixes.split() for w in words.split())


_JPA = "jakarta.persistence javax.persistence"
_ENTITY = _names(_JPA, "Entity")
_JPA_TABLE = _names(_JPA, "Table")
_ROW_TABLE = _names("org.springframework.data.relational.core.mapping", "Table")
_MANAGER = _names(_JPA, "EntityManager") | _names("org.hibernate", "Session")
_REPOSITORIES = _names("org.springframework.data.repository", """Repository CrudRepository ListCrudRepository
    PagingAndSortingRepository ListPagingAndSortingRepository""") | _names(
    "org.springframework.data.jpa.repository", "JpaRepository JpaRepositoryImplementation") | _names(
    "org.springframework.data.repository.reactive", "ReactiveCrudRepository")
_QUERY = _names("org.springframework.data.jpa.repository", "Query")
_ROW_QUERY = _names("org.springframework.data.jdbc.repository.query", "Query")
_PROCEDURE = _names("org.springframework.data.jpa.repository.query", "Procedure")
_MYBATIS = {f"org.apache.ibatis.annotations.{w}": w for w in "Select Insert Update Delete".split()}
_MYBATIS_PROVIDED = _names("org.apache.ibatis.annotations", "SelectProvider InsertProvider UpdateProvider DeleteProvider")
_CONNECTIONS = _names("org.springframework.data.jpa.repository.config", "EnableJpaRepositories") | _names(
    "org.mybatis.spring.annotation", "MapperScan")
_JDBC = _names("org.springframework.jdbc.core", "JdbcTemplate JdbcOperations") | _names(
    "org.springframework.jdbc.core.namedparam", "NamedParameterJdbcTemplate NamedParameterJdbcOperations") | _names(
    "org.springframework.jdbc.core.simple", "JdbcClient") | _names("java.sql", "Connection Statement")
_JDBC_CALLS = frozenset("""query queryForObject queryForList queryForMap queryForStream queryForRowSet update batchUpdate
    execute executeQuery executeUpdate executeLargeUpdate addBatch prepareStatement prepareCall sql""".split())
_INHERITED = {
    **dict.fromkeys("""findById findAll findAllById findOne existsById exists count getById getOne getReferenceById
    findBy""".split(), READ),
    **dict.fromkeys("""save saveAll saveAndFlush saveAllAndFlush delete deleteById deleteAll deleteAllById deleteInBatch
    deleteAllInBatch deleteAllByIdInBatch""".split(), WRITE),
}
_NO_TABLE = frozenset({"flush"})
_DERIVED_READ = re.compile(r"(find|read|get|query|search|stream|count|exists)(?=[A-Z]|$)")
_DERIVED_WRITE = re.compile(r"(delete|remove)(?=[A-Z]|$)")
_JPQL_NAME = re.compile(r"\b(?:from|join(?:\s+fetch)?|update|into)\s+([A-Za-z_][\w.]*)|,\s*([A-Z][\w.]*)\s+(?:as\s+)?\w+", re.IGNORECASE)
_SITES = re.compile(r"extends\s+\w*Repository\b|@(?:Select|Insert|Update|Delete)\s*\(|\bEntityManager\b|\bJdbc(?:Template|Client)\b")
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "s": " ", "\n": ""}


@dataclass(frozen=True)
class _Text:
    """A string expression with holes for what is not a literal."""

    value: str
    whole: bool  # no holes


@dataclass
class _Around:
    """Where a node is: its type, its method and what the method declares."""

    type: JavaType
    spot_name: str
    spot_kind: str
    spot_lines: tuple[int, int]
    names: dict[str, list[tuple[Node | None, Node | None]]]
    changed: set[str]


class JavaTableReader:
    name = "java-tables"
    version = f"1+{grammar_version('tree-sitter-java')}+{SQL_VERSION}"

    def language(self, rel_path: str) -> str | None:
        if rel_path.endswith(".java"):
            return "java"
        return "mapper-config" if rel_path.endswith(".xml") and rel_path.rsplit("/", 1)[-1] != "pom.xml" else None

    def count_sites(self, files: dict[str, str]) -> int:
        """What a plain text search finds, to notice a reader that finds nothing."""
        return sum(len(_SITES.findall(t)) for n, t in files.items() if n.endswith(".java")) + sum(
            "<mapper" in t and "namespace" in t for n, t in files.items() if n.endswith(".xml"))

    def read(self, files: dict[str, str]) -> TableUse:
        return _Source(files).use


class _Source:
    def __init__(self, files: dict[str, str]) -> None:
        self.use = TableUse()
        self.types = JavaTypes()
        self.mappers = Mappers()
        for name, source in sorted(files.items()):
            try:
                if name.endswith(".java"):
                    self.types.load(name, parse("java", source))
                elif "<mapper" in source and "namespace" in source:
                    self.mappers.add(name, parse_xml(source))
                elif "<sqlMap" in source:
                    raise XmlUnread("iBATIS 2 map")
                else:
                    continue
                self.use.files += 1
            except (ParseFailed, XmlUnread) as error:
                self.use.unread[name] = f"parse_error: {error}"
        self.used_text: set[tuple[str, int]] = set()  # literals a rule has read
        self.connections = self._connections()
        self.entities: dict[str, TableName | str] = {
            t.full_name: self._table_of(t) for t in self.types.all() if self._marked(t, t.node, _ENTITY | _ROW_TABLE)
        }
        self.repositories = {
            t.full_name: e for t in self.types.all() if t.is_interface and (e := self._entity_of(t, {}, 0)) is not None
        }
        for kind in self.types.all():
            self._type(kind)
        self._xml()
        self._left_over()

    # what the types say

    def _marked(self, around: JavaType, declaration: Node, wanted: Iterable[str]) -> Node | None:
        names = frozenset(wanted)
        return next((a for a in annotations(declaration) if self._annotation(around, a, names)), None)

    def _annotation(self, around: JavaType, node: Node, names: frozenset[str]) -> str:
        return self.types.could_be(around.file, child(node, "name"), names)

    def _connections(self) -> list[tuple[tuple[str, ...], str]]:
        """(packages, name) of each connection, when the source configures more than one."""
        found = []
        for kind in self.types.all():
            for mark in annotations(kind.node):
                if self._annotation(kind, mark, _CONNECTIONS):
                    values = argument(mark, "basePackages") or argument(mark, "value")
                    items = named(values) if values is not None and values.type == "element_value_array_initializer" else [values]
                    texts = [self._literal(i) for i in items if i is not None]
                    found.append((tuple(t for t in texts if t), f"db:{kind.qualname}"))
        return found if len(found) > 1 else []

    def _base(self, package: str) -> str:
        """The connection used by a repository or mapper of this package; "" when it is not settled."""
        if not self.connections:
            return DEFAULT_BASE
        names = {n for packages, n in self.connections if any(f"{package}.".startswith(f"{p}.") for p in packages)}
        return names.pop() if len(names) == 1 else ""

    def _table_of(self, kind: JavaType) -> TableName | str:
        """The table an entity names, or why it is not known."""
        mark = self._marked(kind, kind.node, _JPA_TABLE)
        value = argument(mark, "name") if mark is not None else None
        if mark is None and (mark := self._marked(kind, kind.node, _ROW_TABLE)) is not None:
            value = argument(mark, "value") or argument(mark, "name")
        name = self._constant(value, kind) if value is not None else None
        if not name:
            return f"{kind.qualname} names no table"  # the naming strategy decides; it is configuration
        holder = argument(mark, "catalog") or argument(mark, "schema")
        schema = self._constant(holder, kind) if holder is not None else ""
        return TableName(schema, name) if schema is not None else f"{kind.qualname} names its schema with a variable"

    def _entity_of(self, kind: JavaType, given: dict[str, str], depth: int) -> str | None:
        """Full name of the entity a repository is for ("" = unknown); None: not a repository."""
        if depth > 6:
            return None
        for parent in kind.parents():
            raw, arguments = split_generic(parent)
            values = [
                given.get(text(a)) or self.types.full_name(kind.file, a, kind) for a in arguments
            ]
            if self.types.could_be(kind.file, raw, _REPOSITORIES, kind):
                return values[0] if values else ""
            own = self.types.get(self.types.full_name(kind.file, raw, kind))
            if own is not None:
                found = self._entity_of(own, dict(zip(own.parameters, values)), depth + 1)
                if found is not None:
                    return found
        return None

    def _declares(self, kind: JavaType, method: str, depth: int = 0) -> bool:
        if any(text(child(m, "name")) == method for m in kind.methods):
            return True
        parents = (self.types.get(self.types.full_name(kind.file, split_generic(p)[0], kind)) for p in kind.parents())
        return depth < 6 and any(p is not None and self._declares(p, method, depth + 1) for p in parents)

    # reports

    def _spot(self, around: _Around, node: Node) -> Spot:
        return Spot(around.type.file.path, around.spot_name, around.spot_kind, around.spot_lines, *lines(node))

    def _entity_use(self, spot: Spot, rel: str, entity: str, package: str) -> None:
        table = self.entities.get(entity)
        base = self._base(package)
        if isinstance(table, TableName) and base:
            self.use.accesses.append(Access(spot, rel, table, base))
        elif entity in self.types.types and table is None and not self._is_entity_like(entity):
            return  # a document or another store: no table of a database
        else:
            reason = "one of several connections" if isinstance(table, TableName) else table or "the entity is not in this source"
            self.use.unsure.append(Unsure(spot, rel, reason))

    def _is_entity_like(self, entity: str) -> bool:
        return self.types.get(entity) is None  # defined twice: which one is meant is not known

    def _sql_use(self, spot: Spot, value: str, package: str, rel: str) -> None:
        found, base = read_sql(value), self._base(package)
        rel = rel_of(value) if value.strip() else rel
        if not base and found.uses:
            self.use.unsure.append(Unsure(spot, rel, "one of several connections"))
            return
        self.use.accesses += [Access(spot, r, t, base) for r, t in found.uses]
        if found.unsure:
            self.use.unsure.append(Unsure(spot, rel, found.unsure))

    def _jpql_use(self, spot: Spot, value: str, package: str, own: str = "") -> None:
        plain = re.sub(r"'(?:[^']|'')*'", "''", value.replace("#{#entityName}", "anc_own_entity"))
        rel = WRITE if re.match(r"\s*(update|delete|insert)\b", plain, re.IGNORECASE) else READ
        names = [a or b for a, b in _JPQL_NAME.findall(re.sub(r"\bdelete\s+(?!from\b)", "delete from ", plain, flags=re.IGNORECASE))]
        if not names:
            self.use.unsure.append(Unsure(spot, rel, "unreadable JPQL"))
        for number, name in enumerate(names):
            how = rel if number == 0 else READ
            if name == "anc_own_entity":
                self._entity_use(spot, how, own, package)
                continue
            found = [e for e in self.entities if e == name or e.rpartition(".")[2] == name]
            if len(found) == 1:
                self._entity_use(spot, how, found[0], package)
            else:  # `o.items` follows a mapping to an entity that the query does not name
                self.use.unsure.append(Unsure(spot, how, name if re.fullmatch(r"[\w.]+", name) else "unknown entity"))

    # text

    def _literal(self, node: Node) -> str | None:
        """The content of one string literal, which then counts as read."""
        if node.type != "string_literal":
            return None
        self.used_text.add((self._path_of(node), node.start_byte))
        body = "".join(text(c) for c in node.children if c.type not in ('"', '"""'))
        return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), body, flags=re.DOTALL)

    def _path_of(self, node: Node) -> str:
        while node.parent is not None:
            node = node.parent
        return next(f.path for f in self.types.files.values() if f.root.id == node.id)

    def _constant(self, node: Node, kind: JavaType) -> str | None:
        found = self._text(node, _Around(kind, kind.qualname, "class", lines(kind.node), {}, set()), 0)
        return found.value if found is not None and found.whole else None

    def _text(self, node: Node | None, around: _Around, depth: int = 0) -> _Text | None:
        """A string expression, or None when nothing in it is a literal."""
        if node is None or depth > 12:
            return None
        if (literal := self._literal(node)) is not None:
            return _Text(literal, True)
        kind = node.type
        if kind == "parenthesized_expression":
            return self._text(named(node)[0], around, depth + 1)
        if kind == "binary_expression" and any(c.type == "+" for c in node.children):
            parts = [self._text(child(node, side), around, depth + 1) for side in ("left", "right")]
            if not any(parts):
                return None
            joined = "".join(p.value if p else hole(node.start_byte) for p in parts)
            return _Text(joined, all(p is not None and p.whole for p in parts))
        if kind == "element_value_array_initializer":
            parts = [self._text(p, around, depth + 1) for p in named(node)]
            return _Text(" ".join(p.value if p else hole(0) for p in parts), all(p is not None and p.whole for p in parts)) if any(parts) else None
        if kind == "method_invocation" and text(child(node, "name")) in ("format", "formatted", "strip", "trim", "stripIndent"):
            holder, inside = child(node, "object"), named(child(node, "arguments"))
            first = inside[0] if inside and holder is not None and text(holder) == "String" else holder
            found = self._text(first, around, depth + 1)
            return _Text(re.sub(r"%[^%\s]", hole(node.start_byte), found.value), found.whole and "%" not in found.value) if found else None
        if kind == "identifier":
            return self._named_text(text(node), around, depth)
        if kind == "field_access":
            holder = child(node, "object")
            if holder.type == "this":
                return self._field_text(around.type, text(child(node, "field")), depth)
            owner = self.types.get(self.types.full_name(around.type.file, holder, around.type))
            return self._field_text(owner, text(child(node, "field")), depth) if owner is not None else None
        return None

    def _named_text(self, name: str, around: _Around, depth: int) -> _Text | None:
        if name in around.names:
            declared = around.names[name]
            settled = len(declared) == 1 and name not in around.changed
            return self._text(declared[0][1], around, depth + 1) if settled else None
        scope: JavaType | None = around.type
        while scope is not None:
            if scope.field_of(name) is not None:
                return self._field_text(scope, name, depth)
            scope = scope.outer
        owner = self.types.get(around.type.file.static_imports.get(name, ""))
        return self._field_text(owner, name, depth) if owner is not None else None

    def _field_text(self, owner: JavaType, name: str, depth: int) -> _Text | None:
        found = owner.field_of(name)
        if found is None:
            return None
        declaration, declarator = found
        modifiers = next((text(c) for c in declaration.named_children if c.type == "modifiers"), "")
        if "final" not in modifiers.split() and declaration.type != "constant_declaration" and not owner.is_interface:
            return None
        inside = _Around(owner, owner.qualname, "class", lines(owner.node), {}, set())
        return self._text(child(declarator, "value"), inside, depth + 1)

    # one type

    def _type(self, kind: JavaType) -> None:
        entity = self.repositories.get(kind.full_name)
        for member in kind.members:
            if member.type in TYPE_NODES:
                continue
            is_method = member.type in ("method_declaration", "constructor_declaration", "compact_constructor_declaration")
            if is_method:
                name = f"{kind.qualname}.{text(child(member, 'name'))}"
                around = _Around(kind, name, "function", lines(member), *declared_inside(member))
                if member.type == "method_declaration" and kind.is_interface and child(member, "body") is None:
                    self._declared(kind, member, around, entity)
                    continue
            else:
                around = _Around(kind, kind.qualname, "class", lines(kind.node), {}, set())
            for node in walk(member):
                if node.type == "method_invocation":
                    self._call(node, around)
                elif node.type == "method_reference":
                    self._reference(node, around)

    def _declared(self, kind: JavaType, method: Node, around: _Around, entity: str | None) -> None:
        """An interface method without a body: a repository query or a mapper statement."""
        name, package = text(child(method, "name")), kind.file.package
        spot = self._spot(around, method)
        for mark in annotations(method):
            if full := self._annotation(kind, mark, frozenset(_MYBATIS)):
                rel = READ if _MYBATIS[full] == "Select" else WRITE
                found = self._text(argument(mark, "value"), around)
                if found is None:
                    self.use.unsure.append(Unsure(spot, rel, "SQL from a variable"))
                    continue
                for value, unsure in self._scripts(found.value, kind.full_name):
                    self._sql_use(spot, value, package, rel)
                    if unsure:
                        self.use.unsure.append(Unsure(spot, rel, unsure))
                return
            if full := self._annotation(kind, mark, _MYBATIS_PROVIDED):
                self.use.unsure.append(Unsure(spot, READ if "Select" in full else WRITE, "SQL built by a provider class"))
                return
        if entity is None:
            return
        query = self._marked(kind, method, _QUERY | _ROW_QUERY)
        if query is not None:
            value = argument(query, "value")
            native = argument(query, "nativeQuery")
            found = self._text(value, around)
            if found is None:
                self.use.unsure.append(Unsure(spot, READ, "query from a variable or by name"))
            elif self._annotation(kind, query, _ROW_QUERY) or native is not None and text(native) == "true":
                own = self.entities.get(entity)
                if "#{#entityName}" in found.value and isinstance(own, TableName):
                    self.use.unsure.append(Unsure(spot, READ, "entity name inside native SQL"))
                self._sql_use(spot, re.sub(r"[:?]?#\{[^}]*\}", "?", found.value), package, READ)
            else:
                self._jpql_use(spot, found.value, package, entity)
        elif self._marked(kind, method, _PROCEDURE) is not None:
            self.use.unsure.append(Unsure(spot, WRITE, "stored procedure"))
        elif name in _INHERITED:
            self._entity_use(spot, _INHERITED[name], entity, package)
        elif _DERIVED_READ.match(name):
            self._entity_use(spot, READ, entity, package)
        elif _DERIVED_WRITE.match(name):
            self._entity_use(spot, WRITE, entity, package)
        else:
            self.use.unsure.append(Unsure(spot, READ, f"{kind.qualname}.{name} is no query by name"))

    def _scripts(self, value: str, namespace: str) -> list[tuple[str, str]]:
        if not value.lstrip().startswith("<script>"):
            value = re.sub(r"\$\{[^}]*\}", hole(0), re.sub(r"#\{[^}]*\}", "?", value))
            return [(value, "")]
        try:
            texts = self.mappers.texts(parse_xml(value), namespace)
        except XmlUnread:
            return [("", "unreadable script")]
        return self._readable(texts)

    @staticmethod
    def _readable(texts: Texts) -> list[tuple[str, str]]:
        """(SQL, why more may be used). Parts that are no SQL together are read one at a time."""
        good = [t for t in texts.full if read_sql(t).unsure != _UNREADABLE]
        unsure = texts.unsure
        if len(good) < len(texts.full):
            alone = [t for t in texts.single if read_sql(t).unsure != _UNREADABLE]
            unsure = unsure if texts.single and len(alone) == len(texts.single) else unsure or _UNREADABLE
            good += alone
        return [("", unsure or _UNREADABLE)] if not good else [(t, "" if i else unsure) for i, t in enumerate(good)]

    # calls

    def _receiver(self, node: Node | None, around: _Around) -> tuple[str, bool]:
        """(full name of the declared type, is it settled) of what a method is called on."""
        name = ""
        if node is not None and node.type == "identifier":
            name = text(node)
        elif node is not None and node.type == "field_access" and child(node, "object").type == "this":
            name = text(child(node, "field"))
        if not name:
            return "", False
        if name in around.names and node.type == "identifier":
            kinds = around.names[name]
            if len(kinds) != 1 or kinds[0][0] is None:
                return "", False
            return self._known(kinds[0][0], around.type)
        scope: JavaType | None = around.type
        while scope is not None:
            owner: JavaType | None = scope
            for _ in range(6):  # the type itself, then the classes it extends
                if owner is None:
                    break
                if (found := owner.field_of(name)) is not None:
                    return self._known(child(found[0], "type"), owner)
                parent = next((c for c in owner.node.named_children if c.type == "superclass"), None)
                owner = self.types.get(self.types.full_name(owner.file, named(parent)[0], owner)) if parent is not None else None
            scope = scope.outer
        return "", False

    def _known(self, node: Node, around: JavaType) -> tuple[str, bool]:
        library = self.types.could_be(around.file, node, _MANAGER | _JDBC, around)
        full = library or self.types.full_name(around.file, node, around)
        return full, bool(full)

    def _call(self, node: Node, around: _Around) -> None:
        method, holder = text(child(node, "name")), child(node, "object")
        if holder is None:
            return
        given = named(child(node, "arguments"))
        kind, settled = self._receiver(holder, around)
        spot = self._spot(around, node)
        if kind in self.repositories:
            owner = self.types.get(kind)
            if owner is None or method in _NO_TABLE or self._declares(owner, method):
                return  # a method of this source: the call leads to it, and its own row says what it uses
            if method in _INHERITED:
                self._entity_use(spot, _INHERITED[method], self.repositories[kind], owner.file.package)
            else:
                self.use.unsure.append(Unsure(spot, READ, f"{owner.qualname}.{method}"))
        elif kind in _MANAGER:
            self._managed(method, given, spot, around)
        elif kind in _JDBC:
            if method in _JDBC_CALLS and given:
                found = self._text(given[0], around)
                if found is None:
                    self.use.unsure.append(Unsure(spot, READ, "SQL from a variable"))
                else:
                    self._sql_use(spot, found.value, "", READ)
        elif not settled and self.repositories and method in _INHERITED and method not in ("count", "exists", "delete") \
                and holder.type in ("identifier", "field_access"):
            self.use.unsure.append(Unsure(spot, _INHERITED[method], f"{text(holder)[:60]}.{method}"))

    def _reference(self, node: Node, around: _Around) -> None:
        parts = named(node)
        kind, _ = self._receiver(parts[0], around) if parts else ("", False)
        if kind in self.repositories and len(parts) > 1 and (method := text(parts[-1])) in _INHERITED:
            self.use.unsure.append(Unsure(self._spot(around, node), _INHERITED[method], f"{text(parts[0])}::{method}"))

    def _managed(self, method: str, given: list[Node], spot: Spot, around: _Around) -> None:
        package = ""  # with several connections, the package of a caller does not say which one it uses
        if method in ("find", "getReference", "get") and given:
            entity = self.types.full_name(around.type.file, named(given[0])[0], around.type) if given[0].type == "class_literal" else ""
            self._entity_use(spot, READ, entity, package)
        elif method in ("persist", "merge", "remove", "saveOrUpdate", "save", "update", "delete") and given:
            entity, _ = self._receiver(given[0], around)
            if given[0].type == "object_creation_expression":
                entity = self.types.full_name(around.type.file, child(given[0], "type"), around.type)
            self._entity_use(spot, WRITE, entity, package)
        elif method in ("createQuery", "createNativeQuery", "createNamedQuery", "createStoredProcedureQuery", "createMutationQuery") and given:
            found = self._text(given[0], around) if method in ("createQuery", "createNativeQuery", "createMutationQuery") else None
            if found is None:
                self.use.unsure.append(Unsure(spot, READ, "query from a variable or by name"))
            elif method == "createNativeQuery":
                self._sql_use(spot, found.value, package, READ)
            else:
                self._jpql_use(spot, found.value, package)
                if not found.whole:
                    self.use.unsure.append(Unsure(spot, READ, "a part of the query from a variable"))

    # mapper files and what is left

    def _xml(self) -> None:
        groups: dict[tuple[str, str], list[MapperStatement]] = {}
        for item in self.mappers.statements():
            groups.setdefault((item.namespace, item.id), []).append(item)
        for (namespace, name), items in groups.items():
            owner = self.types.get(namespace)
            methods = [m for m in owner.methods if text(child(m, "name")) == name] if owner is not None else []
            for item in items:
                rel = READ if item.tag == "select" else WRITE
                if owner is None or len(methods) != 1:
                    spot = Spot(item.file, "", "function", (1, 1), item.line, item.line_end)
                    self.use.unsure.append(Unsure(spot, rel, f"{namespace}.{name} has no method in this source"))
                    continue
                spot = Spot(
                    owner.file.path, f"{owner.qualname}.{name}", "function", lines(methods[0]), item.line, item.line_end, item.file)
                for value, unsure in self._readable(item.texts):
                    if value:
                        self._sql_use(spot, value, owner.file.package, rel)
                    if unsure:
                        self.use.unsure.append(Unsure(spot, rel, unsure))

    def _left_over(self) -> None:
        """Text that is SQL by its look and went to no call that is known to run it."""
        for kind in self.types.all():
            for member in kind.members:
                if member.type in TYPE_NODES:
                    continue
                for node in walk(member):
                    if node.type != "string_literal" or (kind.file.path, node.start_byte) in self.used_text:
                        continue
                    body = "".join(text(c) for c in node.children if c.type not in ('"', '"""'))
                    if looks_like_sql(body):
                        is_method = member.type.endswith("method_declaration") or member.type.endswith("constructor_declaration")
                        name = f"{kind.qualname}.{text(child(member, 'name'))}" if is_method else kind.qualname
                        spot = Spot(kind.file.path, name, "function" if is_method else "class", lines(member if is_method else kind.node), *lines(node))
                        rel = rel_of(body)
                        self.use.unsure.append(Unsure(spot, rel, "SQL text that no known call runs"))
        self.use.accesses = list(dict.fromkeys(self.use.accesses))
        self.use.unsure = list(dict.fromkeys(self.use.unsure))

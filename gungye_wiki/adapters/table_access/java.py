"""Tables used by Java code: JPA entities and Spring Data repositories, MyBatis mappers, SQL text.

What a receiver is comes from its declared type, never from its name: `repository.save(x)` counts
only when `repository` is declared as a repository of an entity whose `@Table` names a table.
"""

from __future__ import annotations

import functools
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from gungye_wiki.adapters.call_graph.java_declarations import without_a_body
from gungye_wiki.adapters.route_map.spring_settings import documents
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, grammar_version, lines, named, parse, parse_loosely, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.yaml_tree import YamlUnread
from gungye_wiki.adapters.table_access.java_deletes import JavaDeletes
from gungye_wiki.adapters.table_access.java_types import (
    TYPE_NODES,
    JavaType,
    JavaTypes,
    annotations_of,
    argument,
    declared_inside,
    split_generic,
)
from gungye_wiki.adapters.table_access.jpql import read_jpql
from gungye_wiki.adapters.table_access.managed_changes import ManagedChanges
from gungye_wiki.adapters.table_access.mybatis_xml import Mappers, MapperStatement, Texts, XmlUnread, parse_xml
from gungye_wiki.adapters.table_access.querydsl import QueryDsl
from gungye_wiki.adapters.table_access.sql import VERSION as SQL_VERSION
from gungye_wiki.adapters.table_access.sql import HOLE, filled
from gungye_wiki.adapters.table_access.sql import UNREADABLE as _UNREADABLE
from gungye_wiki.adapters.table_access.sql import hole, looks_like_sql, read_sql, rel_of
from gungye_wiki.adapters.table_access.sql_values import sql_at
from gungye_wiki.domain.db_schema import TableName
from gungye_wiki.domain.framework_names import spring_physical
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.qualified_name import last, last_with_types
from gungye_wiki.domain.signs import begins_with
from gungye_wiki.domain.table_access import (
    CREATE,
    DEFAULT_BASE,
    DELETE,
    EITHER,
    READ,
    UPDATE,
    WRITE,
    Access,
    NamedAt,
    NamedTable,
    Spot,
    TableUse,
    Unsure,
    direction,
)

_SQL_SESSION = frozenset({"org.apache.ibatis.session.SqlSession", "org.mybatis.spring.SqlSessionTemplate"})
_SESSION_READS = frozenset({"selectOne", "selectList", "selectMap"})
_SESSION_WRITES = frozenset({"insert", "update", "delete"})

READS = {"java": (
    "jakarta.persistence", "org.hibernate", "org.springframework.data.jpa", "org.springframework.jdbc", "java.sql",
    "org.apache.ibatis", "com.querydsl")}  # the libraries it reads, as adapters/libraries/known.toml names them


def _names(prefixes: str, words: str) -> frozenset[str]:
    return frozenset(f"{p}.{w}" for p in prefixes.split() for w in words.split())


_JPA = "jakarta.persistence javax.persistence"
_ENTITY = _names(_JPA, "Entity")
_JPA_TABLE = _names(_JPA, "Table")
_COLUMN = _names(_JPA, "Column")
_QUERYDSL_TABLE = _names("com.querydsl.sql", "RelationalPathBase")
_ROW_TABLE = _names("org.springframework.data.relational.core.mapping", "Table")
_MANAGER = _names(_JPA, "EntityManager") | _names("org.hibernate", "Session")
_REPOSITORIES = _names("org.springframework.data.repository", """Repository CrudRepository ListCrudRepository
    PagingAndSortingRepository ListPagingAndSortingRepository""") | _names(
    "org.springframework.data.jpa.repository", "JpaRepository JpaRepositoryImplementation") | _names(
    "org.springframework.data.repository.reactive", "ReactiveCrudRepository")
_QUERY = _names("org.springframework.data.jpa.repository", "Query")
_ROW_QUERY = _names("org.springframework.data.jdbc.repository.query", "Query")
_MODIFYING = _names("org.springframework.data.jpa.repository", "Modifying") | _names(
    "org.springframework.data.jdbc.repository.query", "Modifying")
_PROCEDURE = _names("org.springframework.data.jpa.repository.query", "Procedure")
_MYBATIS = {f"org.apache.ibatis.annotations.{w}": w for w in "Select Insert Update Delete".split()}
_MYBATIS_PROVIDED = _names("org.apache.ibatis.annotations", "SelectProvider InsertProvider UpdateProvider DeleteProvider")
_JPA_CONNECTIONS = _names("org.springframework.data.jpa.repository.config", "EnableJpaRepositories")
_CONNECTIONS = _JPA_CONNECTIONS | _names(
    "org.mybatis.spring.annotation", "MapperScan")
_JDBC = _names("org.springframework.jdbc.core", "JdbcTemplate JdbcOperations") | _names(
    "org.springframework.jdbc.core.namedparam", "NamedParameterJdbcTemplate NamedParameterJdbcOperations") | _names(
    "org.springframework.jdbc.core.simple", "JdbcClient") | _names("java.sql", "Connection Statement")
_JDBC_CALLS = frozenset("""query queryForObject queryForList queryForMap queryForStream queryForRowSet update batchUpdate
    execute executeQuery executeUpdate executeLargeUpdate addBatch prepareStatement prepareCall sql""".split())
_ONLY_SQL = frozenset("prepareStatement prepareCall executeQuery executeUpdate executeLargeUpdate".split())  # no other library calls something so
_INHERITED = {
    **dict.fromkeys("""findById findAll findAllById findOne existsById exists count getById getOne getReferenceById
    findBy""".split(), READ),
    **dict.fromkeys("save saveAll saveAndFlush saveAllAndFlush".split(), WRITE),  # a new row or an old one: known when it runs
    **dict.fromkeys("delete deleteById deleteAll deleteAllById deleteInBatch deleteAllInBatch deleteAllByIdInBatch".split(), DELETE),
}
_IN_ONE_QUERY = frozenset("deleteInBatch deleteAllInBatch deleteAllByIdInBatch".split())
_MANAGED = {"persist": CREATE, "merge": WRITE, "save": WRITE, "saveOrUpdate": WRITE, "update": UPDATE, "remove": DELETE, "delete": DELETE}
_NO_TABLE = frozenset({"flush"})
_DERIVED_READ = ("find", "read", "get", "query", "search", "stream", "count", "exists")  # first words of a query name
_DERIVED_WRITE = ("delete", "remove")
_SITE_TYPES = frozenset({"EntityManager", "JdbcTemplate", "JdbcClient", "SqlSession", "SqlSessionTemplate"})
_SITE_ANNOTATIONS = frozenset({"Select", "Insert", "Update", "Delete"})
_OWN_BEANS = ("LocalContainerEntityManagerFactoryBean", "LocalSessionFactoryBean")
_OWN_TYPES = ("PhysicalNamingStrategy", "ImplicitNamingStrategy")
_OWN_KEYS = ("physical_naming_strategy", "implicit_naming_strategy")
_SNAKE = frozenset({"SpringPhysicalNamingStrategy", "CamelCaseToUnderscoresNamingStrategy"})
_AS_WRITTEN = frozenset({"PhysicalNamingStrategyStandardImpl"})
_NEUTRAL = frozenset({"SpringImplicitNamingStrategy", "ImplicitNamingStrategyJpaCompliantImpl"})  # a class keeps its own name
_INSERT = _names("org.springframework.jdbc.core.simple", "SimpleJdbcInsert SimpleJdbcInsertOperations")
_JOIN_TABLE = _names(_JPA, "JoinTable")
_TO_MANY = {n: n.rpartition(".")[2] for n in _names(_JPA, "OneToMany ManyToMany OneToOne ManyToOne")}
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "s": " ", "\n": ""}


@dataclass(frozen=True)
class _Text:
    """A string expression with holes for what is not a literal."""

    value: str
    whole: bool  # no holes


def _formatted(template: str, mark: str) -> str:
    """A `String.format` template with `mark` in the place of each value; `%%` is one percent sign."""
    out, at = "", 0
    while (start := template.find("%", at)) >= 0:
        end = start + 1
        if template[end:end + 1] == "%":
            out, at = out + template[at:end], end + 1
            continue
        while end < len(template) and template[end] in "0123456789$-#+,(<.":
            end += 1
        if template[end:end + 1].isalpha():
            end += 2 if template[end] in "tT" else 1
            out += template[at:start] + mark
        else:
            out += template[at:end]
        at = end
    return out + template[at:]


@dataclass
class _Around:
    """Where a node is: its type, its method and what the method declares."""

    type: JavaType
    routine: Node | None  # the method or constructor; None: the type itself
    spot_lines: tuple[int, int]
    names: dict[str, list[tuple[Node | None, Node | None]]]
    changed: set[str]

    @property
    def name(self) -> str:
        return self.type.qualname if self.routine is None else self.type.name_of(self.routine)


class JavaTableReader:
    name = "java-tables"
    version = f"13+{grammar_version('tree-sitter-java')}+{SQL_VERSION}"

    def language(self, rel_path: str) -> str | None:
        if rel_path.endswith(".java"):
            return "java"
        if _is_settings(rel_path):
            return "settings"
        return "mapper-config" if rel_path.endswith(".xml") and rel_path.rsplit("/", 1)[-1] != "pom.xml" else None

    def count_sites(self, files: dict[str, str]) -> int:
        """The places that look like table use, to notice a reader that finds nothing."""
        return sum(_sites(t) for n, t in files.items() if n.endswith(".java")) + sum(
            "<mapper" in t and "namespace" in t for n, t in files.items() if n.endswith(".xml"))

    def read(self, files: dict[str, str]) -> TableUse:
        return _Source(files).use


def _is_settings(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    if name.startswith(("application", "bootstrap")):
        return name.endswith((".properties", ".yml", ".yaml"))
    return name.startswith(("hibernate", "jpa")) and name.endswith(".properties")


def _sites(source: str) -> int:
    if not any(word in source for word in ("Repository", "@", "EntityManager", "Jdbc", "SqlSession")):
        return 0  # cheap: none of the places below can be in such a file
    count = 0
    for node in walk(parse_loosely("java", source.encode("utf-8"))):
        if node.type in ("superclass", "extends_interfaces"):
            extended = [t for c in named(node) for t in (named(c) if c.type == "type_list" else [c])]
            count += sum(text(split_generic(t)[0]).endswith("Repository") for t in extended)
        elif node.type == "annotation":
            count += text(child(node, "name")).rsplit(".", 1)[-1] in _SITE_ANNOTATIONS
        elif node.type == "type_identifier":
            count += text(node) in _SITE_TYPES
    return count


def _sets_own_naming(source: str) -> bool:
    """Whether Java code builds the persistence unit or names a naming strategy itself."""
    if not any(word in source for word in (*_OWN_BEANS, *_OWN_TYPES, *_OWN_KEYS)):
        return False
    for node in walk(parse_loosely("java", source.encode("utf-8"))):
        if node.type in ("identifier", "type_identifier"):
            if text(node) in _OWN_BEANS or text(node).startswith(_OWN_TYPES):
                return True
        elif node.type == "string_literal":
            value = text(node).strip('"')
            if any(k in value for k in _OWN_KEYS) or any(part.startswith(_OWN_TYPES) for part in value.split(".")):
                return True
    return False


def _names_strategy(key: str) -> bool:
    """Whether a setting decides how table names are made. How JSON names are made is another thing."""
    lower = key.lower()
    joined = lower.replace("-", "").replace("_", "")
    if joined.endswith(("physicalstrategy", "implicitstrategy", "physicalnamingstrategy", "implicitnamingstrategy")):
        return True
    for written in ("naming-strategy", "naming_strategy"):
        if lower.endswith(written):
            return not lower.removesuffix(written).endswith(("property-", "property_"))
    return False


def _pairs(name: str, source: str) -> Iterator[tuple[str, str | None]]:
    """(key, value) of a settings file or of the elements of an XML file."""
    if not name.endswith(".xml"):
        yield from ((key, value) for document in documents(name, source) for key, value, _ in document)
        return
    for element in parse_xml(source).below():
        if key := element.attrs.get("name") or element.attrs.get("key"):
            yield key, element.attrs.get("value", "".join(p for p in element.parts if isinstance(p, str)))


def _chosen_strategies(files: dict[str, str]) -> set[str]:
    """Class names of the strategies the files choose; "?" for one that cannot be read."""
    chosen: set[str] = set()
    for name, source in files.items():
        if name.endswith(".java") or "strategy" not in source.lower():
            continue
        try:
            for key, value in _pairs(name, source):
                if _names_strategy(key) and (value is None or value.split()):
                    chosen.add("?" if value is None else value.split()[0].rpartition(".")[2])
        except (YamlUnread, XmlUnread):
            chosen.add("?")
    return chosen


def _naming(files: dict[str, str]) -> str:
    """How JPA table names are made: `snake` | `as written`, or why that is not known."""
    code = [t for n, t in files.items() if n.endswith(".java")]
    if any(_sets_own_naming(t) for t in code):
        return "the code sets its own naming strategy"
    chosen = _chosen_strategies(files) - _NEUTRAL
    if len(chosen) > 1 or chosen - _SNAKE - _AS_WRITTEN:
        return "a naming strategy is configured that is not known here"
    if chosen:
        return "snake" if chosen <= _SNAKE else "as written"
    boot = any("org.springframework.boot" in t for t in code)
    return "snake" if boot else "without Spring Boot its naming rule is not known"


@dataclass(frozen=True)
class _Relation:
    target: str
    cascade: frozenset[str]
    orphan: bool
    via: str


@dataclass(frozen=True)
class _EntityTable(NamedTable):
    # Unannotated fields supplement a resolved definition, never establish a table by themselves.
    fields: tuple[tuple[str, int, int], ...] = ()


class _Inferred(Access):
    heuristic = True


@dataclass(frozen=True)
class _NamingGap(Unsure):
    candidates: tuple[str, ...] = ()


def _replace_ident(raw: str, ident: str, replacement: str) -> str:
    def is_id(ch: str) -> bool:
        return ch.isalnum() or ch in "_$"

    at, n = 0, len(ident)
    while (pos := raw.find(ident, at)) != -1:
        before_ok = pos == 0 or not is_id(raw[pos - 1])
        after_ok = pos + n == len(raw) or not is_id(raw[pos + n])
        if before_ok and after_ok:
            return raw[:pos] + replacement + raw[pos + n:]
        at = pos + 1
    return raw


def _quoted_prefix(raw: str) -> tuple[str, str]:
    stripped = raw.lstrip()
    if not stripped.startswith('"'):
        return "", raw
    end = stripped.find('"', 1)
    if end <= 1:
        return "", raw
    lit, rest = stripped[1:end], stripped[end + 1:].lstrip()
    if rest.startswith("+") and all(c.isascii() and (c.isalnum() or c == "_") for c in lit):
        return lit, rest[1:]
    return "", raw


def _camel_underscores(name: str, *, digits: bool) -> str:
    out: list[str] = []
    for idx, ch in enumerate(name):
        if idx and ch.isascii() and ch.isupper():
            prev = name[idx - 1]
            if prev.isascii() and (prev.islower() or (digits and prev.isdigit())):
                out.append("_")
        out.append(ch)
    return "".join(out)


def _session_fragments(value: str) -> list[str]:
    head, *tails = value.split(HOLE)
    fragments = [head]
    for tail in tails:
        end = 0
        while end < len(tail) and "0" <= tail[end] <= "9":
            end += 1
        if end:
            fragments.append(tail[end:])
        else:
            fragments[-1] += HOLE + tail
    return fragments


def _physical_rule(kind: JavaType, inherited: bool) -> tuple[str, str] | None:
    """Read only straight-line transformations of the identifier parameter."""
    methods = kind.named("toPhysicalTableName")
    if not methods and inherited:
        return "snake", ""
    if len(methods) != 1:
        return None
    method = methods[0]
    params = named(child(method, "parameters"))
    body = child(method, "body")
    if not params or child(params[0], "name") is None or body is None:
        return None
    name = text(child(params[0], "name"))
    local: dict[str, str] = {}
    for statement in named(body):
        if statement.type == "local_variable_declaration":
            variables = [v for v in named(statement) if v.type == "variable_declarator"]
            if len(variables) != 1 or (value := child(variables[0], "value")) is None:
                return None
            local[text(child(variables[0], "name"))] = text(value)
            continue
        if statement.type != "return_statement" or not named(statement):
            return None
        expr = named(statement)[0]
        if expr.type in ("method_invocation", "object_creation_expression"):
            constructor = child(expr, "name") or child(expr, "type")
            if constructor is not None and text(constructor) in ("Identifier", "toIdentifier", "getIdentifier"):
                args = named(child(expr, "arguments"))
                if not args:
                    return None
                expr = args[0]
        raw = text(expr)
        for key, val in reversed(local.items()):
            if len(raw) > 2048:
                return None
            raw = _replace_ident(raw, key, val)
        prefix, rest = _quoted_prefix(raw)
        value_text = "".join(rest.split())
        start = name + ".getText()"
        if inherited and value_text.startswith("super.toPhysicalTableName(" + name + ",") and value_text.endswith(").getText()"):
            return "snake", prefix
        for lower in (".toLowerCase()", ".toLowerCase(Locale.ROOT)", ".toLowerCase(Locale.ENGLISH)"):
            if value_text == start + lower:
                return "lower", prefix
            if value_text in {start + f'.replaceAll("{pattern}","$1_$2")' + lower for pattern in (
                "([a-z])([A-Z])", "([a-z0-9])([A-Z])", "([a-z\\\\d])([A-Z])")}:
                return "letters" if "([a-z])" in value_text else "split", prefix
    return None


class _Source:
    def __init__(self, files: dict[str, str]) -> None:
        self.use = TableUse()
        self.types = JavaTypes()
        self.mappers = Mappers()
        self.naming = _naming(files)
        for name, source in one_by_one(sorted(files.items())):
            if _is_settings(name):
                continue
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
        self.xml_statements: dict[str, list[MapperStatement]] = {}
        for item in self.mappers.statements():
            self.xml_statements.setdefault(f"{item.namespace}.{item.id}", []).append(item)
        self.called_xml: set[str] = set()
        self.path_of_root = {f.root.id: f.path for f in self.types.files.values()}
        self.connections = self._connections()
        self.deletes = JavaDeletes(self.types, self._constant)
        self.named: dict[str, NamedAt] = {}
        self.inferred: dict[str, str] = {}
        self.candidates: dict[str, tuple[str, ...]] = {}
        self.rule = self._custom_rule(files)
        self.entities: dict[str, TableName | str] = {
            t.full_name: self._table_of(t) for t in self.types.all() if self._marked(t, t.node, _ENTITY | _ROW_TABLE)
        }
        self.query_tables: dict[str, TableName] = {}  # full name of a class that QueryDSL made for SQL -> its table
        self.repositories = {
            t.full_name: e for t in self.types.all() if t.is_interface and (e := self._entity_of(t, {}, 0)) is not None
        }
        self.relations = {t.full_name: tuple(self._relations(t)) for t in self.types.all() if t.full_name in self.entities}
        self._named_tables()
        self.dsl, self.managed = QueryDsl(self), ManagedChanges(self)
        for kind in self.types.all():
            self._type(kind)
        self.managed.finish()
        self._generated()
        self._xml()
        self._left_over()
        for root, why in self.types.declared.unread.items():
            self.use.unread[self.path_of_root[root]] = f"parse_error: {why}"

    # what the types say

    def _marked(self, around: JavaType, declaration: Node, wanted: Iterable[str]) -> Node | None:
        names = frozenset(wanted)
        return next((a for a in annotations_of(declaration) if self._annotation(around, a, names)), None)

    def _annotation(self, around: JavaType, node: Node, names: frozenset[str]) -> str:
        return self.types.could_be(around.file, child(node, "name"), names)

    def _connections(self) -> list[tuple[tuple[str, ...], str]]:
        """(packages of its repositories, name) of each connection, when the source configures more than one."""
        found = []
        self.entity_packages: dict[str, tuple[str, ...] | None] = {}  # connection -> packages of its entities; None = not known
        for kind in self.types.all():
            for mark in annotations_of(kind.node):
                if self._annotation(kind, mark, _CONNECTIONS):
                    values = argument(mark, "basePackages") or argument(mark, "value") or argument(mark, "basePackageClasses")
                    # Without an attribute Spring looks in the package of the class itself.
                    packages = self._packages([values], kind) if values is not None else (kind.file.package,)
                    found.append((packages or (), f"db:{kind.qualname}"))
                    if self._annotation(kind, mark, _JPA_CONNECTIONS):
                        self.entity_packages[f"db:{kind.qualname}"] = self._scanned(kind, mark)
        return found if len(found) > 1 else []

    def _packages(self, values: Iterable[Node], kind: JavaType) -> tuple[str, ...] | None:
        """Packages named by texts, or by a class in them; None when one of them cannot be read."""
        found: list[str] = []
        for value in values:
            if value.type in ("element_value_array_initializer", "array_initializer", "array_creation_expression"):
                inside = child(value, "value") if value.type == "array_creation_expression" else value
                name = self._packages(named(inside), kind) if inside is not None else None
                if name is None:
                    return None
                found += name
            elif value.type == "class_literal":
                owner = self.types.full_name(kind.file, named(value)[0], kind)
                if not owner:
                    return None
                known = self.types.get(owner)
                found.append(known.file.package if known is not None else owner.rpartition(".")[0])
            elif written := self._constant(value, kind):
                found.append(written)
            else:
                return None
        return tuple(found)

    def _scanned(self, kind: JavaType, mark: Node) -> tuple[str, ...] | None:
        """The packages in which the entity manager factory of a connection looks for entities."""
        ref = argument(mark, "entityManagerFactoryRef")
        name = self._constant(ref, kind) if ref is not None else "entityManagerFactory"
        beans = [(t, m) for t in self.types.all() for m in t.methods if text(child(m, "name")) == name]
        owner, node = beans[0] if len(beans) == 1 else (kind, kind.node)
        found: list[str] = []
        for call in walk(node):
            if call.type == "method_invocation" and text(child(call, "name")) in ("packages", "setPackagesToScan"):
                packages = self._packages(named(child(call, "arguments")), owner)
                if packages is None:
                    return None
                found += packages
        return tuple(found) or None

    def _base_of(self, entity: str, package: str) -> str:
        """The connection of a repository's package; without one, of the entity's own package."""
        if package or not self.connections:
            return self._base(package)
        owner = self.types.get(entity)
        if owner is None or None in self.entity_packages.values():
            return ""
        names = {
            name for name, packages in self.entity_packages.items()
            if any(f"{owner.file.package}.".startswith(f"{p}.") for p in packages or ())}
        return names.pop() if len(names) == 1 else ""

    def _base(self, package: str) -> str:
        """The connection used by a repository or mapper of this package; "" when it is not settled."""
        if not self.connections:
            return DEFAULT_BASE
        names = {n for packages, n in self.connections if any(f"{package}.".startswith(f"{p}.") for p in packages)}
        return names.pop() if len(names) == 1 else ""

    def _custom_rule(self, files: dict[str, str]) -> tuple[str, str] | None:
        chosen = _chosen_strategies(files) - _NEUTRAL
        found = []
        for kind in self.types.all():
            parents = {last(text(p)) for p in kind.parents()}
            if parents & (_SNAKE | _AS_WRITTEN | {"PhysicalNamingStrategy"}) and (not chosen or last(kind.qualname) in chosen):
                found.append((kind, bool(parents & _SNAKE)))
        if found and len(chosen) <= 1:
            self.naming = "the code sets its own naming strategy"
            if len(found) == 1:
                return _physical_rule(*found[0])
        return None

    def _table_of(self, kind: JavaType) -> TableName | str:
        """The table an entity names, or why it is not known."""
        mark = self._marked(kind, kind.node, _JPA_TABLE)
        value = argument(mark, "name") if mark is not None else None
        if mark is None and (mark := self._marked(kind, kind.node, _ROW_TABLE)) is not None:
            value = argument(mark, "value") or argument(mark, "name")
        name = self._constant(value, kind) if value is not None else None
        at = lines(mark) if mark is not None and name else (kind.node.start_point.row + 1, required(kind.node, "name").end_point.row + 1)
        self.named[kind.full_name] = NamedAt(kind.file.path, at[0], at[1], "" if name else kind.qualname)
        if value is not None and not name:
            return f"{kind.qualname} names its table with a variable"
        is_jpa = self._marked(kind, kind.node, _ENTITY) is not None
        explicit = bool(name)
        if not name:
            entity = self._marked(kind, kind.node, _ENTITY)
            given = argument(entity, "name") if entity is not None else None
            name = self._constant(given, kind) if given is not None else last(kind.qualname)
            explicit = given is not None
            if not is_jpa or not name or self.naming.startswith("without Spring Boot"):
                return f"{kind.qualname} names no table; {self.naming if is_jpa else 'its naming rule is not known'}"
        name = name.strip("`\"")
        if is_jpa and self.naming not in ("snake", "as written") and not self.naming.startswith("without Spring Boot"):
            if self.rule:
                mode, prefix = self.rule
                if mode in ("split", "letters"):
                    name = _camel_underscores(name, digits=mode == "split")
                name = prefix + (spring_physical(name) if mode == "snake" else name.lower())
                self.inferred[kind.full_name] = "table name derived from a custom naming strategy"
            elif explicit and name and all(c.isascii() and (c.islower() or c.isdigit() or c == "_") for c in name):
                self.inferred[kind.full_name] = "explicit entity table name; source configures a custom naming strategy"
            else:
                choices = tuple(dict.fromkeys((spring_physical(name) or name.lower(), name)))
                self.candidates[kind.full_name] = choices
                return f"{kind.qualname}: {self.naming}; candidates: {', '.join(choices)}"
            if explicit and self.named[kind.full_name].by_default:
                self.named[kind.full_name] = NamedAt(kind.file.path, *lines(self._marked(kind, kind.node, _ENTITY)))
        if is_jpa and self.naming == "snake" and not (name := spring_physical(name)):
            return f"{kind.qualname}: the default name differs between versions"
        if mark is None:
            return TableName("", name)
        holder = argument(mark, "catalog") or argument(mark, "schema")
        schema = self._constant(holder, kind) if holder is not None else ""
        return TableName(schema, name) if schema is not None else f"{kind.qualname} names its schema with a variable"

    def _named_tables(self) -> None:
        found: list[NamedTable] = []
        for kind in self.types.all():
            table = self.entities.get(kind.full_name)
            named_here = kind.full_name in self.inferred or (kind.full_name in self.named and not self.named[kind.full_name].by_default)
            if isinstance(table, TableName) and named_here and self._marked(kind, kind.node, _ENTITY):
                found.append(_EntityTable(table, self.named[kind.full_name], tuple(self._entity_columns(kind)),
                                          fields=tuple(self._field_columns(kind))))
            elif any(self.types.could_be(kind.file, split_generic(p)[0], _QUERYDSL_TABLE, kind) for p in kind.parents()):
                for item in self._querydsl_table(kind):
                    found.append(item)
                    self.query_tables[kind.full_name], self.named[kind.full_name] = item.table, item.at
        # With several connections nothing says that two classes mean the same table.
        times = Counter(item.table.name for item in found)
        self.use.named = [item for item in found if not self.connections or times[item.table.name] == 1]

    def _field_columns(self, kind: JavaType) -> Iterator[tuple[str, int, int]]:
        excluded = _names(_JPA, "Transient Embedded EmbeddedId ElementCollection JoinColumn JoinColumns") | _TO_MANY.keys()
        for member in kind.members:
            if member.type != "field_declaration" or self._marked(kind, member, excluded):
                continue
            mark = self._marked(kind, member, _COLUMN)
            if mark is not None and argument(mark, "name") is not None:
                continue
            if any(c.type in ("static", "transient") for m in named(member) if m.type == "modifiers" for c in m.children):
                continue
            for variable in named(member):
                if variable.type == "variable_declarator":
                    name = text(child(variable, "name"))
                    if name := spring_physical(name) if self.naming == "snake" else name:
                        yield name, *lines(variable)

    def _entity_columns(self, kind: JavaType) -> Iterator[tuple[str, int, int]]:
        for member in kind.members:
            mark = self._marked(kind, member, _COLUMN)
            value = argument(mark, "name") if mark is not None else None
            name = (self._constant(value, kind) or "").strip("`\"") if value is not None else ""
            if name and (name := spring_physical(name) if self.naming == "snake" else name):
                yield name, *lines(mark)

    def _querydsl_table(self, kind: JavaType) -> list[NamedTable]:
        """`super(QOrder.class, forVariable(variable), "null", "orders")`; the text "null" is no schema."""
        said: dict[TableName, NamedAt] = {}
        columns = []
        for node in walk(kind.node):
            if node.type == "explicit_constructor_invocation" and text(node).startswith("super"):
                given = named(child(node, "arguments"))
                if len(given) >= 4 and all(a.type == "string_literal" for a in given[-2:]):
                    schema, name = (self._literal(a) or "" for a in given[-2:])
                    said.setdefault(TableName("" if schema == "null" else schema, name), NamedAt(kind.file.path, *lines(node)))
            elif node.type == "method_invocation" and text(child(node, "name")) == "named":
                holder, given = child(node, "object"), named(child(node, "arguments"))
                if holder is not None and text(holder).rpartition(".")[2] == "ColumnMetadata" and given and (column := self._literal(given[0])):
                    columns.append((column, *lines(node)))
        return [NamedTable(table, at, tuple(columns)) for table, at in said.items() if table.name] if len(said) == 1 else []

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

    def _declares(self, kind: JavaType, method: str, given: int, depth: int = 0) -> bool:
        """Whether this source declares such a method that can be called with so many arguments."""
        for one in kind.named(method):
            listed = named(child(one, "parameters"))
            if len(listed) == given or listed and listed[-1].type == "spread_parameter" and given >= len(listed) - 1:
                return True
        parents = (self.types.get(self.types.full_name(kind.file, split_generic(p)[0], kind)) for p in kind.parents())
        return depth < 6 and any(p is not None and self._declares(p, method, given, depth + 1) for p in parents)

    # reports

    def _spot(self, around: _Around, node: Node) -> Spot:
        return Spot(around.type.file.path, around.name, "class" if around.routine is None else "function", around.spot_lines, *lines(node))

    def _relations(self, kind: JavaType) -> Iterator[_Relation]:
        for member in kind.members:
            if member.type not in ("field_declaration", "method_declaration"):
                continue
            mark = self._marked(kind, member, _TO_MANY)
            if mark is None or (declared := child(member, "type")) is None:
                continue
            cascade = argument(mark, "cascade")
            orphan = argument(mark, "orphanRemoval")
            if cascade is None and orphan is None:
                continue
            options = frozenset(text(n) for n in walk(cascade) if n.type == "identifier") if cascade is not None else frozenset()
            target = argument(mark, "targetEntity")
            raw, args = split_generic(declared)
            node = named(target)[0] if target is not None and target.type == "class_literal" else args[-1] if args else raw
            entity = self.types.full_name(kind.file, node, kind)
            if member.type == "method_declaration":
                getter = text(child(member, "name"))
                if not getter.startswith("get") or len(getter) <= 3 or named(child(member, "parameters")):
                    continue
                fields = [getter[3].lower() + getter[4:]]
            else:
                fields = [text(child(v, "name")) for v in named(member) if v.type == "variable_declarator"]
            for field in fields:
                via = f"cascade via {kind.qualname}.{field} ({kind.file.path}:{lines(mark)[0]})"
                yield _Relation(entity, options, orphan is not None and text(orphan).lower() == "true", via)

    def _cascade(self, spot: Spot, entity: str, package: str, word: str, deleting: bool) -> None:
        allowed = {"ALL", "REMOVE"} if deleting else {"ALL", "PERSIST", "MERGE"}
        visited: set[str] = {entity}
        pending = [entity]
        while pending:
            for edge in self.relations.get(pending.pop(), ()):
                if not (allowed & edge.cascade or deleting and edge.orphan):
                    continue
                if edge.target in visited:
                    continue
                if edge.target in self.entities:
                    visited.add(edge.target)
                    pending.append(edge.target)
                self._record_entity(spot, DELETE if deleting else WRITE, edge.target, package, word, via=edge.via)

    def _entity_use(
        self, spot: Spot, rel: str, entity: str, package: str, word: str = "", *, in_query: bool = False, by_repository: bool = False,
    ) -> None:
        self._record_entity(spot, rel, entity, package, word, in_query=in_query, by_repository=by_repository)
        if not in_query and word in ("save", "saveAll", "saveAndFlush", "saveAllAndFlush", "persist", "merge",
                                     "delete", "deleteById", "deleteAll", "deleteAllById", "remove"):
            self._cascade(spot, entity, package, word, rel == DELETE)

    def _record_entity(
        self, spot: Spot, rel: str, entity: str, package: str, word: str, *, in_query: bool = False,
        by_repository: bool = False, via: str = "",
    ) -> None:
        table = self.entities.get(entity)
        base, why = self._base_of(entity, package), ""
        if rel == DELETE:
            rel, word, why = self.deletes.of(entity, word, by_repository=by_repository, in_query=in_query)
        if isinstance(table, TableName) and base:
            access = _Inferred if via or entity in self.inferred else Access
            why = "; ".join(filter(None, (via, why, self.inferred.get(entity))))
            self.use.accesses.append(access(spot, rel, table, base, self.named[entity], word if rel != READ else "", why))
        elif not via and entity in self.types.types and table is None and not self._is_entity_like(entity):
            return  # a document or another store: no table of a database
        else:
            reason = "one of several connections" if isinstance(table, TableName) else table or "the entity is not in this source"
            if via:
                reason = f"{via}: {reason}"
            if entity in self.candidates:
                self.use.unsure.append(_NamingGap(spot, rel, reason, candidates=self.candidates[entity]))
            else:
                self.use.unsure.append(Unsure(spot, rel, reason))

    def _is_entity_like(self, entity: str) -> bool:
        return self.types.get(entity) is None  # defined twice: which one is meant is not known

    def _sql_use(self, spot: Spot, value: str, package: str, rel: str, xml: NamedAt | None = None) -> None:
        found, base = read_sql(value), self._base(package)
        if not base and found.uses:
            self.use.unsure += [Unsure(spot, r, "one of several connections") for r in sorted({direction(r) for r, _, _ in found.uses})]
            return
        if xml is not None:
            self.use.named.extend(NamedTable(t, xml, base=base) for t in dict.fromkeys(t for _, t, _ in found.uses))
        self.use.accesses += [Access(spot, direction(r) if xml else r, t, base, named=xml, said=word) for r, t, word in found.uses]
        self.use.statements.append(sql_at(spot, base, value))
        if found.unsure:
            self.use.unsure.append(Unsure(spot, found.open_rel(value, rel), found.unsure))

    def _jpql_use(self, spot: Spot, value: str, package: str, own: str = "") -> None:
        query = read_jpql(value.replace("#{#entityName}", "anc_own_entity"))
        names, rel, word, aliases = query.names, query.rel, query.word, dict(query.aliases)
        if query.open_part:
            known = names and HOLE not in names[0]  # then only what is read can be missing
            self.use.unsure.append(Unsure(spot, READ if known else rel, "a part of the query from a variable"))
        if not names:
            self.use.unsure.append(Unsure(spot, rel, "unreadable JPQL"))
        for number, name in enumerate(names):
            how = rel if number == 0 else READ
            if HOLE in name:
                continue
            if "." in name and self._joined(spot, name, aliases, own, package):
                continue
            if name == "anc_own_entity":
                self._entity_use(spot, how, own, package, word, in_query=True)
                continue
            found = [e for e in self.entities if e == name or e.rpartition(".")[2] == name]
            if len(found) == 1:
                self._entity_use(spot, how, found[0], package, word, in_query=True)
                if query.also_updates and number == 0:
                    self._entity_use(spot, UPDATE, found[0], package, "ON CONFLICT DO UPDATE")
            else:  # `o.items` follows a mapping to an entity that the query does not name
                self.use.unsure.append(Unsure(spot, how, name))

    # text

    def _literal(self, node: Node) -> str | None:
        """The content of one string literal, which then counts as read."""
        if node.type != "string_literal":
            return None
        self.used_text.add((self._path_of(node), node.start_byte))
        body = ""
        for part in node.children:
            if part.type == "escape_sequence":
                written = text(part)[1:]
                body += _ESCAPES.get(written[:1], written[:1]) + written[1:]
            elif part.type not in ('"', '"""'):
                body += text(part)
        return body

    def _path_of(self, node: Node) -> str:
        while node.parent is not None:
            node = node.parent
        return self.path_of_root[node.id]

    def _constant(self, node: Node, kind: JavaType) -> str | None:
        found = self._text(node, _Around(kind, None, lines(kind.node), {}, set()), 0)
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
            return _Text(_formatted(found.value, hole(node.start_byte)), found.whole and "%" not in found.value) if found else None
        if kind == "identifier":
            return self._named_text(text(node), around, depth)
        if kind == "field_access":
            holder = required(node, "object")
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
        final = any(w.type == "final" for c in declaration.named_children if c.type == "modifiers" for w in c.children)
        if not final and declaration.type != "constant_declaration" and not owner.is_interface:
            return None
        inside = _Around(owner, None, lines(owner.node), {}, set())
        return self._text(child(declarator, "value"), inside, depth + 1)

    # one type

    def _type(self, kind: JavaType) -> None:
        entity = self.repositories.get(kind.full_name)
        for member in kind.members:
            if member.type in TYPE_NODES:
                continue
            is_method = member.type in ("method_declaration", "constructor_declaration", "compact_constructor_declaration")
            if is_method:
                around = _Around(kind, member, lines(member), *declared_inside(member))
                if member.type == "method_declaration" and kind.is_interface and child(member, "body") is None:
                    self._declared(kind, member, around, entity)
                    continue
            else:
                around = _Around(kind, None, lines(kind.node), {}, set())
            for node in walk(member):
                if node.type == "method_invocation":
                    if not self.dsl.call(node, around):
                        self._call(node, around)
                        self.managed.call(node, around, member)
                elif node.type in ("assignment_expression", "update_expression"):
                    self.managed.assigned(node, around, member)
                elif node.type == "object_creation_expression":
                    self.dsl.created(node, around)
                elif node.type == "method_reference":
                    self._reference(node, around)

    def _generated(self) -> None:
        """Methods that a repository inherits from an interface of this source: Spring Data makes them too,
        unless a class named `<interface>Impl` or `<repository>Impl` has them."""
        found: dict[tuple[str, int], list[tuple[JavaType, Node, str, str]]] = {}
        for name, entity in self.repositories.items():
            owner = self.types.get(name)
            if owner is None:
                continue
            above = self._interfaces(owner)
            custom = [
                (t, m)
                for label in [owner.qualname, *(k.qualname for k in above)]
                for t in self.types.all() if last(t.qualname) == f"{last(label)}Impl" for m in t.methods
            ]
            own = [*custom, *((owner, m) for m in owner.methods)]
            for kind in above:
                for method in kind.methods if kind.full_name not in self.repositories else ():
                    if child(method, "body") is not None or (replaced := self._replaced(kind, method, own)) is True:
                        continue
                    if replaced is None:
                        spot = self._spot(_Around(kind, method, lines(method), {}, set()), method)
                        self.use.unsure.append(Unsure(
                            spot, self._does(kind, method), f"whether {owner.qualname} has a method of its own instead is not certain"))
                        continue
                    found.setdefault((kind.full_name, method.start_byte), []).append((kind, method, entity, owner.file.package))
        for items in found.values():
            kind, method, entity, package = items[0]
            around = _Around(kind, method, lines(method), *declared_inside(method))
            if len({(e, p) for _, _, e, p in items}) > 1:
                self.use.unsure.append(Unsure(self._spot(around, method), self._does(kind, method), "several repositories have this method"))
            else:
                self._declared(kind, method, around, entity, package)

    @staticmethod
    def _replaced(kind: JavaType, method: Node, own: list[tuple[JavaType, Node]]) -> bool | None:
        """Whether one of `own` stands for the inherited `method`: the same types do. None: as many parameters of other types may."""
        same = [(t, m) for t, m in own if text(child(m, "name")) == text(child(method, "name"))
                and len(named(child(m, "parameters"))) == len(named(child(method, "parameters")))]
        if any(last_with_types(t.name_of(m)) == last_with_types(kind.name_of(method)) for t, m in same):
            return True
        if same and kind.parameters:  # `interface Base<T> { void keep(T given); }`: any type can stand for T
            return True
        return None if same else False

    def _interfaces(self, kind: JavaType, depth: int = 0) -> list[JavaType]:
        found: list[JavaType] = []
        for parent in kind.parents() if depth < 6 else ():
            own = self.types.get(self.types.full_name(kind.file, split_generic(parent)[0], kind))
            if own is not None and own.is_interface:
                found += [own, *self._interfaces(own, depth + 1)]
        return found

    def _declared(self, kind: JavaType, method: Node, around: _Around, entity: str | None, package: str = "") -> None:
        """An interface method without a body: a repository query or a mapper statement."""
        name, package = text(child(method, "name")), package or kind.file.package
        spot = self._spot(around, method)
        for mark in annotations_of(method):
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
        query, does = self._marked(kind, method, _QUERY | _ROW_QUERY), self._does(kind, method)
        if query is not None:
            asked = argument(query, "value")
            native = argument(query, "nativeQuery")
            found = self._text(asked, around)
            if found is None:
                self.use.unsure.append(Unsure(spot, does, "query from a variable or by name"))
            elif self._annotation(kind, query, _ROW_QUERY) or native is not None and text(native) == "true":
                own = self.entities.get(entity)
                if "#{#entityName}" in found.value and isinstance(own, TableName):
                    self.use.unsure.append(Unsure(spot, rel_of(found.value, does), "entity name inside native SQL"))
                self._sql_use(spot, functools.reduce(lambda t, opening: filled(t, opening, lambda: "?"), (":#{", "?#{", "#{"), found.value), package, does)
            else:
                self._jpql_use(spot, found.value, package, entity)
            if (count := argument(query, "countQuery")) is not None:
                counted = self._text(count, around)
                if counted is None:
                    self.use.unsure.append(Unsure(spot, READ, "query from a variable or by name"))
                elif native is not None and text(native) == "true":
                    self._sql_use(spot, counted.value, package, READ)
                else:
                    self._jpql_use(spot, counted.value, package, entity)
        elif self._marked(kind, method, _PROCEDURE) is not None:
            self.use.unsure.append(Unsure(spot, EITHER, "stored procedure"))
        elif name in _INHERITED:
            self._entity_use(spot, _INHERITED[name], entity, package, name, in_query=name in _IN_ONE_QUERY, by_repository=True)
        elif begins_with(name, _DERIVED_READ):
            self._entity_use(spot, READ, entity, package)
        elif begins_with(name, _DERIVED_WRITE):
            self._entity_use(spot, DELETE, entity, package, name)
        else:
            self.use.unsure.append(Unsure(spot, does, f"{kind.qualname}.{name} is no query by name"))

    def _does(self, kind: JavaType, method: Node) -> str:
        """What a repository method does as far as its marks and its name say."""
        if self._marked(kind, method, _MODIFYING) is not None:
            return WRITE
        if self._marked(kind, method, _QUERY | _ROW_QUERY) is not None:
            return READ  # Spring Data runs a change only with `@Modifying`
        name = text(child(method, "name"))
        if self._marked(kind, method, _PROCEDURE) is not None:
            return EITHER
        return _INHERITED.get(name) or (READ if begins_with(name, _DERIVED_READ) else WRITE if begins_with(name, _DERIVED_WRITE) else EITHER)

    def _scripts(self, value: str, namespace: str) -> list[tuple[str, str]]:
        if not value.lstrip().startswith("<script>"):
            value = filled(filled(value, "#{", lambda: "?"), "${", lambda: hole(0))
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
        within = around.type
        if node is not None and node.type == "identifier":
            name = text(node)
        elif node is not None and node.type == "field_access" and text(child(node, "object")).endswith(".this"):
            name, wanted = text(child(node, "field")), text(child(node, "object")).removesuffix(".this")
            while within.outer is not None and last(within.qualname) != wanted:
                within = within.outer
        elif node is not None and node.type == "field_access" and required(node, "object").type == "this":
            name = text(child(node, "field"))
        if not name:
            return "", False
        if name in around.names and node is not None and node.type == "identifier":
            kinds = around.names[name]
            if len(kinds) != 1 or kinds[0][0] is None:
                return "", False
            return self._known(kinds[0][0], around.type)
        scope: JavaType | None = within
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
        library = self.types.could_be(around.file, node, _MANAGER | _JDBC | _INSERT | _SQL_SESSION, around)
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
            if owner is None or method in _NO_TABLE or self._declares(owner, method, len(given)):
                return  # a method of this source: the call leads to it, and its own row says what it uses
            if method in _INHERITED:
                self._entity_use(
                    spot, _INHERITED[method], self.repositories[kind], owner.file.package, method,
                    in_query=method in _IN_ONE_QUERY, by_repository=True)
            else:
                self.use.unsure.append(Unsure(spot, EITHER, f"{owner.qualname}.{method}"))
        elif kind in _MANAGER:
            self._managed(method, given, spot, around)
        elif kind in _SQL_SESSION and given and method in _SESSION_READS | _SESSION_WRITES:
            self._session_call(spot, around, given[0], READ if method in _SESSION_READS else WRITE)
        elif kind in _JDBC:
            if method in _JDBC_CALLS and given:
                found = self._text(given[0], around)
                rel = READ if "uery" in method else WRITE if "pdate" in method else EITHER
                if found is None:
                    self.use.unsure.append(Unsure(spot, rel, "SQL from a variable"))
                else:
                    self._sql_use(spot, found.value, "", rel)
        elif kind in _INSERT:
            if method.startswith("execute"):
                self._insert(holder, spot, around)
        elif not settled and method in _ONLY_SQL and given:  # `source.getConnection().prepareStatement(x)`
            if self._text(given[0], around) is None:
                self.use.unsure.append(Unsure(spot, EITHER, "SQL from a variable"))
        elif holder.type == "identifier" and text(holder)[:1].isupper() and not settled:
            return  # a static method of a class
        elif not settled and self.repositories and method in _INHERITED and method not in ("count", "exists", "delete") \
                and holder.type in ("identifier", "field_access"):
            self.use.unsure.append(Unsure(spot, _INHERITED[method], f"{text(holder)[:60]}.{method}"))

    def _insert(self, holder: Node, spot: Spot, around: _Around) -> None:
        """`new SimpleJdbcInsert(x).withTableName("t")` is given to a field, most often in the constructor."""
        name = text(child(holder, "field")) if holder.type == "field_access" else text(holder)
        outer = around.type
        while outer.outer is not None:
            outer = outer.outer
        tables: set[str | None] = set()
        for node in walk(outer.node):
            if node.type == "method_invocation" and text(child(node, "name")) == "withTableName":
                if self._works_on(self._statement_of(node), name):
                    given = named(child(node, "arguments"))
                    tables.add(self._constant(given[0], around.type) if given else None)
        table = tables.pop() if len(tables) == 1 else None
        if table and self._base(""):
            self.use.accesses.append(Access(spot, CREATE, TableName("", table), said="SimpleJdbcInsert"))
        else:
            self.use.unsure.append(Unsure(spot, WRITE, f"{name}: table of the insert is not settled"))

    @staticmethod
    def _works_on(statement: Node, name: str) -> bool:
        """Whether the statement gives `name` a value or calls on it."""
        parts = {"assignment_expression": "left", "variable_declarator": "name",
                 "method_invocation": "object", "field_access": "object"}
        return any(
            node.type in parts and (target := child(node, parts[node.type])) is not None
            and text(target) in (name, f"this.{name}")
            for node in walk(statement))

    @staticmethod
    def _statement_of(node: Node) -> Node:
        while node.parent is not None and not node.type.endswith(("_statement", "_declaration")):
            node = node.parent
        return node

    def _instance(self, node: Node, around: _Around, depth: int = 0) -> str:
        """Full name of the class of an object given to the entity manager; "" when it is not settled."""
        if depth > 5:
            return ""
        if node.type == "parenthesized_expression":
            return self._instance(named(node)[0], around, depth + 1)
        if node.type == "object_creation_expression":
            return self.types.full_name(around.type.file, child(node, "type"), around.type)
        if node.type == "ternary_expression":
            both = {self._instance(child(node, side), around, depth + 1) for side in ("consequence", "alternative")}
            return both.pop() if len(both) == 1 else ""
        if node.type == "method_invocation":
            given = named(child(node, "arguments"))
            if given and self._receiver(child(node, "object"), around)[0] in _MANAGER:
                if text(child(node, "name")) == "merge":
                    return self._instance(given[0], around, depth + 1)
                if text(child(node, "name")) in ("find", "getReference") and given[0].type == "class_literal":
                    return self.types.full_name(around.type.file, named(given[0])[0], around.type)
            return ""
        return self._receiver(node, around)[0]

    def _joined(self, spot: Spot, path: str, aliases: dict[str, str], own: str, package: str) -> bool:
        """`o.items` in a query: the entity that the field holds, and the table between the two."""
        first, *steps = path.split(".")
        target = ""
        for _ in range(5):  # an alias may stand for another path
            if "." not in (target := aliases.get(first.lower(), "")):
                break
            first, *more = target.split(".")
            steps = [*more, *steps]
        found = [own] if target == "anc_own_entity" else [e for e in self.entities if e == target or e.rpartition(".")[2] == target]
        return self._joined_from(spot, found[0] if len(found) == 1 else "", steps, path, package)

    def _joined_from(self, spot: Spot, entity: str, steps: list[str], path: str, package: str) -> bool:
        """The same for the fields `steps`, one after the other, of an entity."""
        between: list[tuple[str, str]] = []
        base = self._base_of(entity, package)
        for step in steps:
            owner = self.types.get(entity)
            while owner is not None and owner.field_of(step) is None:
                parent = next((c for c in owner.node.named_children if c.type == "superclass"), None)
                owner = self.types.get(self.types.full_name(owner.file, named(parent)[0], owner)) if parent is not None else None
            if owner is None:
                return False
            declaration = owner.field_of(step)[0]  # type: ignore[index]
            raw, arguments = split_generic(child(declaration, "type"))
            entity = self.types.full_name(owner.file, arguments[-1] if arguments else raw, owner)
            if entity not in self.entities:
                return False
            mark = next((a for a in annotations_of(declaration) if self._annotation(owner, a, frozenset(_TO_MANY))), None)
            relation = _TO_MANY.get(self._annotation(owner, mark, frozenset(_TO_MANY)), "") if mark is not None else ""
            table = self._marked(owner, declaration, _JOIN_TABLE)
            mapped = mark is not None and argument(mark, "mappedBy") is not None
            joined_by_column = any(text(child(a, "name")).endswith(("JoinColumn", "JoinColumns")) for a in annotations_of(declaration))
            if table is not None:
                between.append((self._constant(argument(table, "name"), owner) or "" if argument(table, "name") is not None else "", step))
            elif relation == "ManyToMany" or relation == "OneToMany" and not mapped and not joined_by_column or not relation:
                between.append(("", step))
        self._entity_use(spot, READ, entity, package)
        for name, step in between:
            name = spring_physical(name) if self.naming == "snake" else name
            if name and base:
                self.use.accesses.append(Access(spot, READ, TableName("", name), base))
            else:
                self.use.unsure.append(Unsure(spot, READ, f"{path}: the table between the two entities"))
        return True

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
        elif method in _MANAGED and given:
            self._entity_use(spot, _MANAGED[method], self._instance(given[0], around), package, method)
        elif method in ("createQuery", "createNativeQuery", "createNamedQuery", "createStoredProcedureQuery", "createMutationQuery") and given:
            found = self._text(given[0], around) if method in ("createQuery", "createNativeQuery", "createMutationQuery") else None
            if found is None:
                rel = WRITE if method == "createMutationQuery" else EITHER
                self.use.unsure.append(Unsure(spot, rel, "query from a variable or by name"))
            elif method == "createNativeQuery":
                self._sql_use(spot, found.value, package, EITHER)
            else:
                self._jpql_use(spot, found.value, package)

    # mapper files and what is left

    def _session_call(self, spot: Spot, around: _Around, argument: Node, rel: str) -> None:
        found = self._text(argument, around)
        if found and found.whole and (items := self.xml_statements.get(found.value)):
            self.called_xml.add(found.value)
            for item in items:
                xml = NamedAt(item.file, item.line, item.line_end)
                self._xml_use(item, spot, around.type.file.package, xml)
            return
        among: list[str] = []
        tables: set[str] = set()
        if found and not found.whole:
            fragments = _session_fragments(found.value)
            among = sorted(name for name in self.xml_statements if self._matches_statement(name, fragments))
            for name in among:
                tables.update(t.name for item in self.xml_statements[name] for t in self._xml_tables(item))
        message = "SqlSession statement name is dynamic" if not found or not found.whole else "SqlSession statement has no matching XML"
        if among:
            message += f"; matching statements: {', '.join(among)}"
        self.use.unsure.append(_NamingGap(spot, rel, message, candidates=tuple(sorted(tables))))

    @staticmethod
    def _matches_statement(name: str, parts: list[str]) -> bool:
        first, *middle, last_part = parts if len(parts) > 1 else [parts[0], ""]
        end = len(name) - len(last_part)
        if end < len(first) or not name.startswith(first) or not name.endswith(last_part):
            return False
        start = len(first)
        for part in middle:
            at = name.find(part, start, end)
            if at < 0:
                return False
            start = at + len(part)
        return True

    def _xml_use(self, item: MapperStatement, spot: Spot, package: str, xml: NamedAt | None = None) -> None:
        rel = READ if item.tag == "select" else WRITE
        for value, unsure in self._readable(item.texts):
            if value:
                self._sql_use(spot, value, package, rel, xml)
            if unsure:
                self.use.unsure.append(Unsure(spot, rel, unsure))

    def _xml_tables(self, item: MapperStatement) -> set[TableName]:
        return {table for value, _ in self._readable(item.texts) if value for _, table, _ in read_sql(value).uses}

    def _xml(self) -> None:
        for statement, items in self.xml_statements.items():
            namespace, name = items[0].namespace, items[0].id
            owner = self.types.get(namespace)
            methods = without_a_body(owner.named(name)) if owner is not None else []
            for item in items:
                rel = READ if item.tag == "select" else WRITE
                if owner is None or len(methods) != 1:
                    if statement in self.called_xml:
                        continue
                    spot = Spot(item.file, "", "function", (1, 1), item.line, item.line_end)
                    among = ", ".join(last_with_types(owner.name_of(m)) for m in methods) if owner is not None else ""
                    why = f"is the name of several methods: {among}" if methods else "has no method in this source"
                    tables = "" if methods else ", ".join(sorted(f"{t.schema}.{t.name}" if t.schema else t.name for t in self._xml_tables(item)))
                    self.use.unsure.append(Unsure(spot, rel, f"{statement} {why}" + (f"; {rel} {tables}" if tables else "")))
                    continue
                spot = Spot(
                    owner.file.path, owner.name_of(methods[0]), "function", lines(methods[0]), item.line, item.line_end, item.file)
                self._xml_use(item, spot, owner.file.package)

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
                        name = kind.name_of(member) if is_method else kind.qualname
                        spot = Spot(kind.file.path, name, "function" if is_method else "class", lines(member if is_method else kind.node), *lines(node))
                        rel = rel_of(body)
                        self.use.unsure.append(Unsure(spot, rel, "SQL text that no known call runs"))
        self.use.accesses = list(dict.fromkeys(self.use.accesses))
        self.use.unsure = list(dict.fromkeys(self.use.unsure))

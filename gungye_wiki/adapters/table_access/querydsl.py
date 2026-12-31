"""Tables that Java code reads and writes through QueryDSL.

Two things must be known from types: that a call runs on an object of QueryDSL (or on a class of the
source that holds one), and which query class (`QOrder`) its argument has. Only the arguments of
`from`, the joins and the writing calls name tables; a column in a condition does not.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import TYPE_CHECKING

from gungye_wiki.adapters.route_map.syntax import Node, lines, named, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.table_access.java_types import JavaFile, JavaType, split_generic
from gungye_wiki.adapters.table_access.managed_changes import value_of
from gungye_wiki.domain.db_schema import TableName
from gungye_wiki.domain.table_access import CREATE, DELETE, READ, UPDATE, WRITE, Access, Spot, Unsure, mark

if TYPE_CHECKING:
    from gungye_wiki.adapters.table_access.java import _Around, _Source

_JOINS = frozenset("join innerJoin leftJoin rightJoin fullJoin".split())
_READS = _JOINS | {"from", "selectFrom"}
_WRITES = {  # method -> what it does to the rows
    "update": (UPDATE,), "insert": (CREATE,), "insertIgnore": (CREATE,), "delete": (DELETE,),
    "insertOnDuplicateKeyUpdate": (CREATE, UPDATE), "replace": (CREATE, UPDATE, DELETE),
}
_ONLY_HERE = frozenset({"selectFrom", "insertOnDuplicateKeyUpdate"})  # names that other libraries do not have


def _full(package: str, words: str) -> set[str]:
    return {f"com.querydsl.{package}.{word}" for word in words.split()}


_CLAUSES = frozenset(
    _full("jpa.impl", "JPAUpdateClause JPADeleteClause JPAInsertClause")
    | _full("jpa.hibernate", "HibernateUpdateClause HibernateDeleteClause HibernateInsertClause")
    | _full("sql.dml", "SQLInsertClause SQLUpdateClause SQLDeleteClause SQLMergeClause"))
_STATIC = frozenset(_full("jpa", "JPAExpressions") | _full("sql", "SQLExpressions"))
_LIBRARY = frozenset(
    _CLAUSES | _STATIC
    | _full("jpa.impl", "JPAQueryFactory JPAQuery") | _full("jpa", "JPQLQueryFactory JPQLQuery JPQLTemplates")
    | _full("jpa.hibernate", "HibernateQueryFactory HibernateQuery") | _full("jpa.sql", "JPASQLQuery")
    | _full("sql", "SQLQueryFactory SQLQuery AbstractSQLQueryFactory AbstractSQLQuery SQLCommonQuery ProjectableSQLQuery")
    | _full("sql.mysql", "MySQLQueryFactory MySQLQuery") | _full("sql.postgresql", "PostgreSQLQueryFactory PostgreSQLQuery")
    | _full("sql.oracle", "OracleQueryFactory OracleQuery") | _full("sql.mssql", "SQLServerQueryFactory SQLServerQuery"))
_SUPPORT = frozenset({"org.springframework.data.jpa.repository.support.QuerydslRepositorySupport"})
_SUPPORT_CALLS = frozenset({"from", "update", "delete"})
_DEPTH = 8


def _set_in(node: Node) -> list[tuple[str, str | None]]:
    """(field, value) of each `.set(order.state, value)` in the chain that goes on from a call."""
    found = []
    while (above := node.parent) is not None and above.type == "method_invocation" and child(above, "object") == node:
        given = named(child(above, "arguments"))
        if text(child(above, "name")) in ("set", "setNull") and given:
            value = value_of(given[1]) if len(given) > 1 else "null" if text(child(above, "name")) == "setNull" else None
            found.append((text(given[0]).rpartition(".")[2], value))
        node = above
    return found


class QueryDsl:
    def __init__(self, source: _Source) -> None:
        self.source, self.types = source, source.types
        self.used = any("com.querydsl" in text(f.root) or "QuerydslRepositorySupport" in text(f.root) for f in self.types.files.values())

    def call(self, node: Node, around: _Around) -> bool:
        """Report what the call uses; False: it is no call of QueryDSL."""
        method = text(child(node, "name")) if self.used else ""
        if method not in _READS and method not in _WRITES:
            return False
        given = named(child(node, "arguments"))
        ours = self._runs_here(node, method, around)
        if ours is None:  # what it is called on is not known: say so only when the call looks like one of these
            ours = False
            if method in _ONLY_HERE or any(self._query_class(a, around)[0] for a in given):
                self._unsure(node, method, around, f"{method} on an object of unknown type")
                return True
        if not ours or not given:
            return False
        for item in self._tables(method, given, around):
            self._use(node, method, item, around)
        return True

    def created(self, node: Node, around: _Around) -> None:
        """`new JPAUpdateClause(entityManager, order)`"""
        if self.used and self.types.could_be(around.type.file, child(node, "type"), _CLAUSES, around.type):
            for item in named(child(node, "arguments")):
                if self._query_class(item, around)[0]:
                    self._use(node, "update", item, around)

    # what a call runs on

    def _runs_here(self, node: Node, method: str, around: _Around) -> bool | None:
        holder = child(node, "object")
        if holder is None or text(holder) in ("this", "super"):
            if holder is None and self._static(around.type.file, method):
                return True
            return self._inherits(around.type, method)
        return self._is_query(holder, around, method)

    def _static(self, file: JavaFile, method: str) -> bool:
        return file.static_imports.get(method, "") in _STATIC or any(w in _STATIC for w in file.static_wildcards)

    def _inherits(self, kind: JavaType, method: str) -> bool:
        """A method that the class has from a class which holds an object of QueryDSL."""
        scope: JavaType | None = kind
        while scope is not None:
            above = list(self._above(scope))
            if method in _SUPPORT_CALLS and any(self._extends_support(k) for k in above):
                return True
            if any(text(child(m, "name")) == method for k in above for m in k.methods):
                return any(self._holds(k) for k in above)
            scope = scope.outer
        return False

    def _above(self, kind: JavaType) -> Iterator[JavaType]:
        found: JavaType | None = kind
        for _ in range(_DEPTH):
            if found is None:
                return
            yield found
            parent = self._parent(found)
            found = self.types.get(self.types.full_name(found.file, split_generic(parent)[0], found)) if parent is not None else None

    @staticmethod
    def _parent(kind: JavaType) -> Node | None:
        holder = next((c for c in kind.node.named_children if c.type == "superclass"), None)
        return named(holder)[0] if holder is not None else None

    def _extends_support(self, kind: JavaType) -> bool:
        parent = self._parent(kind)
        return parent is not None and bool(self.types.could_be(kind.file, split_generic(parent)[0], _SUPPORT, kind))

    def _holds(self, kind: JavaType) -> bool:
        return self._extends_support(kind) or any(
            m.type == "field_declaration" and self.types.could_be(kind.file, child(m, "type"), _LIBRARY, kind) for m in kind.members)

    def _is_query(self, node: Node, around: _Around, method: str = "", depth: int = 0) -> bool | None:
        """Whether an expression is an object of QueryDSL; None when its type is not known."""
        if depth > 60:
            return None
        if node.type == "parenthesized_expression":
            return self._is_query(named(node)[0], around, method, depth + 1)
        if node.type == "object_creation_expression":
            return bool(self.types.could_be(around.type.file, child(node, "type"), _LIBRARY, around.type))
        if node.type == "method_invocation":
            return self._returns_query(node, around, depth)
        if node.type not in ("identifier", "field_access"):
            return None
        if node.type == "identifier" and text(node) in around.names:
            said = {self._declared(node, kind, value, around, depth) for kind, value in around.names[text(node)]}
            return said.pop() if len(said) == 1 else None
        if node.type == "identifier" and self.types.could_be(around.type.file, node, _STATIC, around.type):
            return True
        kind, settled = self.source._receiver(node, around)
        if kind in _LIBRARY:
            return True
        own = self.types.get(kind) if settled else None
        if own is not None:
            return bool(method) and self._inherits(own, method)
        found = self._field(node, around)
        if found is not None and self.types.could_be(found[0].file, found[1], _LIBRARY, found[0]):
            return True
        return False if settled or found is None and text(node)[:1].isupper() else None

    def _field(self, node: Node, around: _Around) -> tuple[JavaType, Node] | None:
        """(owner, type) of a field of the class, or of one it extends."""
        name = text(child(node, "field")) if node.type == "field_access" else text(node)
        for owner in self._above(around.type):
            if (found := owner.field_of(name)) is not None:
                return owner, child(found[0], "type")
        return None

    def _declared(self, name: Node, kind: Node | None, value: Node | None, around: _Around, depth: int) -> bool | None:
        if kind is None:
            return self._lambda(name, around)
        if text(kind) == "var":
            return self._is_query(value, around, "", depth + 1) if value is not None else None
        if self.types.could_be(around.type.file, split_generic(kind)[0], _LIBRARY, around.type):
            return True
        full = self.types.full_name(around.type.file, kind, around.type)
        own = self.types.get(full) if full else None
        return self._holds(own) if own is not None else False if full else None

    def _lambda(self, name: Node, around: _Around) -> bool | None:
        """`page(p, q -> q.selectFrom(order))`: the method that takes the lambda says what `q` is."""
        node, inside = name.parent, name
        while node is not None and not (
            node.type == "lambda_expression" and text(name) in {text(n) for n in walk(child(node, "parameters")) if n.type == "identifier"}
        ):
            node = node.parent
        if node is None or node.parent is None or node.parent.type != "argument_list":
            return None
        inside, call = node, node.parent.parent
        place = next(i for i, a in enumerate(named(node.parent)) if a == inside)
        holder = child(call, "object") if call.type == "method_invocation" else None
        if call.type != "method_invocation":
            return None
        owner: JavaType | None = around.type
        if holder is not None and text(holder) not in ("this", "super"):
            owner = self.types.get(self.source._receiver(holder, around)[0])
        for kind in self._above(owner) if owner is not None else ():
            for method in kind.methods:
                wanted = named(child(method, "parameters"))
                if text(child(method, "name")) != text(child(call, "name")) or place >= len(wanted):
                    continue
                _, arguments = split_generic(child(wanted[place], "type"))
                if arguments and self.types.could_be(kind.file, split_generic(arguments[0])[0], _LIBRARY, kind):
                    return True
        return None

    def _returns_query(self, node: Node, around: _Around, depth: int) -> bool | None:
        method, holder = text(child(node, "name")), child(node, "object")
        if holder is None or text(holder) in ("this", "super"):
            if holder is None and self._static(around.type.file, method):
                return True
            if (method in _READS or method in _WRITES) and self._inherits(around.type, method):
                return True
            return self._method_returns(around.type, method)
        on = self._is_query(holder, around, method, depth + 1)
        if on:
            return True
        own = self.types.get(self.source._receiver(holder, around)[0])
        return self._method_returns(own, method) if own is not None else on

    def _method_returns(self, kind: JavaType, name: str) -> bool | None:
        for owner in self._above(kind):
            for method in owner.methods:
                if text(child(method, "name")) == name:
                    return bool(self.types.could_be(owner.file, split_generic(child(method, "type"))[0], _LIBRARY, owner))
        return None

    # which table an argument is

    def _tables(self, method: str, given: list[Node], around: _Around) -> list[Node]:
        """The arguments that name tables; a query in their place is a call of its own."""
        if method in _WRITES or method in _JOINS:
            given = given[:1]
        return [] if self._is_subquery(given[0], around) else given

    def _is_subquery(self, node: Node, around: _Around) -> bool:
        return node.type == "method_invocation" and not self._query_class(node, around)[0] and self._is_query(node, around) is True

    def _query_class(self, node: Node, around: _Around, depth: int = 0) -> tuple[str, JavaFile]:
        """(name of the query class as written or in full, file that writes it) of an expression; "" = not known."""
        here = around.type.file
        if depth > _DEPTH:
            return "", here
        if node.type == "object_creation_expression":
            return self._as_query_class(child(node, "type"), around.type)
        if node.type == "method_invocation" and text(child(node, "name")) == "as" and child(node, "object") is not None:
            return self._query_class(child(node, "object"), around, depth + 1)
        if node.type == "identifier":
            name = text(node)
            if name in around.names:
                found = {
                    self._query_class(value, around, depth + 1)[0] if kind is not None and text(kind) == "var" and value is not None
                    else self._as_query_class(kind, around.type)[0] if kind is not None else ""
                    for kind, value in around.names[name]
                }
                return (found.pop() if len(found) == 1 else ""), here
            scope: JavaType | None = around.type
            while scope is not None:
                for above in self._above(scope):
                    if (declared := above.field_of(name)) is not None:
                        return self._as_query_class(child(declared[0], "type"), above)
                scope = scope.outer
            if name in here.static_imports:
                owner = here.static_imports[name]
                return (owner if self._table(owner, here) is not None else ""), here
            wild = [w for w in here.static_wildcards if (w.rpartition(".")[2][1:].lower() == name.lower()) and self._table(w, here) is not None]
            return (wild[0] if len(wild) == 1 else ""), here
        if node.type == "field_access":
            holder = child(node, "object")
            if text(holder) == "this":
                return self._query_class(child(node, "field"), replace(around, names={}), depth + 1)
            if text(holder).rpartition(".")[2][:1].isupper():  # `QOrder.order`
                return self._as_query_class(holder, around.type)
        return "", here

    def _as_query_class(self, node: Node, kind: JavaType) -> tuple[str, JavaFile]:
        full = self.types.full_name(kind.file, node, kind) or text(split_generic(node)[0])
        return (full if self._table(full, kind.file) is not None else ""), kind.file

    def _table(self, name: str, file: JavaFile) -> TableName | str | None:
        """The table (SQL), or the full name of the entity (JPA), that a query class stands for."""
        own = self.types.get(name)
        if own is not None:
            made = self.source.query_tables.get(own.full_name)
            if made is not None:
                return made
            parent = next((split_generic(p) for p in own.parents()), None)
            entity = self.types.full_name(own.file, parent[1][0], own) if parent and parent[1] else ""
            if entity in self.source.entities:
                return entity
        package, _, simple = name.rpartition(".")
        if not simple.startswith("Q") or not simple[1:2].isupper():
            return None
        packages = [package] if package else [file.package, *file.wildcards]
        found = {
            full for p in packages for label in (simple[1:], simple[1:].replace("_", "."))
            if (full := f"{p}.{label}" if p else label) in self.source.entities
        }
        return found.pop() if len(found) == 1 else None

    # reports

    def _spot(self, node: Node, around: _Around) -> Spot:
        """The call itself; a chain of calls begins many lines above its last one."""
        spot, name = self.source._spot(around, node), child(node, "name")
        return replace(spot, line=lines(name)[0]) if name is not None else spot

    def _unsure(self, node: Node, method: str, around: _Around, why: str) -> None:
        self.source.use.unsure.append(Unsure(self._spot(node, around), WRITE if method in _WRITES else READ, why))

    def _use(self, node: Node, method: str, item: Node, around: _Around) -> None:
        does, spot = _WRITES.get(method, (READ,)), self._spot(node, around)
        said = method + mark(_set_in(node)) if method in _WRITES else ""
        name, file = self._query_class(item, around)
        if not name and method in _JOINS and self._association(spot, item, around):
            return
        table = self._table(name, file) if name else None
        if isinstance(table, str):
            for rel in does:
                self.source._entity_use(spot, rel, table, "", said, in_query=True)
        elif table is not None and self.source._base(""):
            self.source.use.accesses += [Access(spot, rel, table, named=self.source.named[name], said=said) for rel in does]
        elif table is not None:
            self._unsure(node, method, around, "one of several connections")
        else:
            label = text(item) if item.type in ("identifier", "field_access") else "an expression"
            self._unsure(node, method, around, f"{method} {label[:60]}: its table is not known")

    def _association(self, spot: Spot, item: Node, around: _Around) -> bool:
        """`leftJoin(order.parcel, parcel)`: the entity that the field holds."""
        steps: list[str] = []
        while item.type == "field_access":
            steps.insert(0, text(child(item, "field")))
            item = child(item, "object")
            name, file = self._query_class(item, around)
            entity = self._table(name, file) if name else None
            if isinstance(entity, str):
                return self.source._joined_from(spot, entity, steps, ".".join(steps), "")
        return False

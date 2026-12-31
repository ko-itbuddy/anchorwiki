"""Writes that JPA makes without a call of `save`: a loaded entity is changed inside a transaction.

Three things must be certain from the code: the object was loaded, the statement changes it, and a
transaction that may write is open. The change is a write then. When only the second or third is
in doubt, the place is listed as unknown. An entity that a method is given says nothing about where
it comes from, so its changes are not reported.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from gungye_wiki.adapters.route_map.syntax import Node, named, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.table_access.java_types import JavaType, argument, split_generic
from gungye_wiki.domain.signs import begins_with
from gungye_wiki.domain.table_access import CALL, UPDATE, WRITE, Unsure, mark

if TYPE_CHECKING:
    from gungye_wiki.adapters.table_access.java import _Around, _Source

_TRANSACTIONAL = frozenset({
    "org.springframework.transaction.annotation.Transactional", "jakarta.transaction.Transactional", "javax.transaction.Transactional"})
_NO_TRANSACTION = frozenset({"NOT_SUPPORTED", "NEVER", "SUPPORTS"})
_TRANSIENT = frozenset({"jakarta.persistence.Transient", "javax.persistence.Transient"})
_IMMUTABLE = frozenset({"org.hibernate.annotations.Immutable"})
_SETTERS = frozenset({"lombok.Setter", "lombok.Data"})
_READS = ("find", "get", "read", "query", "search", "stream")
# Calls that hand on what was loaded: of an Optional, a list, a stream.
_HANDS_ON = frozenset("get orElseThrow orElse orElseGet stream filter findFirst findAny getFirst getLast next iterator".split())
_GIVES_TO_LAMBDA = frozenset("ifPresent ifPresentOrElse forEach map flatMap peek".split())
_FOR_EFFECT = frozenset("ifPresent ifPresentOrElse forEach peek".split())
_LETS_GO = frozenset({"detach", "evict"})  # one entity; `clear` and `close` let all of them go
_CHANGES_A_FIELD = ("add", "remove", "clear", "put", "set", "replace", "retain", "push", "poll", "sort")
_ONLY_TELLS = ("get", "is", "has", "to", "equals", "hashCode", "compareTo")
_DEPTH = 6


def value_of(node: Node | None) -> str | None:
    """The text of a literal, CALL for a value that a call gives, None for what the code does not say here."""
    if node is None:
        return None
    if node.type in ("method_invocation", "object_creation_expression"):
        return CALL
    return text(node).strip('"') if node.type in ("null_literal", "true", "false", "decimal_integer_literal", "string_literal") else None


def _field_of_setter(method: str) -> str:
    return method[3:4].lower() + method[4:] if method.startswith("set") else ""


def _one_mark(values: list[tuple[str, str | None]]) -> str:
    """As `mark`; a method that both sets and clears the field does not say which of the two happens."""
    found = [(name, said) for name, value in values if (said := mark([(name, value)]))]
    return mark([(found[0][0], None)]) if len({said for _, said in found}) > 1 else found[0][1] if found else ""


@dataclass(frozen=True)
class _Loaded:
    entity: str  # full name
    package: str  # of the repository it came from; "" = the entity manager
    certain: bool = True


class ManagedChanges:
    def __init__(self, source: _Source) -> None:
        self.source, self.types = source, source.types
        self.open: list[tuple[str, Unsure]] = []  # (entity, place) of changes in doubt

    def finish(self) -> None:
        """List what stayed in doubt, except where the same function updates or saves the entity anyway."""
        written = {(a.spot.file, a.spot.qualname, a.table) for a in self.source.use.accesses if a.rel in (UPDATE, WRITE)}
        self.source.use.unsure += [
            u for entity, u in self.open if (u.spot.file, u.spot.qualname, self.source.entities.get(entity)) not in written]

    def call(self, node: Node, around: _Around, member: Node) -> None:
        """`item.setN(5)`"""
        holder = child(node, "object")
        if text(child(node, "name")) in _GIVES_TO_LAMBDA:
            self._referred(node, around, member)
        loaded = self._loaded(holder, around) if holder is not None else None
        owner = self.types.get(loaded.entity) if loaded else None
        if holder is None or loaded is None or owner is None:
            return
        method, given = text(child(node, "name")), named(child(node, "arguments"))
        if not (holder.type == "method_invocation" and method in _HANDS_ON | _GIVES_TO_LAMBDA):
            self._report(node, loaded, self._changes(owner, method, len(given)), f"{owner.qualname}.{method}", around, member,
                         self._mark_of(owner, method, given))

    def _referred(self, node: Node, around: _Around, member: Node) -> None:
        """`items.forEach(Item::cancel)`"""
        for given in named(child(node, "arguments")):
            if given.type != "method_reference":
                continue
            loaded = self._loaded(child(node, "object"), around)
            owner = self.types.get(loaded.entity) if loaded else None
            parts = named(given)
            if loaded is None or owner is None or len(parts) < 2:
                continue
            front, method = parts[0], text(parts[-1])
            meant = None if text(front) in ("this", "super") else self.types.get(self.types.full_name(around.type.file, front, around.type))
            if meant is not None and any(k is meant for k in self._above(owner)):
                self._report(given, loaded, self._changes(owner, method, 0), f"{owner.qualname}.{method}", around, member)
            elif text(child(node, "name")) in _FOR_EFFECT and (text(front) in ("this", "super") or meant is around.type):
                self._report(given, loaded, None, f"{around.type.qualname}.{method}", around, member)

    def _let_go(self, member: Node, around: _Around, entity: str, holder: Node | None) -> bool:
        """Whether the method also takes the object out of the hands of JPA, wherever it does so."""
        for call in walk(member):
            if call.type != "method_invocation" or (receiver := child(call, "object")) is None:
                continue
            name, given = text(child(call, "name")), named(child(call, "arguments"))
            if name in _LETS_GO and len(given) == 1:
                other = self._loaded(given[0], around)
                if holder is not None and text(given[0]) == text(holder) or other is not None and other.entity == entity:
                    return True
            elif name in ("clear", "close") and not given \
                    and self.source._receiver(receiver, around)[0].endswith((".EntityManager", ".Session")):
                return True
        return False

    def assigned(self, node: Node, around: _Around, member: Node) -> None:
        """`item.n = 5`"""
        left = required(node, "left") if node.type == "assignment_expression" else named(node)[0]
        if left.type != "field_access":
            return
        loaded = self._loaded(child(left, "object"), around)
        owner = self.types.get(loaded.entity) if loaded else None
        if loaded is not None and owner is not None:
            name = text(child(left, "field"))
            self._report(node, loaded, self._stored(owner, name), f"{owner.qualname}.{name}", around, member,
                         _one_mark([(name, value_of(child(node, "right")))]) if node.type == "assignment_expression" else "")

    def _report(self, node: Node, loaded: _Loaded, changes: bool | None, what: str, around: _Around, member: Node, said: str = "") -> None:
        if changes is False:
            return
        writes = self._transaction(around.type, member)
        if writes is False:
            return
        spot = self.source._spot(around, node)
        holder = child(child(node, "left"), "object") if node.type == "assignment_expression" else child(node, "object")
        if loaded.certain and self._let_go(member, around, loaded.entity, holder):
            loaded = _Loaded(loaded.entity, loaded.package, certain=False)
        if changes and writes and loaded.certain:
            self.source._entity_use(spot, UPDATE, loaded.entity, loaded.package, what + said)
            return
        why = "the transaction is not certain" if changes and loaded.certain else "whether it changes a loaded entity is not certain"
        self.open.append((loaded.entity, Unsure(spot, WRITE, f"{what}: {why}")))

    # is a transaction open that may write

    def _transaction(self, kind: JavaType, member: Node) -> bool | None:
        """True: it writes; False: it only reads; None: not told by the code of this method."""
        mark = self.source._marked(kind, member, _TRANSACTIONAL)
        if mark is None:
            for owner in self._above(kind):
                if (mark := self.source._marked(owner, owner.node, _TRANSACTIONAL)) is not None:
                    break
        modifiers = next((text(c).split() for c in member.named_children if c.type == "modifiers"), [])
        if mark is None or member.type != "method_declaration" or "private" in modifiers or "static" in modifiers:
            return None  # Spring opens no transaction for a private method; its caller may have one
        only_reads = argument(mark, "readOnly")
        if only_reads is not None and text(only_reads) == "true":
            return False
        if only_reads is not None and text(only_reads) != "false" or any(
                n.type == "identifier" and text(n) in _NO_TRANSACTION for n in walk(mark)):
            return None
        return True

    def _above(self, kind: JavaType) -> Iterator[JavaType]:
        found: JavaType | None = kind
        for _ in range(_DEPTH):
            if found is None:
                return
            yield found
            parent = next((c for c in found.node.named_children if c.type == "superclass"), None)
            found = self.types.get(self.types.full_name(found.file, split_generic(named(parent)[0])[0], found)) if parent is not None else None

    # does a method change what is stored

    def _stored(self, owner: JavaType, name: str) -> bool | None:
        """Whether a field is a column; None when the class does not show it."""
        if self.source._marked(owner, owner.node, _IMMUTABLE) is not None:
            return None
        for kind in self._above(owner):
            if (found := kind.field_of(name)) is not None:
                modifiers = next((text(c).split() for c in found[0].named_children if c.type == "modifiers"), [])
                return not ({"static", "transient"} & set(modifiers) or self.source._marked(kind, found[0], _TRANSIENT) is not None)
        return None

    def _changes(self, owner: JavaType, method: str, size: int, depth: int = 0) -> bool | None:
        for kind in self._above(owner):
            found = [m for m in kind.methods if text(child(m, "name")) == method and len(named(child(m, "parameters"))) == size]
            if found:
                seen = {self._body_changes(owner, m, depth) for m in found}
                return seen.pop() if len(seen) == 1 else None
        if method.startswith("set") and size == 1:
            name = method[3:4].lower() + method[4:]
            for kind in self._above(owner):
                if (declared := kind.field_of(name)) is not None:
                    made = self.source._marked(kind, kind.node, _SETTERS) or self.source._marked(kind, declared[0], _SETTERS)
                    return self._stored(owner, name) if made else None
            return None
        return False if begins_with(method, _ONLY_TELLS) else None

    def _body_changes(self, owner: JavaType, method: Node, depth: int) -> bool | None:
        body = child(method, "body")
        if body is None or depth > 3:
            return None
        local = {text(child(n, "name")) for n in walk(method) if n.type in ("formal_parameter", "variable_declarator")}
        doubt = False
        for node in walk(body):
            if node.type in ("assignment_expression", "update_expression"):
                left = child(node, "left") if node.type == "assignment_expression" else named(node)[0]
                name = self._own_field(left, local)
                stored = self._stored(owner, name) if name else False
                if stored:
                    return True
                doubt |= stored is None
            elif node.type == "method_invocation":
                holder, name = child(node, "object"), text(child(node, "name"))
                if holder is None or text(holder) == "this":
                    inner = self._changes(owner, name, len(named(child(node, "arguments"))), depth + 1)
                    if inner:
                        return True
                    doubt |= inner is None
                elif self._own_field(holder, local) and begins_with(name, _CHANGES_A_FIELD):
                    doubt = True  # a list or an object inside: which table it changes is another question
        return None if doubt else False

    def _mark_of(self, owner: JavaType, method: str, given: list[Node]) -> str:
        """What a call says of the field that keeps a deletion: a setter, or a method of the entity that sets the field itself."""
        for kind in self._above(owner):
            for one in kind.methods:
                names = [text(child(n, "name")) for n in named(child(one, "parameters"))]
                if text(child(one, "name")) != method or len(names) != len(given) or child(one, "body") is None:
                    continue
                handed = {name: value_of(node) for name, node in zip(names, given)}
                local = {*names, *(text(child(n, "name")) for n in walk(one) if n.type == "variable_declarator")}
                values = []
                for node in walk(child(one, "body")):
                    if node.type == "assignment_expression":
                        name, right = self._own_field(child(node, "left"), local), child(node, "right")
                    elif node.type == "method_invocation" and len(args := named(child(node, "arguments"))) == 1 and (
                            (holder := child(node, "object")) is None or text(holder) == "this"):
                        name, right = _field_of_setter(text(child(node, "name"))), args[0]
                    else:
                        continue
                    values.append((name, handed[text(right)] if text(right) in handed else value_of(right)))
                return _one_mark(values)
        return _one_mark([(_field_of_setter(method), value_of(given[0]))]) if len(given) == 1 else ""

    @staticmethod
    def _own_field(node: Node, local: set[str]) -> str:
        if node.type == "field_access" and text(child(node, "object")) == "this":
            return text(child(node, "field"))
        return text(node) if node.type == "identifier" and text(node) not in local else ""

    # was the object loaded

    def _entity(self, full_name: str) -> bool:
        from gungye_wiki.adapters.table_access.java import _ENTITY  # that module makes this class

        kind = self.types.get(full_name)
        return kind is not None and self.source._marked(kind, kind.node, _ENTITY) is not None

    def _loaded(self, node: Node | None, around: _Around, depth: int = 0) -> _Loaded | None:
        if node is None or depth > _DEPTH * 2:
            return None
        if node.type == "parenthesized_expression":
            return self._loaded(named(node)[0], around, depth + 1)
        if node.type == "identifier":
            return self._variable(node, around, depth)
        if node.type != "method_invocation":
            return None
        method, holder, given = text(child(node, "name")), child(node, "object"), named(child(node, "arguments"))
        if holder is None or text(holder) == "this":
            return self._helper(around.type, method, len(given), depth)
        kind, _ = self.source._receiver(holder, around)
        if kind in self.source.repositories:
            return self._from_repository(kind, method)
        if kind.endswith((".EntityManager", ".Session")):
            entity = ""
            if method in ("find", "getReference", "get") and given and given[0].type == "class_literal":
                entity = self.types.full_name(around.type.file, named(given[0])[0], around.type)
            elif method == "merge" and given:
                entity = self.source._instance(given[0], around)
            return _Loaded(entity, "") if self._entity(entity) else None
        return self._loaded(holder, around, depth + 1) if method in _HANDS_ON else None

    def _from_repository(self, repository: str, method: str) -> _Loaded | None:
        entity, owner = self.source.repositories[repository] or "", self.types.get(repository)
        if not begins_with(method, _READS) or owner is None or not self._entity(entity):
            return None
        for item in owner.methods:
            if text(child(item, "name")) == method:  # a query may also give a number or another class
                raw, inside = split_generic(child(item, "type"))
                if self.types.full_name(owner.file, inside[-1] if inside else raw, owner) != entity:
                    return None
        return _Loaded(entity, owner.file.package)

    def _variable(self, node: Node, around: _Around, depth: int) -> _Loaded | None:
        declared = around.names.get(text(node), [])
        if len(declared) != 1:
            return None
        kind, value = declared[0]
        if value is None:
            value = self._given_by(node)
        found = self._loaded(value, around, depth + 1)
        if found is None:
            return None
        if kind is not None and text(kind) != "var" and self.types.full_name(around.type.file, kind, around.type) != found.entity:
            return None  # a list of them, or something made of them
        return _Loaded(found.entity, found.package, found.certain and text(node) not in around.changed)

    @staticmethod
    def _given_by(name: Node) -> Node | None:
        """What a loop or a lambda takes its variable from."""
        node = name.parent
        while node is not None and not node.type.endswith("method_declaration"):
            if node.type == "enhanced_for_statement" and text(child(node, "name")) == text(name):
                return child(node, "value")
            if node.type == "lambda_expression" and text(child(node, "parameters")).strip("()") == text(name):
                call = node.parent.parent if node.parent is not None else None
                if call is not None and call.type == "method_invocation" and text(child(call, "name")) in _GIVES_TO_LAMBDA:
                    return child(call, "object")
                return None
            node = node.parent
        return None

    def _helper(self, kind: JavaType, method: str, size: int, depth: int) -> _Loaded | None:
        """`find(id)` of the same class, when all it returns was loaded."""
        from gungye_wiki.adapters.table_access.java import _Around
        from gungye_wiki.adapters.table_access.java_types import declared_inside

        found = [m for m in kind.methods if text(child(m, "name")) == method and len(named(child(m, "parameters"))) == size]
        if len(found) != 1 or depth > _DEPTH or child(found[0], "body") is None:
            return None
        inside = _Around(kind, found[0], (1, 1), *declared_inside(found[0]))
        results = [named(n) for n in walk(child(found[0], "body")) if n.type == "return_statement"]
        loaded = {self._loaded(r[0], inside, depth + 1) if r else None for r in results}
        one = loaded.pop() if len(loaded) == 1 else None
        if one is not None and self._let_go(found[0], inside, one.entity, None):
            return _Loaded(one.entity, one.package, certain=False)
        return one

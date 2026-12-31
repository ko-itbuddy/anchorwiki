"""Whether a delete through JPA takes the row out of the table, or only marks it as deleted.

Hibernate runs the SQL of `@SQLDelete` instead of its own DELETE when it removes an entity, and only for the class that
has the mark. `@SoftDelete` makes every delete an UPDATE, for a whole hierarchy or package, also in a query.
"""

from __future__ import annotations

from collections.abc import Callable

from tree_sitter import Node

from gungye_wiki.adapters.route_map.syntax import text
from gungye_wiki.adapters.table_access.java_types import JavaType, JavaTypes, annotations_of, argument
from gungye_wiki.adapters.table_access.sql import read_sql
from gungye_wiki.domain.table_access import DELETE, SOFT_DELETE, UPDATE, WRITE

_MARK = "org.hibernate.annotations"
_SQL_DELETE, _SOFT = frozenset({f"{_MARK}.SQLDelete"}), frozenset({f"{_MARK}.SoftDelete"})
_ENTITY = frozenset({"jakarta.persistence.Entity", "javax.persistence.Entity"})
_CONNECTIONS = frozenset({"org.springframework.data.jpa.repository.config.EnableJpaRepositories"})
NOT_READ = "parent class not read"
Does = tuple[str, str, str]  # relation, word, why it is only `writes`


class JavaDeletes:
    def __init__(self, types: JavaTypes, constant: Callable[[Node | None, JavaType], str | None]) -> None:
        self.types, self.constant = types, constant
        self.packages = {
            file.package for path, file in types.files.items() if path.endswith("package-info.java")
            for part in file.root.named_children if part.type == "package_declaration"
            for mark in part.named_children if mark.type in ("annotation", "marker_annotation")
            if types.could_be(file, mark.child_by_field_name("name"), _SOFT)
        }
        self.own_base = any(
            argument(mark, "repositoryBaseClass") is not None for kind in types.all() for mark in self._marks(kind, _CONNECTIONS))

    def _marks(self, kind: JavaType, names: frozenset[str]) -> list[Node]:
        return [a for a in annotations_of(kind.node) if self.types.could_be(kind.file, a.child_by_field_name("name"), names)]

    def _parent(self, kind: JavaType) -> tuple[bool, JavaType | None]:
        """(it has a parent class, that class when it was read)"""
        node = next((c for c in kind.node.named_children if c.type == "superclass"), None)
        if node is None:
            return False, None
        name = node.named_children[0]
        if name.type == "generic_type":
            name = name.named_children[0]
        return True, self.types.get(self.types.full_name(kind.file, name, kind))

    def of(self, entity: str, word: str, *, by_repository: bool = False, in_query: bool = False) -> Does:
        """What `word` does to the rows of this entity. `in_query`: Hibernate writes one DELETE for many rows."""
        kind = self.types.get(entity)
        if kind is None:
            return WRITE, word, "the entity is not in this source"
        if not self._marks(kind, _ENTITY):
            return DELETE, word, ""  # Spring Data JDBC: nothing marks rows there
        if by_repository and self.own_base:
            return WRITE, word, "the repositories have a base class of their own"
        if self._marks(kind, _SOFT) or kind.file.package in self.packages:
            return UPDATE, SOFT_DELETE, ""
        if not in_query and (marks := self._marks(kind, _SQL_DELETE)):
            return self._own_sql(kind, marks[0], word)
        for _ in range(12):
            has, parent = self._parent(kind)
            if not has:
                return DELETE, word, ""
            if parent is None:
                return WRITE, word, NOT_READ
            if self._marks(parent, _SOFT) or parent.file.package in self.packages:
                return (UPDATE, SOFT_DELETE, "") if self._marks(parent, _ENTITY) else (WRITE, word, "a parent class marks rows as deleted")
            if not in_query and self._marks(parent, _SQL_DELETE):
                return WRITE, word, "a parent class has a delete of its own"
            kind = parent
        return WRITE, word, NOT_READ

    def _own_sql(self, kind: JavaType, mark: Node, word: str) -> Does:
        sql = self.constant(argument(mark, "sql"), kind)
        rels = {rel for rel, _, _ in read_sql(sql).uses} if sql else set()
        if DELETE in rels:
            return DELETE, word, ""
        return (UPDATE, SOFT_DELETE, "") if UPDATE in rels else (WRITE, word, f"the SQL of {text(mark.child_by_field_name('name'))} is not known")

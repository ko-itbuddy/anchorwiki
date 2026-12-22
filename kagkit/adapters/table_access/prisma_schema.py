"""Models of a Prisma schema file and their tables. Standard library only."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from kagkit.domain.db_schema import TableName
from kagkit.domain.table_access import NamedAt

_BLOCK = re.compile(r"^[ \t]*(model|view|datasource|enum|type|generator)\s+(\w+)\s*\{(.*?)^[ \t]*\}", re.MULTILINE | re.DOTALL)
_FIELD = re.compile(r"^[ \t]*(\w+)[ \t]+(\w+)(\[\])?(\??)(.*)$", re.MULTILINE)
_TEXT = r'\(\s*(?:name\s*:\s*)?"([^"]*)"'


@dataclass(frozen=True)
class PrismaRelation:
    model: str
    many: bool
    holds_key: bool  # the column that points at the other table is in this model
    name: str = ""  # of `@relation("name")`


@dataclass
class PrismaModel:
    name: str
    table: TableName
    named: NamedAt
    relations: dict[str, PrismaRelation] = field(default_factory=dict)
    fields: frozenset[str] = frozenset()


@dataclass
class PrismaSchema:
    models: dict[str, PrismaModel] = field(default_factory=dict)  # by the name the client uses
    why: str = ""  # why no table can be named

    def add(self, file: str, text: str) -> int:
        """Read one file; returns how many databases it declares."""
        clean = re.sub(r'("(?:[^"\\\n]|\\.)*")|//[^\n]*', lambda m: m[1] or " " * len(m[0]), text)
        blocks = [(m[1], m[2], m[3], m.start(1), m.end()) for m in _BLOCK.finditer(clean)]
        for kind, name, body, start, end in blocks:
            if kind != "model":
                continue
            mapped = re.search(r"@@map" + _TEXT, body)
            schema = re.search(r"@@schema" + _TEXT, body)
            first = clean.count("\n", 0, start) + 1
            line = first + (clean[start:].split("{", 1)[0] + "{" + body[: mapped.start()]).count("\n") if mapped else first
            model = PrismaModel(name, TableName(schema[1] if schema else "", mapped[1] if mapped else name),
                                NamedAt(file, line, line, "" if mapped else name))
            names = set()
            for one in _FIELD.finditer(body):
                names.add(one[1])
                relation = re.search(r"@relation\s*\((.*)\)", one[5])
                label = re.search(r'^\s*(?:name\s*:\s*)?"([^"]*)"|\bname\s*:\s*"([^"]*)"', relation[1]) if relation else None
                model.relations[one[1]] = PrismaRelation(
                    one[2], bool(one[3]), bool(relation and re.search(r"\bfields\s*:", relation[1])), (label[1] or label[2] or "") if label else "")
            model.fields = frozenset(names)
            key = name[:1].lower() + name[1:]
            if key in self.models:
                self.why = "two schemas have a model with the same name"
            self.models[key] = model
        return sum(kind == "datasource" for kind, *_ in blocks)

    def finish(self) -> None:
        """Keep only the fields whose type is a model."""
        known = {m.name for m in self.models.values()}
        for model in self.models.values():
            model.relations = {k: r for k, r in model.relations.items() if r.model in known}

    def named(self, name: str) -> PrismaModel:
        return self.models[name[:1].lower() + name[1:]]

    def between(self, model: PrismaModel, name: str) -> tuple[TableName, NamedAt] | None:
        """The table Prisma makes for two lists that point at each other: `_AToB`."""
        relation = model.relations[name]
        other = self.named(relation.model)
        back = [r for k, r in other.relations.items() if r.model == model.name and r.name == relation.name and (other is not model or k != name)]
        if not relation.many or relation.holds_key or len(back) != 1 or not back[0].many:
            return None
        table = f"_{relation.name}" if relation.name else f"_{'To'.join(sorted((model.name, other.name)))}"
        return TableName(model.table.schema, table), NamedAt(model.named.file, model.named.line, model.named.line_end, f"{model.name}.{name}")

"""Models of a Prisma schema file and their tables. Standard library only: there is no pinned parser
of Prisma's language for Python or tree-sitter, and its grammar is small."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import islice

from gungye_wiki.domain.db_schema import TableName
from gungye_wiki.domain.table_access import NamedAt

_BLOCKS = frozenset({"model", "view", "datasource", "enum", "type", "generator"})
Token = tuple[str, str, int]  # (word | string | sign | end, its text, line)


def _tokens(source: str) -> Iterator[Token]:
    """Words, strings, signs and line ends of a schema; comments are left out."""
    at, line, size = 0, 1, len(source)
    while at < size:
        here, end = source[at], at + 1
        if source.startswith("//", at):
            end = source.find("\n", at)
            end = size if end < 0 else end
        elif here == '"':
            while end < size and source[end] not in '"\n':
                end += 2 if source[end] == "\\" and source[end + 1:end + 2] != "\n" else 1
            if source[end:end + 1] == '"':
                yield "string", source[at + 1:end], line
                end += 1
        elif here.isalnum() or here == "_":
            while end < size and (source[end].isalnum() or source[end] == "_"):
                end += 1
            yield "word", source[at:end], line
        elif here == "\n":
            yield "end", here, line
            line += 1
        elif not here.isspace():
            yield "sign", here, line
        at = end


def _closing(tokens: list[Token], opened: int) -> int:
    """Where the bracket at `opened` closes; -1 when it never does."""
    pair, level = {"(": ")", "{": "}"}[tokens[opened][1]], 0
    for at in range(opened, len(tokens)):
        kind, value, _ = tokens[at]
        if kind == "sign":
            level += (value == tokens[opened][1]) - (value == pair)
            if not level:
                return at
    return -1


def _blocks(tokens: list[Token]) -> Iterator[tuple[str, str, int, list[Token]]]:
    """(kind, name, line, what stands in the braces) of each block that is closed."""
    after = 0
    for at, (kind, value, line) in enumerate(tokens):
        if at < after or kind != "word" or value not in _BLOCKS or (at and tokens[at - 1][0] != "end"):
            continue
        head = list(islice((i for i in range(at + 1, len(tokens)) if tokens[i][0] != "end"), 2))
        if len(head) != 2 or tokens[head[0]][0] != "word" or tokens[head[1]][:2] != ("sign", "{"):
            continue
        close = _closing(tokens, head[1])
        if close >= 0:
            after = close + 1
            yield value, tokens[head[0]][1], line, tokens[head[1] + 1:close]


def _statements(body: list[Token]) -> Iterator[list[Token]]:
    """The lines of a block; a line that ends inside brackets goes on."""
    found: list[Token] = []
    level = 0
    for token in body:
        if token[0] == "sign":
            level += (token[1] in "([") - (token[1] in ")]")
        if token[0] != "end":
            found.append(token)
        elif level <= 0 and found:
            yield found
            found = []
    if found:
        yield found


def _named(arguments: list[Token], label: str) -> str:
    """The text given as `label: "x"`, or as the first argument without a label; "" for none."""
    if arguments and arguments[0][0] == "string":
        return arguments[0][1]
    return next((c[1] for a, b, c in zip(arguments, arguments[1:], arguments[2:])
                 if a[1] == label and b[1] == ":" and c[0] == "string"), "")


def _attribute(statement: list[Token], name: str) -> list[Token] | None:
    """What stands in the brackets of `@name(..)` in a line; None without it."""
    for at in range(len(statement) - 2):
        if [t[1] for t in statement[at:at + 3]] == ["@", name, "("]:
            close = _closing(statement, at + 2)
            return statement[at + 3:close] if close >= 0 else None
    return None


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
        databases = 0
        for kind, name, first, body in _blocks(list(_tokens(text))):
            databases += kind == "datasource"
            if kind == "model":
                self._model(file, name, first, list(_statements(body)))
        return databases

    def _model(self, file: str, name: str, first: int, statements: list[list[Token]]) -> None:
        said: dict[str, tuple[str, int]] = {}  # `@@map` and `@@schema`: (text, line)
        for statement in statements:
            for label in ("map", "schema"):
                if statement[0][1] == "@" and (given := _attribute(statement, label)) and (value := _named(given, "name")):
                    said.setdefault(label, (value, statement[0][2]))
        mapped = said.get("map")
        line = mapped[1] if mapped else first
        model = PrismaModel(name, TableName(said.get("schema", ("", 0))[0], mapped[0] if mapped else name),
                            NamedAt(file, line, line, "" if mapped else name))
        names = set()
        for statement in statements:
            if len(statement) < 2 or statement[0][0] != "word" or statement[1][0] != "word":
                continue
            names.add(statement[0][1])
            given = _attribute(statement, "relation") or []
            model.relations[statement[0][1]] = PrismaRelation(
                statement[1][1], [t[1] for t in statement[2:4]] == ["[", "]"],
                any(a[1] == "fields" and b[1] == ":" for a, b in zip(given, given[1:])), _named(given, "name"))
        model.fields = frozenset(names)
        key = name[:1].lower() + name[1:]
        if key in self.models:
            self.why = "two schemas have a model with the same name"
        self.models[key] = model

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

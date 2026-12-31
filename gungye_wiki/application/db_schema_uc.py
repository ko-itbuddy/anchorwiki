"""Read the definition files of every source into one catalog. Writes nothing."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from gungye_wiki.domain.db_schema import (
    Catalog,
    Gap,
    POSTGRES,
    Place,
    Reference,
    SourceDdl,
    Statement,
    is_undo_file,
    order_files,
)
from gungye_wiki.ports.ddl import DdlReader


@dataclass(frozen=True)
class DdlSource:
    name: str
    files: Mapping[str, str]  # relative path -> text
    group: str = ""  # sources of one database server share a group; default: the source name
    schema: str = ""
    dialect: str = ""  # empty: what the files themselves show


@dataclass
class DbSchema:
    reader: str
    catalog: Catalog
    routines: list[Statement] = field(default_factory=list)
    references: list[Reference] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    undo_files: list[str] = field(default_factory=list)
    files_read: int = 0
    create_tables_in_text: int = 0
    create_tables_read: int = 0


def _routines_in(statements: Sequence[Statement], schema: str) -> list[Statement]:
    events = [s for s in statements if s.action in {"use", "routine"}]
    routines = []
    current = schema
    for statement in sorted(events, key=lambda s: s.place.line):
        if statement.action == "use":
            if statement.dialect == POSTGRES:
                current = statement.path[0] if statement.path else schema
            else:
                current = statement.name
        else:
            default = current or ("public" if statement.dialect == POSTGRES else "")
            routines.append(replace(statement, routine_schema=default))
    return routines


def read_db_schema(sources: Sequence[DdlSource], reader: DdlReader) -> DbSchema:
    catalog = Catalog()
    result = DbSchema(reader.name, catalog)
    for source in sources:
        wanted = [f for f in source.files if not is_undo_file(f)]
        result.undo_files += [f"{source.name}:{f}" for f in sorted(set(source.files) - set(wanted))]
        ordered, doubtful = order_files(wanted)
        if doubtful:
            place = Place(doubtful[0], 1, 1, source.name)
            result.gaps.append(Gap("order-ambiguous", place, "", f"{len(doubtful)} files"))
        read = []
        shown = {f: reader.dialects(f, source.files[f]) for f in ordered} if not source.dialect else {}
        everywhere = frozenset().union(*shown.values())
        for file in ordered:
            # A file that could be either dialect is of the one that the other files of its source show.
            own = shown.get(file) or everywhere
            dialect = source.dialect or (next(iter(own)) if len(own) == 1 else "")
            ddl = reader.read(source.name, file, source.files[file], dialect)
            routines = _routines_in(ddl.statements, source.schema)
            result.routines.extend(routines)
            read.append((file, tuple(s for s in ddl.statements if s.action != "routine")))
            result.gaps.extend(gap for s in routines for gap in s.gaps)
            made = sum(s.action in ("create", "like") for s in ddl.statements)
            result.create_tables_in_text += ddl.create_tables_in_text
            result.create_tables_read += made
            if made != ddl.create_tables_in_text:
                detail = f"{made} read, {ddl.create_tables_in_text} in the text"
                place = Place(file, 1, 1, source.name)
                result.gaps.append(Gap("create-table-count", place, "CREATE TABLE", detail))
        result.files_read += len(read)
        read.sort(key=lambda item: bool(item[1]) and all(s.kind == "ORM TABLE" for s in item[1]))
        catalog.apply(SourceDdl(source.name, source.group or source.name, source.schema, tuple(read)))
    result.references, unresolved = catalog.references()
    result.gaps += catalog.gaps + unresolved
    result.gaps.sort(key=lambda g: (g.place.source, g.place.file, g.place.line, g.reason))
    return result

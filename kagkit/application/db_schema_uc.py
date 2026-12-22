"""Read the definition files of every source into one catalog. Writes nothing."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from kagkit.domain.db_schema import (
    Catalog,
    Gap,
    Place,
    Reference,
    SourceDdl,
    is_undo_file,
    order_files,
)
from kagkit.ports.ddl import DdlReader


@dataclass(frozen=True)
class DdlSource:
    name: str
    files: Mapping[str, str]  # relative path -> text
    group: str = ""  # sources of one database server share a group; default: the source name
    schema: str = ""


@dataclass
class DbSchema:
    reader: str
    catalog: Catalog
    references: list[Reference] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    undo_files: list[str] = field(default_factory=list)
    files_read: int = 0
    create_tables_in_text: int = 0
    create_tables_read: int = 0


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
        for file in ordered:
            ddl = reader.read(source.name, file, source.files[file])
            read.append((file, ddl.statements))
            made = sum(s.action in ("create", "like") for s in ddl.statements)
            result.create_tables_in_text += ddl.create_tables_in_text
            result.create_tables_read += made
            if made != ddl.create_tables_in_text:
                detail = f"{made} read, {ddl.create_tables_in_text} in the text"
                place = Place(file, 1, 1, source.name)
                result.gaps.append(Gap("create-table-count", place, "CREATE TABLE", detail))
        result.files_read += len(read)
        catalog.apply(SourceDdl(source.name, source.group or source.name, source.schema, tuple(read)))
    result.references, unresolved = catalog.references()
    result.gaps += catalog.gaps + unresolved
    result.gaps.sort(key=lambda g: (g.place.source, g.place.file, g.place.line, g.reason))
    return result

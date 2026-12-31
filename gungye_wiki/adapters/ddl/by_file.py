"""One reader for all definition files: SQL files and Laravel migrations."""

from __future__ import annotations

from dataclasses import replace

from gungye_wiki.adapters.ddl.laravel_migrations import LaravelMigrationReader, is_migration
from gungye_wiki.adapters.ddl.orm_definitions import orm_kind, read_orm
from gungye_wiki.adapters.ddl.routines import read_routines
from gungye_wiki.adapters.ddl.sql_files import SqlDdlReader
from gungye_wiki.domain.db_schema import MYSQL, POSTGRES, Gap, Place, Statement
from gungye_wiki.ports.ddl import FileDdl


class DefinitionReader:
    def __init__(self) -> None:
        self.sql, self.migrations = SqlDdlReader(), LaravelMigrationReader()
        self.name = f"{self.sql.name} {self.migrations.name} orm-ddl/1"

    def dialects(self, file: str, text: str) -> frozenset[str]:
        return frozenset() if is_migration(file) or orm_kind(file) else self.sql.dialects(file, text)

    def read(self, source: str, file: str, text: str, dialect: str = "") -> FileDdl:
        if orm_kind(file):
            return read_orm(source, file, text, self.sql, dialect)
        if not is_migration(file):
            found = self.sql.read(source, file, text, dialect)
            return replace(found, statements=(*found.statements, *read_routines(source, file, text, dialect)))
        found = self.migrations.read(source, file, text)
        if dialect != POSTGRES:
            return found
        place = Place(file, 1, 1, source)
        gap = Gap("unsupported-dialect", place, "MIGRATION", f"column types and key names are those of {MYSQL}")
        return replace(found, statements=(*found.statements, Statement("skipped", place, "MIGRATION", gaps=(gap,))))

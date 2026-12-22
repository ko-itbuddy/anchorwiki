"""One reader for all definition files: SQL files and Laravel migrations."""

from __future__ import annotations

from kagkit.adapters.ddl.laravel_migrations import LaravelMigrationReader, is_migration
from kagkit.adapters.ddl.mysql_sqlglot import MySqlDdlReader
from kagkit.ports.ddl import FileDdl


class DefinitionReader:
    def __init__(self) -> None:
        self.sql, self.migrations = MySqlDdlReader(), LaravelMigrationReader()
        self.name = f"{self.sql.name} {self.migrations.name}"

    def read(self, source: str, file: str, text: str) -> FileDdl:
        return (self.migrations if is_migration(file) else self.sql).read(source, file, text)

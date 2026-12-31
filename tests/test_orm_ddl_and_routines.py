"""Check how ORM schemas, migrations, and SQL routines describe tables."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401

from gungye_wiki.adapters.ddl.by_file import DefinitionReader
from gungye_wiki.application.db_schema_uc import DdlSource, read_db_schema
from gungye_wiki.domain.db_schema import MYSQL, POSTGRES


class OrmDdlAndRoutinesTest(unittest.TestCase):
    def test_schema_loads_prisma_entities_migrations_and_snapshots(self):
        files = {
            "schema.prisma": 'model Invoice {\n id Int @id\n note String?\n @@map("invoices")\n}\n',
            "entry.ts": ('import { Entity, Column } from "typeorm";\n'
                         '@Entity("entries")\nclass Entry { @Column("text") label!: string; }\n'),
            "migration.ts": ("import { Migration } from '@mikro-orm/migrations';\n"
                             "class Migration1 extends Migration { up() { this.addSql('CREATE TABLE receipts (id integer);'); }"
                             " down() { this.addSql('DROP TABLE receipts;'); } }"),
            ".snapshot-main.json": json.dumps({"tables": [{"name": "archive", "columns": {
                "id": {"type": "integer", "primary": True}}, "schema": "public"}]}),
        }
        found = read_db_schema([DdlSource("sample", files, "sample", "public", POSTGRES)], DefinitionReader())
        tables = {table.name: table for table in found.catalog.tables.values()}
        self.assertEqual(set(tables), {"invoices", "entries", "receipts", "archive"})
        self.assertEqual(tables["receipts"].place.file, "migration.ts")

    def test_routines_have_exact_names_and_table_mentions(self):
        sql = ("CREATE TABLE items (id integer);\n"
               "CREATE FUNCTION item_count() RETURNS integer AS $$\n"
               "SELECT COUNT(*) FROM items;\n$$ LANGUAGE SQL;\n"
               "CREATE TRIGGER item_event AFTER INSERT ON items FOR EACH ROW EXECUTE FUNCTION notify();\n")
        found = read_db_schema([DdlSource("sample", {"ddl.sql": sql}, "sample", "public", POSTGRES)], DefinitionReader())
        routines = {item.name: item for item in found.routines}
        self.assertEqual(set(routines), {"item_count", "item_event"})
        self.assertEqual(routines["item_count"].mentions, {"items"})
        self.assertEqual(routines["item_event"].table.name, "items")

    def test_escaped_migration_sql_literal(self):
        source = (r"import { Migration } from '@mikro-orm/migrations'; "
                  r"class Migration1 extends Migration { up() { "
                  r"this.addSql('create table things (name text default \'untitled\')'); } }")
        found = read_db_schema([DdlSource("shop", {"migration.ts": source}, "shop", "public", POSTGRES)],
                               DefinitionReader())
        self.assertEqual([table.name for table in found.catalog.tables.values()], ["things"])

    def test_mysql_reads_writes_and_calls(self):
        sql = ("DELIMITER //\nCREATE PROCEDURE refresh_items() BEGIN\n"
               "INSERT INTO stock (id) SELECT id FROM items;\nDELETE FROM old_stock;\nCALL helper();\nEND//\n")
        found = read_db_schema([DdlSource("shop", {"ddl.sql": sql}, "shop", "", MYSQL)], DefinitionReader())
        routine, = found.routines
        self.assertEqual(routine.reads, {"items"})
        self.assertEqual(routine.writes, {"stock", "old_stock"})
        self.assertEqual(routine.calls, ("helper",))

    def test_postgres_static_calls_and_dynamic_sql(self):
        sql = ("SET search_path TO staff;\n"
               "CREATE PROCEDURE refresh_items() LANGUAGE plpgsql AS $$\n"
               "BEGIN\nPERFORM helper();\nEXECUTE command;\nEND;\n$$;\n")
        found = read_db_schema([DdlSource("shop", {"ddl.sql": sql}, "shop", "public", POSTGRES)], DefinitionReader())
        routine, = found.routines
        self.assertEqual(routine.routine_schema, "staff")
        self.assertEqual(routine.calls, ("helper",))
        self.assertEqual((routine.place.line, routine.place.line_end), (2, 7))
        self.assertEqual([gap.reason for gap in found.gaps], ["routine-dynamic"])

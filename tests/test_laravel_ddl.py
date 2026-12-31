"""Laravel migrations and the names frameworks give: invented files, with what must stay a gap."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.application.db_schema_uc import DdlSource, read_db_schema  # noqa: E402
from gungye_wiki.domain.framework_names import laravel_pivot, laravel_table, spring_physical  # noqa: E402
from test_table_access import needs_parsers  # noqa: E402


class TestNames(unittest.TestCase):
    def test_laravel(self) -> None:
        for name, table in (("Order", "orders"), ("OrderItem", "order_items"), ("Category", "categories"), ("Person", "people"),
                            ("SalesPerson", "sales_people"), ("News", "news"), ("Address", "addresses"), ("Box", "boxes"),
                            ("Day", "days"), ("OrderStatus", "order_statuses"), ("Transaction", "transactions")):
            self.assertEqual(laravel_table(name), table)
        for name in ("Leaf", "Photo", "Bonus", "Index", "Quiz", "Canvas", "Medium", "Salesperson"):
            self.assertEqual(laravel_table(name), "", name)  # the short rules do not settle these
        self.assertEqual(laravel_pivot("Tag", "Article"), "article_tag")

    def test_spring_boot(self) -> None:
        for name, table in (("OrderItem", "order_item"), ("orders", "orders"), ("ORDERS", "orders"), ("URLEntry", "urlentry")):
            self.assertEqual(spring_physical(name), table)
        self.assertEqual(spring_physical("Address2Line"), "")


@needs_parsers
class TestMigrations(unittest.TestCase):
    def read(self, *bodies: str):
        from gungye_wiki.adapters.ddl.by_file import DefinitionReader

        files = {
            f"database/migrations/2024_01_0{n}_000000_x.php":
                "<?php\nuse Illuminate\\Database\\Migrations\\Migration;\nreturn new class extends Migration {\n public function up() {\n"
                + body + "\n }\n public function down() { Schema::drop('orders'); }\n};\n"
            for n, body in enumerate(bodies, 1)
        }
        found = read_db_schema([DdlSource("app", files, "", "main")], DefinitionReader())
        return {t.name: t for t in found.catalog.tables.values()}, found

    CREATE = """Schema::create('orders', function (Blueprint $table) {
      $table->id();
      $table->foreignId('user_id')->constrained();
      $table->string('code', 20)->unique()->comment('shown');
      $table->string('note')->nullable();
      $table->enum('state', ['a', 'b'])->default('a');
      $table->decimal('total', 10, 2);
      $table->timestamps();
      $table->index(['code', 'state']);
    });
    Schema::create('users', function (Blueprint $t) { $t->increments('id'); });"""

    def test_create(self) -> None:
        tables, found = self.read(self.CREATE)
        order = tables["orders"]
        self.assertEqual([(c.name, c.type, c.nullable) for c in order.columns], [
            ("id", "bigint unsigned", False), ("user_id", "bigint unsigned", False), ("code", "varchar(20)", False),
            ("note", "varchar", True), ("state", "enum(2 values)", False), ("total", "decimal(10,2)", False),
            ("created_at", "timestamp", True), ("updated_at", "timestamp", True)])
        self.assertEqual({(k.kind, k.name) for k in order.keys if not k.implicit}, {
            ("primary", "PRIMARY"), ("unique", "orders_code_unique"), ("index", "orders_code_state_index")})
        self.assertEqual([(r.src, r.dst) for r in found.references], [("column.app/main/orders::user_id", "column.app/main/users::id")])
        self.assertEqual((found.gaps, order.incomplete, order.columns[2].place.line), ([], False, 8))

    def test_later_changes(self) -> None:
        tables, found = self.read(self.CREATE, """Schema::table('orders', function (Blueprint $table) {
      $table->dropColumn(['note', 'total']);
      $table->renameColumn('code', 'number');
      $table->text('memo')->after('id');
      $table->string('state', 9)->nullable()->change();
      $table->dropForeign(['user_id']);
    });
    Schema::rename('users', 'members');""")
        self.assertEqual([c.name for c in tables["orders"].columns], ["id", "memo", "user_id", "number", "state", "created_at", "updated_at"])
        self.assertEqual((set(tables), found.references, found.gaps), ({"orders", "members"}, [], []))

    def test_what_is_not_certain_is_a_gap(self) -> None:
        for body, why in (
            ("if (config('x')) { Schema::create('extra', function ($t) { $t->id(); }); }", "condition"),
            ("Schema::create($name, function ($t) { $t->id(); });", "variable"),
            ("foreach (X as $n) { Schema::drop('orders'); }", "condition"),
            ("Schema::connection('other')->create('extra', function ($t) { $t->id(); });", "connection"),
            ("DB::statement('ALTER TABLE orders ADD x INT');", "SQL text"),
            ("Schema::table('orders', function ($t) { if (X) { $t->id('z'); } });", "condition"),
            ("Schema::table('orders', function ($t) { $t->shape('z'); });", "known column"),
            ("Schema::table('orders', function ($t) { addAudit($t); });", "passed on"),
        ):
            with self.subTest(body):
                tables, found = self.read(self.CREATE, body)
                self.assertEqual(set(tables), {"orders", "users"})
                self.assertTrue([g for g in found.gaps if why in g.detail], found.gaps)

    def test_a_guarded_create(self) -> None:
        tables, found = self.read("if (!Schema::hasTable('a')) { Schema::create('a', function ($t) { $t->id(); }); }")
        self.assertEqual((set(tables), found.gaps), ({"a"}, []))

    def test_only_code_makes_a_table(self) -> None:
        from gungye_wiki.adapters.ddl.laravel_migrations import LaravelMigrationReader

        source = "<?php\nreturn new class extends Migration { public function up() {\n" \
                 "// Schema::create('old', function () {});\n$help = 'Schema::create(';\n" \
                 "Schema::create('a', function ($t) { $t->id(); });\n" \
                 "$schema->create('b', function ($t) { $t->id(); });\n} };"
        read = LaravelMigrationReader().read("app", "database/migrations/a.php", source)
        self.assertEqual((read.create_tables_in_text, [s.table.name for s in read.statements]), (2, ["a"]))


if __name__ == "__main__":
    unittest.main()

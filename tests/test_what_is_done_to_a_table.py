"""The four things code does to a table: creates, reads, updates, deletes. `writes` only where the code does not say which."""

from __future__ import annotations

import importlib.util
import unittest
from textwrap import dedent

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.qualified_name import without_types  # noqa: E402

needs_parsers = unittest.skipUnless(importlib.util.find_spec("sqlglot") is not None, "needs the ddl extra (uv run --extra ddl)")


class Base(unittest.TestCase):
    def told(self, use, at: str) -> set[str]:
        """`deletes orders = remove`; for `writes` the reason stands behind a colon."""
        self.assertEqual(use.unread, {})
        self.gaps = {(u.rel, u.raw) for u in use.unsure if without_types(u.spot.qualname) == at}
        return {f"{a.rel} {a.table.name}{f' = {a.said}' if a.said else ''}{f': {a.why}' if a.why else ''}"
                for a in use.accesses if without_types(a.spot.qualname) == at}


@needs_parsers
class TestStatements(unittest.TestCase):
    def test_each_statement_has_its_kind_and_its_word(self) -> None:
        from gungye_wiki.adapters.table_access.sql import read_sql

        for sql, wanted in {
            "INSERT INTO a (x) VALUES (1)": "creates a = INSERT",
            "INSERT IGNORE INTO a (x) VALUES (1)": "creates a = INSERT",
            "INSERT INTO a (x) VALUES (1) ON CONFLICT (x) DO NOTHING": "creates a = INSERT",
            "INSERT INTO a SELECT * FROM b": "creates a = INSERT, reads b",
            "INSERT INTO a SELECT * FROM a WHERE x = 1": "creates a = INSERT, reads a",
            "INSERT INTO a (x) VALUES (1) ON DUPLICATE KEY UPDATE x = 2": "creates a = ON DUPLICATE KEY UPDATE, updates a = ON DUPLICATE KEY UPDATE",
            "INSERT INTO a (x) VALUES (1) ON CONFLICT (x) DO UPDATE SET x = 2": "creates a = ON CONFLICT DO UPDATE, updates a = ON CONFLICT DO UPDATE",
            "REPLACE INTO a (x) VALUES (1)": "creates a = REPLACE, deletes a = REPLACE, updates a = REPLACE",
            "INSERT OR REPLACE INTO a (x) VALUES (1)": "creates a = REPLACE, deletes a = REPLACE, updates a = REPLACE",
            "UPDATE a SET x = 1": "updates a = UPDATE",
            "UPDATE a SET deleted_at = NOW() WHERE i = 1": "updates a = UPDATE deleted_at",
            "UPDATE a SET n = 2, deleted_at = CURRENT_TIMESTAMP": "updates a = UPDATE deleted_at",
            "UPDATE a SET deleted_at = NULL WHERE i = 1": "updates a = UPDATE deleted_at = NULL",
            "UPDATE a SET deleted_at = ? WHERE i = 1": "updates a = UPDATE deleted_at = ?",
            "UPDATE a SET is_deleted = 1": "updates a = UPDATE is_deleted", "UPDATE a SET is_deleted = FALSE": "updates a = UPDATE is_deleted = FALSE",
            "UPDATE a SET del_yn = 'Y'": "updates a = UPDATE del_yn", "UPDATE a SET del_yn = 'N'": "updates a = UPDATE del_yn = N",
            "UPDATE a SET is_deleted = CASE WHEN n > 1 THEN 1 ELSE 0 END": "updates a = UPDATE is_deleted = ?",
            "UPDATE a SET can_delete = 1, delete_count = 2, deleted_by = 3": "updates a = UPDATE",
            "DELETE FROM a WHERE i = 1": "deletes a = DELETE",
            "TRUNCATE TABLE a": "deletes a = TRUNCATE",
            "SELECT * INTO a FROM b": "creates a = SELECT INTO, reads b",
            "MERGE INTO a USING b ON a.i = b.i WHEN MATCHED AND b.x THEN DELETE WHEN MATCHED THEN UPDATE SET n = 1 "
            "WHEN NOT MATCHED THEN INSERT (i) VALUES (b.i)": "creates a = MERGE, deletes a = MERGE, reads b, updates a = MERGE",
            "MERGE INTO a USING b ON a.i = b.i WHEN MATCHED THEN DELETE": "deletes a = MERGE, reads b",
            "MERGE INTO a USING b ON a.i = b.i WHEN MATCHED THEN DO NOTHING": "reads a, reads b",
        }.items():
            with self.subTest(sql):
                found = read_sql(sql)
                self.assertEqual(found.unsure, "")
                self.assertEqual(", ".join(sorted(f"{rel} {t.name}{f' = {word}' if word else ''}" for rel, t, word in found.uses)), wanted)

    def test_an_insert_with_an_open_end_may_do_more(self) -> None:
        from gungye_wiki.adapters.table_access.sql import read_sql

        found = read_sql("INSERT INTO a (x) VALUES (1) anc_hole_1")
        self.assertEqual({(rel, t.name) for rel, t, _ in found.uses}, {("creates", "a"), ("writes", "a")})
        self.assertTrue(found.unsure)
        found = read_sql("DELETE FROM a WHERE x = 1 anc_hole_1")
        self.assertEqual({(rel, t.name) for rel, t, _ in found.uses}, {("deletes", "a")})


JPA = """package shop;
import jakarta.persistence.*;
import org.hibernate.annotations.*;
import org.springframework.data.jpa.repository.*;
"""


@needs_parsers
class TestJava(Base):
    def run_(self, body: str, mark: str = "", parent: str = "", **more: str) -> set[str]:
        from gungye_wiki.adapters.table_access.java import JavaTableReader

        files = {
            "Order.java": JPA + f'{mark}\n@Entity @Table(name = "orders") public class Order {parent} {{ @Id Long id; }}\n',
            "Orders.java": JPA + "interface Orders extends JpaRepository<Order, Long> {\n  void deleteByState(String s);\n"
            '  @Modifying @Query("delete from Order o where o.id = 1") void purge();\n}\n',
            "S.java": JPA + "class S {\n  private final Orders orders; private final EntityManager em; private final org.springframework.jdbc.core.JdbcTemplate jdbc;\n"
            f"  void run(Order given, Long id) {{\n    {body}\n  }}\n}}\n",
        } | {n.replace("__", "/") + ".java": t for n, t in more.items()}
        self.use = JavaTableReader().read(files)
        return self.told(self.use, "S.run")

    def test_words_of_jpa(self) -> None:
        for body, wanted in {
            "orders.save(given);": {"writes orders = save"}, "orders.saveAll(all);": {"writes orders = saveAll"},
            "orders.deleteById(id);": {"deletes orders = deleteById"}, "orders.deleteAllInBatch();": {"deletes orders = deleteAllInBatch"},
            "em.persist(given);": {"creates orders = persist"}, "em.merge(given);": {"writes orders = merge"},
            "em.remove(given);": {"deletes orders = remove"}, "orders.findById(id);": {"reads orders"},
            'em.createQuery("update Order o set o.x = 1");': {"updates orders = UPDATE"},
            'em.createQuery("delete from Order o");': {"deletes orders = DELETE"},
            'jdbc.update("INSERT INTO a (x) VALUES (?)", id); jdbc.update("DELETE FROM a WHERE x = ?", id);': {
                "creates a = INSERT", "deletes a = DELETE"},
        }.items():
            with self.subTest(body):
                self.assertEqual(self.run_(body), wanted)
        self.assertEqual(self.told(self.use, "Orders.deleteByState"), {"deletes orders = deleteByState"})
        self.assertEqual(self.told(self.use, "Orders.purge"), {"deletes orders = DELETE"})

    def test_a_delete_that_only_marks_the_row(self) -> None:
        sql = '@SQLDelete(sql = "UPDATE orders SET deleted_at = now() WHERE id = ?")'
        for mark, body, wanted in (
            (sql, "orders.deleteById(id);", "updates orders = soft delete"), (sql, "em.remove(given);", "updates orders = soft delete"),
            # One DELETE for many rows does not ask for the SQL of the mark.
            (sql, "orders.deleteAllInBatch();", "deletes orders = deleteAllInBatch"),
            (sql, 'em.createQuery("delete from Order o");', "deletes orders = DELETE"),
            ('@SQLDelete(sql = "DELETE FROM orders WHERE id = ? AND v = 1")', "orders.delete(given);", "deletes orders = delete"),
            ("@SQLDelete(sql = Sqls.GONE)", "orders.delete(given);", "writes orders = delete: the SQL of SQLDelete is not known"),
            ("@SoftDelete", "orders.delete(given);", "updates orders = soft delete"),
            ("@SoftDelete", 'em.createQuery("delete from Order o");', "updates orders = soft delete"),
        ):
            with self.subTest(mark=mark, body=body):
                self.assertEqual(self.run_(body, mark), {wanted})

    def test_the_parents_are_read_before_a_delete_is_sure(self) -> None:
        base = JPA + "%s public abstract class Base%s {}\n"
        for parent, more, wanted in (
            ("extends Base", {"Base": base % ("@MappedSuperclass", "")}, "deletes orders = delete"),
            ("extends lib.Base", {}, "writes orders = delete: parent class not read"),
            ("extends Base", {"Base": base % ("@MappedSuperclass", " extends lib.Row")}, "writes orders = delete: parent class not read"),
            ("extends Base", {"Base": base % ('@Entity @SoftDelete', "")}, "updates orders = soft delete"),
            ("extends Base", {"Base": base % ('@MappedSuperclass @SQLDelete(sql = "UPDATE x SET d = 1")', "")},
             "writes orders = delete: a parent class has a delete of its own"),
            ("", {"package-info": "@org.hibernate.annotations.SoftDelete\npackage shop;\n"}, "updates orders = soft delete"),
        ):
            with self.subTest(parent=parent, more=more):
                self.assertEqual(self.run_("orders.delete(given);", parent=parent, **more), {wanted})

    def test_mybatis(self) -> None:
        from gungye_wiki.adapters.table_access.java import JavaTableReader

        code = """package shop;
import org.apache.ibatis.annotations.*;
interface M {
  void put(Item i);
  void drop(long id);
  @Insert("INSERT INTO item (a) VALUES (#{a}) ON DUPLICATE KEY UPDATE a = #{a}") void both(Item i);
}
"""
        xml = """<mapper namespace="shop.M">
  <insert id="put">INSERT INTO item (a) SELECT b FROM box</insert>
  <delete id="drop">DELETE FROM item WHERE id = #{id}</delete>
</mapper>
"""
        use = JavaTableReader().read({"M.java": code, "M.xml": xml})
        self.assertEqual(self.told(use, "M.put"), {"creates item = INSERT", "reads box"})
        self.assertEqual(self.told(use, "M.drop"), {"deletes item = DELETE"})
        self.assertEqual(self.told(use, "M.both"), {"creates item = ON DUPLICATE KEY UPDATE", "updates item = ON DUPLICATE KEY UPDATE"})


PHP = """<?php
namespace App;
use Illuminate\\Database\\Eloquent\\Model;
use Illuminate\\Database\\Eloquent\\SoftDeletes;
use Illuminate\\Support\\Facades\\DB;
"""


@needs_parsers
class TestPhp(Base):
    def run_(self, body: str, order: str = "class Order extends Model {}") -> set[str]:
        from gungye_wiki.adapters.table_access.php import PhpTableReader

        tags = "class Tag extends Model { public function orders() { return $this->belongsToMany(Order::class); } }"
        return self.told(PhpTableReader().read({
            "M.php": f"{PHP}{order}\n{tags}\n", "C.php": f"{PHP}class C {{ function run(Order $order, Tag $tag) {{ {body} }} }}\n"}), "C.run")

    def test_words_of_eloquent(self) -> None:
        for body, wanted in {
            "Order::create([]);": {"creates orders = create"}, "$order->save();": {"writes orders = save"},
            "Order::where('a', 1)->update(['b' => 1]);": {"updates orders = update"}, "$order->increment('n');": {"updates orders = increment"},
            "Order::where('a', 1)->update(['deleted_at' => now()]);": {"updates orders = update deleted_at"},
            "DB::table('orders')->update(['b' => 1, 'deleted_at' => null]);": {"updates orders = update deleted_at = null"},
            "$order->update(['is_deleted' => $given]);": {"updates orders = update is_deleted = ?"},
            "Order::upsert([], 'a');": {"creates orders = upsert", "updates orders = upsert"},
            "Order::updateOrCreate([]);": {"reads orders", "creates orders = updateOrCreate", "updates orders = updateOrCreate"},
            "Order::firstOrCreate([]);": {"reads orders", "creates orders = firstOrCreate"},
            "$order->delete();": {"deletes orders = delete"}, "Order::destroy(1);": {"deletes orders = destroy"},
            "Order::truncate();": {"deletes orders = truncate"}, "DB::table('orders')->delete();": {"deletes orders = delete"},
            "DB::insert('insert into a values (1)'); DB::delete('delete from a');": {"creates a = INSERT", "deletes a = DELETE"},
            "$tag->orders()->attach(1);": {"creates order_tag = attach"}, "$tag->orders()->detach(1);": {"deletes order_tag = detach"},
            "$tag->orders()->sync([1]);": {"creates order_tag = sync", "deletes order_tag = sync"},
            "$tag->orders()->sync([1 => ['n' => 2]]);": {"creates order_tag = sync", "deletes order_tag = sync", "updates order_tag = sync"},
            "$tag->orders()->create([]);": {"creates orders = create", "creates order_tag = create"},
        }.items():
            with self.subTest(body):
                self.assertEqual(self.run_(body), wanted)
                self.assertEqual(self.gaps, set())

    def test_a_delete_that_only_marks_the_row(self) -> None:
        soft = "class Order extends Model { use SoftDeletes; }"
        for body, wanted in {
            "$order->delete();": "updates orders = soft delete", "Order::where('a', 1)->delete();": "updates orders = soft delete",
            "Order::destroy(1);": "updates orders = soft delete", "$order->forceDelete();": "deletes orders = forceDelete",
            "$order->restore();": "updates orders = restore", "DB::table('orders')->delete();": "deletes orders = delete",
        }.items():
            with self.subTest(body):
                self.assertEqual(self.run_(body, soft), {wanted})
        for order, wanted in (
            ("class Row extends Model { use SoftDeletes; } class Order extends Row {}", "updates orders = soft delete"),
            ("trait Gone { use SoftDeletes; } class Order extends Model { use Gone; }", "updates orders = soft delete"),
            ("class Order extends Model { use \\Lib\\CascadeSoftDeletes; }", "writes orders = delete: trait CascadeSoftDeletes not read"),
            ("class Order extends Model { use \\Lib\\HasNotes; }", "deletes orders = delete"),
        ):
            with self.subTest(order):
                self.assertEqual(self.run_("Order::where('a', 1)->delete();", order), {wanted})


@needs_parsers
class TestPython(Base):
    def run_(self, code: str, models: str) -> set[str]:
        from gungye_wiki.adapters.table_access.python import PythonTableReader

        return self.told(PythonTableReader().read({
            "shop/apps.py": "", "shop/models.py": dedent(models), "shop/views.py": f"from shop.models import *\nfrom shop.models import Order\ndef run(given: Order, db):\n    {code}\n",
        }), "run")

    def test_words_of_django(self) -> None:
        models = "from django.db import models\nclass Order(models.Model):\n    class Meta:\n        db_table = 'orders'\n"
        for code, wanted in {
            "Order.objects.create(a=1)": {"creates orders = create"}, "Order.objects.bulk_create([])": {"creates orders = bulk_create"},
            "Order.objects.bulk_create([], update_conflicts=True)": {"creates orders = bulk_create", "updates orders = bulk_create"},
            "Order.objects.filter(a=1).update(a=2)": {"updates orders = update"}, "Order.objects.filter(a=1).delete()": {"deletes orders = delete"},
            "Order.objects.filter(a=1).update(deleted_at=timezone.now())": {"updates orders = update deleted_at"},
            "Order.objects.filter(a=1).update(a=2, is_deleted=False)": {"updates orders = update is_deleted = False"},
            "Order.objects.filter(a=1).update(is_deleted=given)": {"updates orders = update is_deleted = ?"},
            "given.save(update_fields=['a', 'deleted_at'])": {"updates orders = save deleted_at = ?"},
            "Order.objects.get_or_create(a=1)": {"reads orders", "creates orders = get_or_create"},
            "Order.objects.update_or_create(a=1)": {"reads orders", "creates orders = update_or_create", "updates orders = update_or_create"},
            "given.save()": {"writes orders = save"}, "given.save(update_fields=['a'])": {"updates orders = save"},
            "given.save(force_insert=True)": {"creates orders = save"}, "given.delete()": {"deletes orders = delete"},
        }.items():
            with self.subTest(code):
                self.assertEqual(self.run_(code, models), wanted)

    def test_the_parents_and_the_manager_are_read_before_a_delete_is_sure(self) -> None:
        head = "from django.db import models\nimport lib.rows\n"
        table = "    class Meta:\n        db_table = 'orders'\n"
        for above, held, instance, query in (
            ("class Row(models.Model):\n    class Meta:\n        abstract = True\n", ("Row", ""), "deletes orders = delete", "deletes orders = delete"),
            ("", ("lib.rows.Soft, models.Model", ""), "writes orders = delete: parent class not read", "writes orders = delete: parent class not read"),
            ("class Row(models.Model):\n    class Meta:\n        abstract = True\n    def delete(self): pass\n", ("Row", ""),
             "writes orders = delete: Row has a delete of its own", "deletes orders = delete"),
            ("class Rows(models.QuerySet):\n    def delete(self): return self.update(gone=True)\n", ("models.Model", "    objects = Rows.as_manager()\n"),
             "deletes orders = delete", "writes orders = delete: Rows has a delete of its own"),
            ("class Rows(models.QuerySet):\n    def open(self): return self\n", ("models.Model", "    objects = Rows.as_manager()\n"),
             "deletes orders = delete", "deletes orders = delete"),
            ("", ("models.Model", "    objects = lib.rows.Manager()\n"), "deletes orders = delete", "writes orders = delete: manager class not read"),
        ):
            models = f"{head}{above}class Order({held[0]}):\n{held[1]}{table}"
            with self.subTest(models):
                self.assertEqual(self.run_("given.delete()", models), {instance})
                self.assertEqual(self.run_("Order.objects.filter(a=1).delete()", models), {query})

    def test_words_of_sqlalchemy(self) -> None:
        from gungye_wiki.adapters.table_access.python import PythonTableReader

        models = "from sqlalchemy.orm import DeclarativeBase\nclass Base(DeclarativeBase): pass\nclass Order(Base):\n    __tablename__ = 'orders'\n"
        head = "from sqlalchemy import select, insert, update, delete\nfrom sqlalchemy.dialects.postgresql import insert as pg_insert\n" \
            "from sqlalchemy.orm import Session\nfrom shop.models import Order\n"
        for code, wanted in {
            "db.add(Order())": {"writes orders = add"}, "db.merge(Order())": {"writes orders = merge"}, "db.delete(given)": {"deletes orders = delete"},
            "db.bulk_insert_mappings(Order, [])": {"creates orders = bulk_insert_mappings"},
            "db.execute(insert(Order).values(a=1))": {"creates orders = insert"}, "db.execute(update(Order).values(a=1))": {"updates orders = update"},
            "db.execute(delete(Order))": {"deletes orders = delete"}, "db.query(Order).delete()": {"deletes orders = delete"},
            "db.query(Order).filter(Order.id == 1).update({})": {"updates orders = update"},
            "db.execute(update(Order).where(Order.id == 1).values(deleted_at=func.now()))": {"updates orders = update deleted_at"},
            "db.execute(update(Order).values({'is_deleted': False}))": {"updates orders = update is_deleted = False"},
            "db.query(Order).update({'deleted_at': None})": {"updates orders = update deleted_at = None"}, "db.query(Order).update({Order.deleted_at: when()})": {
                "updates orders = update deleted_at"}, "db.execute(select(Order))": {"reads orders"},
            "db.execute(pg_insert(Order).values(a=1).on_conflict_do_update(set_={}))": {
                "creates orders = on_conflict_do_update", "updates orders = on_conflict_do_update"},
            "db.execute(pg_insert(Order).values(a=1).on_conflict_do_nothing())": {"creates orders = insert"},
        }.items():
            with self.subTest(code):
                self.assertEqual(self.told(PythonTableReader().read({
                    "shop/models.py": models, "shop/views.py": f"{head}def run(given: Order, db: Session):\n    {code}\n"}), "run"), wanted)


@needs_parsers
class TestTypeScript(Base):
    def test_words_of_typeorm(self) -> None:
        from gungye_wiki.adapters.table_access.typescript import TypeScriptTableReader

        order = "import { Entity, DeleteDateColumn } from 'typeorm';\n@Entity('orders')\nexport class Order { @DeleteDateColumn() goneAt: Date; }\n"
        head = "import { Repository } from 'typeorm';\nimport { Order } from './order';\nclass S {\n  constructor(private orders: Repository<Order>) {}\n"
        for code, wanted in {
            "this.orders.save(x)": {"writes orders = save"}, "this.orders.insert(x)": {"creates orders = insert"},
            "this.orders.upsert(x, ['a'])": {"creates orders = upsert", "updates orders = upsert"},
            "this.orders.increment({}, 'n', 1)": {"updates orders = increment"}, "this.orders.clear()": {"deletes orders = clear"},
            "this.orders.delete(1)": {"deletes orders = delete"}, "this.orders.remove(x)": {"deletes orders = remove"},
            "this.orders.softDelete(1)": {"updates orders = soft delete"}, "this.orders.restore(1)": {"updates orders = restore"},
            "this.orders.createQueryBuilder().insert().values(x).orUpdate(['a']).execute()": {"creates orders = insert", "updates orders = orUpdate"},
            "this.orders.update(1, { deletedAt: new Date() })": {"updates orders = update deletedAt"},
            "this.orders.update(1, { n: 1, deletedAt: null })": {"updates orders = update deletedAt = null"},
            "this.orders.createQueryBuilder().update().set({ isDeleted: true }).execute()": {"updates orders = update isDeleted"},
            "this.orders.createQueryBuilder().softDelete().where('a = 1').execute()": {"updates orders = soft delete"},
        }.items():
            with self.subTest(code):
                use = TypeScriptTableReader().read({"order.ts": order, "s.ts": f"{head}  async run(x: any) {{ await {code}; }}\n}}\n"})
                self.assertEqual(self.told(use, "S.run"), wanted)

    def test_words_of_prisma(self) -> None:
        from gungye_wiki.adapters.table_access.typescript import TypeScriptTableReader

        schema = """datasource db { provider = "postgresql"
  url = env("DATABASE_URL")
}
model User { id Int @id
  posts Post[]
}
model Post { id Int @id
  author User @relation(fields: [authorId], references: [id])
  authorId Int
  tags Tag[]
}
model Tag { id Int @id
  posts Post[]
}
"""
        head = "import { PrismaClient } from '@prisma/client';\nconst db = new PrismaClient();\n"
        for code, wanted in {
            "db.user.create({ data: { id: 1 } })": {"creates User = create"}, "db.user.updateMany({ data: { id: 1 } })": {"updates User = updateMany"},
            "db.user.deleteMany({})": {"deletes User = deleteMany"},
            "db.user.update({ where: { id: 1 }, data: { deletedAt: new Date() } })": {"updates User = update deletedAt"},
            "db.user.update({ where: { id: 1 }, data: { deletedAt: null } })": {"updates User = update deletedAt = null"},
            "db.user.update({ where: { id: 1 }, data: { deletedAt: undefined } })": {"updates User = update"},
            "db.user.updateMany({ data: { isDeleted: x } })": {"updates User = updateMany isDeleted = ?"},
            "db.user.update({ data: { posts: { update: { where: { id: 1 }, data: { deletedAt: new Date() } } } } })": {
                "updates User = update", "updates Post = update deletedAt"},
            "db.user.upsert({ where: { id: 1 }, create: {}, update: { id: 2 } })": {"reads User", "creates User = upsert", "updates User = upsert"},
            "db.user.upsert({ where: { id: 1 }, create: {}, update: {} })": {"reads User", "creates User = upsert"},
            "db.user.upsert({ where: { id: 1 }, create: {}, update: { ...more } })": {"reads User", "creates User = upsert", "updates User = upsert"},
            "db.user.upsert({ where: { id: 1 }, create: {}, update: { [column]: 2 } })": {"reads User", "creates User = upsert", "updates User = upsert"},
            "db.user.upsert({ where: { id: 1 }, create: {}, update: { /* stays */ } })": {"reads User", "creates User = upsert"},
            "db.user.upsert({ where: { id: 1 }, create: {}, update: given })": {"reads User", "creates User = upsert", "updates User = upsert"},
            "db.user.update({ data: { posts: { upsert: [{ where: { id: 1 }, create: {}, update: {} }] } } })": {"updates User = update", "creates Post = upsert"},
            "db.user.update({ data: { posts: { upsert: [{ where: { id: 1 }, create: {}, update: {} }, { where: { id: 2 }, create: {}, update: { id: 3 } }] } } })":
                {"updates User = update", "creates Post = upsert", "updates Post = upsert"},
            "db.user.update({ where: { id: 1 }, data: { posts: { deleteMany: {} } } })": {"updates User = update", "deletes Post = deleteMany"},
            "db.user.update({ where: { id: 1 }, data: { posts: { connect: { id: 2 } } } })": {"updates User = update", "updates Post = connect"},
            "db.post.update({ where: { id: 1 }, data: { tags: { connect: { id: 2 } } } })": {"updates Post = update", "creates _PostToTag = connect", "reads Tag"},
            "db.post.update({ where: { id: 1 }, data: { tags: { set: [{ id: 2 }] } } })": {
                "updates Post = update", "creates _PostToTag = set", "deletes _PostToTag = set", "reads Tag"},
        }.items():
            with self.subTest(code):
                use = TypeScriptTableReader().read({"schema.prisma": schema, "a.ts": f"{head}async function run() {{ await {code}; }}\n"})
                self.assertEqual(self.told(use, "run"), wanted)
        changed = head.replace("new PrismaClient()", "new PrismaClient().$extends({ query: { user: { async delete({ args }) { return mark(args); } } } })")
        use = TypeScriptTableReader().read({"schema.prisma": schema, "a.ts": f"{changed}async function run() {{ await db.user.delete({{ where: {{ id: 1 }} }}); }}\n"})
        self.assertEqual(self.told(use, "run"), {"writes User = delete: the client is changed by the code: a delete may keep the row"})


class TestOpenPlaces(unittest.TestCase):
    def test_the_kinds_of_change_are_those_of_the_catalogue(self) -> None:
        import tomllib
        from pathlib import Path

        from gungye_wiki.domain.table_access import WRITE, WRITES

        said = tomllib.loads((Path(__file__).resolve().parents[1] / "packs" / "relations.toml").read_text(encoding="utf-8"))
        self.assertEqual({name for name, one in said.items() if isinstance(one, dict) and one.get("under") == WRITE} | {WRITE}, set(WRITES))

    def test_what_is_no_common_change(self) -> None:
        from gungye_wiki.domain.table_access import MARKS, RESTORES, UNKNOWN_VALUE, apart

        for said, wanted in {
            "soft delete": MARKS, "UPDATE deleted_at": MARKS, "update deletedAt": MARKS, "updateMany isDeleted": MARKS, "UPDATE del_yn": MARKS,
            "restore": RESTORES, "recover": RESTORES, "UPDATE deleted_at = NULL": RESTORES, "update isDeleted = false": RESTORES, "UPDATE del_yn = N": RESTORES,
            "UPDATE deleted_at = ?": UNKNOWN_VALUE, "save deleted_at = ?": UNKNOWN_VALUE,
            "": "", "UPDATE": "", "update": "", "save": "", "ON CONFLICT DO UPDATE": "", "UPDATE deleted_by": "", "delete": "",
        }.items():
            with self.subTest(said):
                self.assertEqual(apart(said), wanted)

    def test_an_open_place_says_only_whether_it_reads_or_changes(self) -> None:
        from gungye_wiki.domain.db_schema import TableName
        from gungye_wiki.domain.table_access import Access, Spot, TableUse, Target, Unsure, asks_for, join

        spot = Spot("a.py", "run", "function", (1, 5), 2, 2)
        use = TableUse(accesses=[Access(spot, rel, TableName("s", "gone"), said="upsert") for rel in ("creates", "updates")],
                       unsure=[Unsure(spot, "deletes", "a table from a variable")])
        links, gaps = join(use, {"db:default": Target(frozenset({"g"}), "s", True, True)}, [("g", "s", "orders")])
        self.assertEqual((links, sorted((g.rel, g.raw) for g in gaps)), ([], [("writes", "a table from a variable"), ("writes", "s.gone")]))
        for gap, answers in {"reads": "reads", "writes": "creates updates deletes writes", "reads or writes": "creates reads updates deletes writes"}.items():
            for rel in ("creates", "reads", "updates", "deletes", "writes", "calls"):
                with self.subTest(gap=gap, rel=rel):
                    self.assertEqual(asks_for(gap, rel), rel in answers.split())


if __name__ == "__main__":
    unittest.main()

"""Tables used by TypeScript code: invented code, with traps that must not link."""

from __future__ import annotations

import importlib.util
import unittest

import tests  # noqa: F401 - settings of its own

HAS_PARSERS = all(importlib.util.find_spec(m) for m in ("sqlglot", "tree_sitter", "tree_sitter_typescript"))
needs_parsers = unittest.skipUnless(HAS_PARSERS, "needs the map and ddl extras (uv run --extra map --extra ddl)")


class Base(unittest.TestCase):
    def links(self, files: dict[str, str], at: str | None = "f") -> set[str]:
        from gungye_wiki.adapters.table_access.typescript import TypeScriptTableReader

        self.found = found = TypeScriptTableReader().read(files)
        self.assertEqual(found.unread, {})
        self.gaps = [u.raw for u in found.unsure if at is None or u.spot.qualname == at]
        return {f"{a.rel} {f'{a.table.schema}.' if a.table.schema else ''}{a.table.name}{'' if a.base == 'db:default' else ' ' + a.base}"
                for a in found.accesses if at is None or a.spot.qualname == at}


@needs_parsers
class TestSqlText(Base):
    def test_text_from_a_variable_may_read_or_write(self) -> None:
        self.links({"a.ts": 'import { Pool } from "pg";\nconst pool = new Pool();\nexport async function f(q: string) { await pool.query(q); }\n'})
        self.assertEqual([u.rel for u in self.found.unsure], ["reads or writes"])

    def test_calls_that_run_sql(self) -> None:
        links = self.links({"a.ts": '''
            import { Pool } from "pg";
            const pool = new Pool();
            const ALL = "SELECT * FROM orders";
            export async function f(id: number) {
              await pool.query(ALL + " WHERE id = $1", [id]);
              await pool.query({ text: `INSERT INTO items (a) VALUES (${id})` });
              const { rows } = await pool.query<Row>('UPDATE "Stock" SET n = 1');
              return (await sql`DELETE FROM old WHERE id = ${id}`).count;
            }'''})
        self.assertEqual(links, {"reads orders", "creates items", "updates Stock", "deletes old"})
        self.assertEqual(self.gaps, [])

    def test_what_is_not_certain_is_a_gap(self) -> None:
        links = self.links({"a.ts": '''
            import { Pool } from "pg";
            const pool = new Pool();
            export function f(table: string, text: string, router: any) {
              pool.query(`SELECT * FROM ${table} WHERE a = 1`);
              pool.query(text);
              router.query(text);
              const later = "SELECT * FROM never_run";
            }'''})
        self.assertEqual(links, set())
        self.assertEqual(sorted(self.gaps), ["SQL from a variable", "SQL from a variable", "SQL text that no known call runs", "table name from a variable"])

    def test_a_front_end_without_a_database_is_left_alone(self) -> None:
        self.assertEqual(self.links({"a.tsx": 'export const f = () => <p title="Update the page and set a name">x</p>;'}), set())
        self.assertEqual(self.found.unsure, [])


SCHEMA = '''
datasource db { provider = "postgresql"
  url = env("DATABASE_URL")
}
// model Old { id Int }
model User {
  id    Int     @id
  posts Post[]
  @@map("users")
}
model Post {
  id       Int   @id
  author   User  @relation(fields: [authorId], references: [id])
  authorId Int
  tags     Tag[]
  @@schema("blog")
}
model Tag {
  id    Int    @id
  posts Post[]
}
'''


@needs_parsers
class TestPrisma(Base):
    def prisma(self, code: str, head: str = "", **more: str) -> set[str]:
        return self.links({"prisma/schema.prisma": SCHEMA, "src/a.ts": f'''
            import {{ PrismaClient, Prisma }} from "@prisma/client";
            const db = new PrismaClient();
            {head}
            export async function f(x: any, tx: Prisma.TransactionClient) {{ {code} }}''', **more})

    def test_uses(self) -> None:
        for code, expected in (
            ("await db.user.findMany()", {"reads users"}),
            ("return tx.tag.create({ data: { id: 1 } })", {"creates Tag"}),
            ("await db.user.findMany({ include: { posts: { include: { tags: true } } } })",
             {"reads users", "reads blog.Post", "reads Tag", "reads blog._PostToTag"}),
            ("await db.post.findMany({ where: { author: { is: { id: 1 } } } })", {"reads blog.Post", "reads users"}),
            ("await db.user.update({ where: { id: 1 }, data: { posts: { create: [{ id: 2 }] } } })", {"updates users", "creates blog.Post"}),
            ("await db.post.update({ where: { id: 1 }, data: { author: { connect: { id: 2 } } } })", {"updates blog.Post", "reads users"}),
            ("await db.$transaction(async (t) => { await t.user.delete({ where: { id: 1 } }); })", {"deletes users"}),
            ("await db.$queryRaw`SELECT * FROM users WHERE id = ${x}`", {"reads users"}),
        ):
            with self.subTest(code):
                self.assertEqual(self.prisma(code), expected)
                self.assertEqual(self.gaps, [])

    def test_default_names_are_marked(self) -> None:
        self.prisma("db.tag.count(); db.user.count()")
        self.assertEqual({a.table.name: a.named.by_default for a in self.found.accesses}, {"Tag": "Tag", "users": ""})

    def test_a_service_class(self) -> None:
        links = self.links({"prisma/schema.prisma": SCHEMA, "src/p.ts": '''
            import { PrismaClient } from "../generated/client";
            export class PrismaService extends PrismaClient {}''', "src/a.ts": '''
            import { PrismaService } from "./p";
            export class Users {
              constructor(private readonly prisma: PrismaService) {}
              all() { return this.prisma.user.findMany(); }
            }'''}, "Users.all")
        self.assertEqual(links, {"reads users"})

    def test_traps(self) -> None:
        self.assertEqual(self.prisma("x.user.findMany(); x.other.findMany(); db.user.findMany(x); db.post.findMany({ where: x })"),
                         {"reads users", "reads blog.Post"})
        self.assertEqual(sorted(self.gaps), [
            "Post: where from a variable", "User.findMany() on an object of unknown type", "User: options from a variable"])
        two = {"other/schema.prisma": SCHEMA.replace("model User", "model Person").replace("User ", "Person ")}
        self.assertEqual(self.prisma("db.tag.count()", **two), set())


ENTITIES = '''
    import { Entity, OneToMany, ManyToOne, ManyToMany, JoinTable, Column } from "typeorm";
    @Entity("orders")
    export class Order {
      @OneToMany(() => OrderItem, (i) => i.order) items: OrderItem[];
      @ManyToMany(() => Label) @JoinTable() labels: Label[];
      @Column() state: string;
    }
    @Entity()
    export class OrderItem { @ManyToOne(() => Order) order: Order; }
    @Entity({ name: "label", schema: "ref" })
    export class Label { @Column() a: string; }
    export class Plain { a: string; }
'''


@needs_parsers
class TestPrismaSchema(unittest.TestCase):
    def test_what_a_schema_says_of_a_model(self) -> None:
        from gungye_wiki.adapters.table_access.prisma_schema import PrismaSchema

        text = 'datasource db {\n  url = "postgres://h/db"\n}\n// model Old {\nmodel User {\n' \
               '  id Int @id // @relation("no")\n  posts Post[]\n  note String @default("@@map(\\"no\\") }")\n' \
               '  boss User? @relation(\n    "boss",\n    fields: [id]\n  )\n  @@map(name: "users")\n}\nmodel Post {\n  id Int\n}\n'
        schema = PrismaSchema()
        self.assertEqual(schema.add("s.prisma", text), 1)
        user = schema.named("User")
        self.assertEqual((user.table.name, user.named.line, set(schema.models)), ("users", 13, {"user", "post"}))
        self.assertEqual(sorted(user.fields), ["boss", "id", "note", "posts"])
        boss = user.relations["boss"]
        self.assertEqual((boss.name, boss.holds_key, user.relations["posts"].many), ("boss", True, True))

    def test_a_block_that_never_closes_names_nothing(self) -> None:
        from gungye_wiki.adapters.table_access.prisma_schema import PrismaSchema

        schema = PrismaSchema()
        self.assertEqual((schema.add("s.prisma", 'model A {\n  id Int\n  s String @default("x\n'), schema.models), (0, {}))


class TestTypeOrm(Base):
    def orm(self, code: str, entities: str = ENTITIES, **more: str) -> set[str]:
        return self.links({"src/e.ts": entities, "src/a.ts": f'''
            import {{ Repository, DataSource, EntityManager }} from "typeorm";
            import {{ InjectRepository }} from "@nestjs/typeorm";
            import {{ Order, OrderItem, Label, Plain }} from "./e";
            export class S {{
              constructor(@InjectRepository(Order) private readonly orders: Repository<Order>, private ds: DataSource) {{}}
              async f(m: EntityManager, x: any) {{ {code} }}
            }}''', **more}, "S.f")

    def test_uses(self) -> None:
        for code, expected in (
            ("await this.orders.find()", {"reads orders"}),
            ("await this.orders.save(x)", {"writes orders"}),
            ("await this.orders.find({ relations: ['items'] })", {"reads orders", "reads order_item"}),
            ("await this.orders.find({ relations: { labels: true } })", {"reads orders", "reads ref.label", "reads orders_labels_label"}),
            ("await this.ds.getRepository(OrderItem).findOneBy({ order: { state: 'a' } })", {"reads order_item", "reads orders"}),
            ("await m.delete(Label, 1)", {"deletes ref.label"}),
            ("await this.ds.transaction(async (t) => { await t.save(Order, x); })", {"writes orders"}),
            ("const o = new Order(); await m.save(o)", {"writes orders"}),
            ("await this.orders.createQueryBuilder('o').leftJoinAndSelect('o.items', 'i').where('i.a = 1').getMany()",
             {"reads orders", "reads order_item"}),
            ("await this.ds.createQueryBuilder().delete().from(Label).where('a = 1').execute()", {"deletes ref.label"}),
            ("const q = this.orders.createQueryBuilder('o'); q.innerJoin('o.items', 'i'); return q.getCount()",
             {"reads orders", "reads order_item"}),
            ("await this.ds.query('SELECT * FROM other')", {"reads other"}),
        ):
            with self.subTest(code):
                self.assertEqual(self.orm(code), expected)
                self.assertEqual(self.gaps, [])

    def test_traps(self) -> None:
        for code, expected, gaps in (
            ("x.find(Order)", set(), ["find(Order) on an object of unknown type"]),
            ("m.save(x)", set(), ["save() of an entity from a variable"]),
            ("this.ds.getRepository(x).find()", set(), ["find() of a repository without a known entity"]),
            ("this.ds.getRepository(Plain).find()", set(), ["find() of a repository without a known entity"]),
            ("this.orders.find({ where: x })", {"reads orders"}, ["Order: where from a variable"]),
            ("this.orders.find({ relations: ['nothing'] })", {"reads orders"}, ["Order.nothing"]),
            ("[1].find(x)", set(), []),
        ):
            with self.subTest(code):
                self.assertEqual(self.orm(code), expected)
                self.assertEqual(self.gaps, gaps)

    def test_an_entity_class_without_a_name_does_not_stop_the_reading(self) -> None:
        use = 'import { EntityManager } from "typeorm";\nimport Anon from "./anon";\nexport class S { async f(m: EntityManager) { await m.find(Anon) } }\n'
        self.links({"src/anon.ts": 'import { Entity } from "typeorm";\n@Entity()\nexport default class {}\n', "src/a.ts": use}, "S.f")

    def test_a_naming_rule_of_its_own(self) -> None:
        own = {"src/db.ts": 'import { DataSource } from "typeorm"; export const d = new DataSource({ type: "postgres", namingStrategy: new Own() });'}
        self.assertEqual(self.orm("this.ds.getRepository(OrderItem).find(); this.orders.find()", **own), {"reads orders"})
        self.assertEqual(self.gaps, ["OrderItem computes its table"])


if __name__ == "__main__":
    unittest.main()

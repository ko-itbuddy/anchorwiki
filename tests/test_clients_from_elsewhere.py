"""A database client that comes from another package or out of a function: invented code.

A table is linked only when the code proves which client it is; all else is a gap that names the place.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from tests import sourced  # noqa: E402

HAS_PARSERS = all(importlib.util.find_spec(m) for m in ("sqlglot", "tree_sitter", "tree_sitter_typescript"))
needs_parsers = unittest.skipUnless(HAS_PARSERS, "needs the map and ddl extras (uv run --extra map --extra ddl)")

SCHEMA = 'datasource db {\n  provider = "postgresql"\n}\nmodel Item {\n  id Int @id\n}\n'
PRISMA = 'import { PrismaClient } from "@prisma/client";\n'
TYPEORM = 'import { DataSource } from "typeorm";\n'
ENTITY = 'import { Entity, PrimaryColumn } from "typeorm";\n@Entity("item")\nexport class Item { @PrimaryColumn() id: number; }\n'
UNKNOWN = "Item.delete() on an object of unknown type"
NOT_FOLLOWED = "Item.delete() on a client whose making was not followed: "

# The five ways of making one client; `{new}` makes it and `{type}` is its type.
WAYS = {
    "plain": "export const client = {new};\n",
    "??": "const held = globalThis as unknown as {{ client?: {type} }};\n"
          "export const client = held.client ?? {new};\n"
          'if (process.env.NODE_ENV !== "production") held.client = client;\n',
    "||": "declare global {{ var client: {type} | undefined }}\n"
          "export const client = global.client || {new};\n"
          "global.client = client;\n",
    "keep": "function keep<T>(name: string, make: () => T): T {{\n"
            "  const held = globalThis as unknown as Record<string, T>;\n"
            "  held[name] ??= make();\n"
            "  return held[name];\n"
            "}}\n"
            'export const client = keep("client", () => {new});\n',
    "call": "const make = () => {new};\nexport const client = make();\n",
}


def made(way: str, new: str = "new PrismaClient()", type_: str = "PrismaClient", head: str = PRISMA) -> str:
    return head + WAYS[way].format(new=new, type=type_)


def repository(client: str, where: str = "@bakery/db", **more: str) -> dict[str, str]:
    """A package that makes the client and one that deletes an item with it."""
    return {
        "schema.prisma": SCHEMA,
        "packages/db/package.json": json.dumps({"name": "@bakery/db", "main": "./src/index.ts"}),
        "packages/db/src/index.ts": client,
        "apps/app/package.json": json.dumps({"name": "@bakery/app"}),
        "apps/app/src/a.ts": f'import {{ client }} from "{where}";\nexport async function f() {{ await client.item.delete({{ where: {{ id: 1 }} }}); }}\n',
        **more,
    }


RELATIVE = "../../../packages/db/src"


@needs_parsers
class Base(unittest.TestCase):
    def read(self, files: dict[str, str]) -> set[str]:
        from gungye_wiki.adapters.table_access.typescript import TypeScriptTableReader

        self.found = found = TypeScriptTableReader().read(files)
        self.assertEqual(found.unread, {})
        self.gaps = [u.raw for u in found.unsure if u.spot.qualname == "f"]
        return {f"{a.rel} {a.table.name}" for a in found.accesses if a.spot.qualname == "f"}

    def followed(self, files: dict[str, str]) -> None:
        self.assertEqual((self.read(files), self.gaps), ({"deletes Item"}, []))

    def stopped(self, files: dict[str, str], place: str) -> None:
        self.assertEqual((self.read(files), self.gaps), (set(), [NOT_FOLLOWED + place]))


class TestTheFiveWays(Base):
    def test_by_a_relative_import_and_by_the_name_of_a_package(self) -> None:
        for way in WAYS:
            for where in (RELATIVE, "@bakery/db"):
                with self.subTest(way=way, where=where):
                    self.followed(repository(made(way), where))

    def test_by_the_paths_of_a_tsconfig(self) -> None:
        config = json.dumps({"compilerOptions": {"paths": {"~db": ["../../packages/db/src/index"]}}})
        self.followed(repository(made("??"), "~db", **{"apps/app/tsconfig.json": config}))

    def test_a_data_source_of_typeorm(self) -> None:
        for way in WAYS:
            for where in (RELATIVE, "@bakery/db"):
                with self.subTest(way=way, where=where):
                    files = {
                        "packages/db/package.json": json.dumps({"name": "@bakery/db", "main": "./src/index.ts"}),
                        "packages/db/src/index.ts": made(way, 'new DataSource({ type: "postgres" })', "DataSource", TYPEORM),
                        "apps/app/src/item.ts": ENTITY,
                        "apps/app/src/a.ts": f'import {{ client }} from "{where}";\nimport {{ Item }} from "./item";\n'
                                             "export async function f() { await client.getRepository(Item).delete(1); }\n",
                    }
                    self.assertEqual((self.read(files), self.gaps), ({"deletes item"}, []))


def keeper(body: str, above: str = "", call: str = 'keep("client", () => new PrismaClient())') -> str:
    return (f"{PRISMA}{above}const held = globalThis as unknown as Record<string, any>;\n"
            f"function keep(name: string, make: () => any) {{\n{body}\n}}\nexport const client = {call};\n")


class TestFunctions(Base):
    def test_the_forms_that_give_back_what_the_argument_makes(self) -> None:
        for body, above in (
            ("return make();", ""),
            ("return held[name] ?? make();", ""),
            ("return held[name] || make();", ""),
            ("return (held[name] ??= make());", ""),
            ("held[name] ??= make();\nreturn held[name];", ""),
            ("if (!held[name]) held[name] = make();\nreturn held[name];", ""),
            ("if (!held[name]) { held[name] = make(); }\nreturn held[name];", ""),
            ("const value = held[name] ?? make();\nheld[name] = value;\nreturn value;", ""),
            ("return (cached ??= make());", "let cached: PrismaClient | undefined;\n"),
            ("return (cache[name] ??= make());", "const cache: Record<string, PrismaClient> = {};\n"),
        ):
            with self.subTest(body=body):
                self.followed(repository(keeper(body, above)))

    def test_a_property_of_global_this_set_and_given_back(self) -> None:
        body = "globalThis.client ??= make();\nreturn globalThis.client;"
        self.followed(repository(keeper(body)))
        self.followed(repository(f"{PRISMA}export const client = globalThis.client ??= new PrismaClient();\n"))
        self.followed(repository(f"{PRISMA}export const client = globalThis.client || (globalThis.client = new PrismaClient());\n"))

    def test_what_a_function_returns(self) -> None:
        for body in (
            "function make() { return new PrismaClient(); }\nexport const client = make();\n",
            "function make(a: boolean) {\n  if (a) { return new PrismaClient({ log: [] }); }\n  return new PrismaClient();\n}\n"
            "export const client = make(true);\n",
            "function make() {\n  const inner = () => { return 1; };\n  return new PrismaClient();\n}\nexport const client = make();\n",
            "async function make() { return new PrismaClient(); }\nexport const client = await make();\n",
            "const factory = { make: () => new PrismaClient() };\nexport const client = factory.make();\n",
            "const one = () => new PrismaClient();\nconst two = () => one();\nexport const client = two();\n",
        ):
            with self.subTest(body=body):
                self.followed(repository(PRISMA + body))

    def test_a_declared_type_on_the_left_of_a_default(self) -> None:
        for given in ("given?: PrismaClient", "given: PrismaClient | undefined"):
            with self.subTest(given=given):
                body = f"function make({given}) {{ return given ?? new PrismaClient(); }}\nexport const client = make();\n"
                self.followed(repository(PRISMA + body))


class TestNotFollowed(Base):
    def at(self, body: str, line: str, **more: str) -> None:
        """The reason names the line of `packages/db/src/index.ts` that holds `line`."""
        files = repository(PRISMA + body, **more)
        number = next(n for n, text in enumerate(files["packages/db/src/index.ts"].splitlines(), 1) if line in text)
        self.stopped(files, f"packages/db/src/index.ts:{number}")

    def test_a_function_that_returns_nothing(self) -> None:
        self.at("function make() {\n  new PrismaClient();\n}\nexport const client = make();\n", "function make")
        self.at("function make(a: boolean) {\n  if (a) return;\n  return new PrismaClient();\n}\nexport const client = make(true);\n",
                "return;")

    def test_a_function_that_returns_something_else(self) -> None:
        self.at("function make() {\n  return { client: new PrismaClient() };\n}\nexport const client = make();\n", "return {")

    def test_a_function_that_returns_two_kinds(self) -> None:
        self.at("function make(a: boolean) {\n  if (a) return new PrismaClient();\n  return new Map();\n}\n"
                "export const client = make(true);\n", "new Map")

    def test_a_function_that_calls_itself_and_a_generator(self) -> None:
        self.at("function make(): any {\n  return make();\n}\nexport const client = make();\n", "return make()")
        self.at("function* make() {\n  return new PrismaClient();\n}\nexport const client = make();\n", "function* make")

    def test_an_async_function_that_is_not_awaited(self) -> None:
        self.at("async function make() { return new PrismaClient(); }\nexport const client = make();\n", "export const client")
        keep = keeper("return make();", call='keep("client", async () => new PrismaClient())')
        self.at(keep.removeprefix(PRISMA), "async () =>")

    def test_keep_that_calls_the_argument_and_returns_something_else(self) -> None:
        self.at(keeper('make();\nreturn "done";').removeprefix(PRISMA), "return")

    def test_keep_that_holds_another_value_under_the_name(self) -> None:
        for body in ("held[name] ??= make();\nheld[name] = null;\nreturn held[name];",
                     "held[name] ??= make();\nif (name) return undefined;\nreturn held[name];"):
            with self.subTest(body=body):
                files = repository(keeper(body))
                self.assertEqual(self.read(files), set())
                self.assertTrue(self.gaps[0].startswith(NOT_FOLLOWED), self.gaps)

    def test_keep_that_reads_from_a_place_that_others_may_fill(self) -> None:
        for above, body in (
            ("const cache = { client: new Map() };\n", "return (cache.client ??= make());"),
            ("const cache: any = {};\ncache.client = new Map();\n", "return (cache.client ??= make());"),
            ("const cache: any = {};\ncache[\"client\"] = new Map();\n", "return (cache[name] ??= make());"),
            ("", "return window.client ?? make();"),
            ("import { cache } from \"some-library\";\n", "return cache.client ?? make();"),
            ("let cached: any = new Map();\n", "return (cached ??= make());"),
        ):
            with self.subTest(above=above, body=body):
                self.assertEqual(self.read(repository(keeper(body, above))), set())

    def test_keep_that_is_handed_the_place(self) -> None:
        body = (f"{PRISMA}function pick(given: any, make: () => any) {{\n  return given ?? make();\n}}\n"
                "export const client = pick(new Map(), () => new PrismaClient());\n")
        self.assertEqual(self.read(repository(body)), set())

    def test_keep_twice_with_one_name_and_two_functions(self) -> None:
        other = 'export const cache = keep("client", () => new Map());\n'
        self.at(keeper("held[name] ??= make();\nreturn held[name];").removeprefix(PRISMA) + other, "export const cache")

    def test_keep_twice_with_two_names_and_twice_with_one_function(self) -> None:
        body = keeper("held[name] ??= make();\nreturn held[name];")
        self.followed(repository(body + 'export const cache = keep("cache", () => new Map());\n'))
        same = keeper("held[name] ??= make();\nreturn held[name];", "const build = () => new PrismaClient();\n", 'keep("client", build)')
        self.followed(repository(same + 'export const again = keep("client", build);\n'))

    def test_keep_with_a_name_that_is_not_written_out(self) -> None:
        self.at(keeper("return (held[name] ??= make());", "declare const which: string;\n",
                       "keep(which, () => new PrismaClient())").removeprefix(PRISMA), "export const client")

    def test_keep_of_a_library(self) -> None:
        files = repository(f'{PRISMA}import {{ keep }} from "some-library";\nexport const client = keep("client", () => new PrismaClient());\n')
        self.stopped(files, "packages/db/src/index.ts:2 (import of keep)")

    def test_an_import_without_a_file(self) -> None:
        files = repository(PRISMA, **{"packages/db/src/index.ts": 'export { client } from "./gone";\n'})
        self.stopped(files, "packages/db/src/index.ts:1 (import of client)")

    def test_global_this_given_another_value_elsewhere(self) -> None:
        files = repository(made("??"), **{"apps/app/src/setup.ts": "const fake = new Map();\n(globalThis as any).client = fake;\n"})
        self.stopped(files, "apps/app/src/setup.ts:2")
        files = repository(made("||"), **{"apps/app/src/setup.ts": 'global["client"] = undefined;\n'})
        self.stopped(files, "apps/app/src/setup.ts:1")

    def test_a_default_after_a_value_of_another_type(self) -> None:
        body = ("class Other {}\nfunction make(given?: Other) {\n  return given ?? new PrismaClient();\n}\n"
                "export const client = make();\n")
        self.at(body, "given ??")

    def test_a_default_after_a_value_without_a_type(self) -> None:
        self.at("declare function find(): any;\nexport const client = find() ?? new PrismaClient();\n", "find() ??")

    def test_a_parameter_without_a_type_stays_an_unknown_object(self) -> None:
        files = {"schema.prisma": SCHEMA, "a.ts": PRISMA + "export function f(client) { client.item.delete({}); }\n"}
        self.assertEqual((self.read(files), self.gaps), (set(), [UNKNOWN]))


class TestPackages(Base):
    def package(self, manifest: dict, where: str = "@bakery/db", **more: str) -> dict[str, str]:
        files = repository(made("plain"), where, **more)
        files["packages/db/package.json"] = json.dumps({"name": "@bakery/db", **manifest})
        return files

    def not_found(self, files: dict[str, str]) -> None:
        self.assertEqual(self.read(files), set())
        self.assertEqual(len(self.gaps), 1, self.gaps)
        self.assertRegex(self.gaps[0], r"not followed: apps/app/src/a\.ts:1 \(import of client\)$")

    def test_exports_with_conditions(self) -> None:
        for exports in (
            "./src/index.ts",
            {".": "./src/index.ts"},
            {"types": "./types.d.ts", "import": "./src/index.ts"},
            {".": {"types": "./types.d.ts", "node": {"require": "./src/index.ts"}}},
            {".": {"import": "./src/index.ts", "require": "./src/gone.js"}},
        ):
            with self.subTest(exports=exports):
                self.followed(self.package({"exports": exports, "main": "./src/gone.js"}))

    def test_exports_by_path_and_with_a_star(self) -> None:
        client = {"packages/db/src/client.ts": made("plain")}
        self.followed(self.package({"exports": {"./client": "./src/client.ts"}}, "@bakery/db/client", **client))
        self.followed(self.package({"exports": {"./*": "./src/*.ts"}}, "@bakery/db/client", **client))

    def test_a_package_is_looked_up_when_the_paths_lead_nowhere(self) -> None:
        config = json.dumps({"compilerOptions": {"paths": {"*": ["./types/*"]}}})
        self.followed(self.package({"main": "./src/index.ts"}, **{"apps/app/tsconfig.json": config}))

    def test_exports_name_all_there_is(self) -> None:
        self.not_found(self.package({"exports": {"./client": "./src/index.ts"}, "main": "./src/index.ts"}))
        self.not_found(self.package({"exports": {".": {"types": "./src/index.ts"}}, "main": "./src/index.ts"}))
        self.not_found(self.package({"exports": {"./*": "./src/*.ts", "./index": None}}, "@bakery/db/index"))

    def test_without_exports(self) -> None:
        self.followed(self.package({"module": "./src/index.ts", "main": "./src/gone.js"}))
        self.followed(self.package({}, **{"packages/db/index.ts": made("plain")}))
        self.followed(self.package({}, "@bakery/db/src/index"))
        self.followed(self.package({}, "@bakery/db/src"))

    def test_a_built_file_is_read_as_its_source_only_when_the_tsconfig_writes_both_folders(self) -> None:
        both = json.dumps({"compilerOptions": {"outDir": "./dist", "rootDir": "./src"}})
        self.followed(self.package({"main": "./dist/index.js"}, **{"packages/db/tsconfig.json": both}))
        self.followed(self.package({"exports": {".": "./dist/index.js"}}, **{"packages/db/tsconfig.json": both}))
        for options in ({"outDir": "./dist"}, {"rootDir": "./src"}, {}):
            with self.subTest(options=options):
                config = json.dumps({"compilerOptions": options})
                self.not_found(self.package({"main": "./dist/index.js"}, **{"packages/db/tsconfig.json": config}))
        self.not_found(self.package({"main": "./dist/index.js"}, **{"packages/db/tsconfig.build.json": both}))
        self.not_found(self.package({"main": "./dist/index.js"}))

    def test_two_packages_of_one_name(self) -> None:
        self.not_found(self.package({"main": "./src/index.ts"}, **{"copy/package.json": json.dumps({"name": "@bakery/db"})}))

    def test_a_package_json_that_cannot_be_read(self) -> None:
        files = repository(made("plain"))
        files["packages/db/package.json"] = '{"name": "@bakery/db", "main": '
        self.not_found(files)
        self.assertEqual(self.found.files, 3)

    def test_names_passed_on(self) -> None:
        client = {"packages/db/src/client.ts": made("plain")}
        for index in ('export { client } from "./client";\n', 'export * from "./client";\n', 'export * from "./more";\n'
                      'export * from "./client";\n', 'export * from "@prisma/client";\nexport * from "./client";\n'):
            with self.subTest(index=index):
                more = {**client, "packages/db/src/more.ts": "export const other = 1;\n"}
                self.followed(repository(index, **more))
        renamed = {**client, "packages/db/src/other.ts": 'export { client as db } from "./client";\n'}
        self.followed(repository('export { db as client } from "./other";\n', **renamed))

    def test_a_name_that_two_modules_pass_on_or_none(self) -> None:
        two = {"packages/db/src/client.ts": made("plain"), "packages/db/src/more.ts": "export const client = new Map();\n"}
        index = 'export * from "./client";\nexport * from "./more";\n'
        self.assertEqual(self.read(repository(index, **two)), set())
        self.assertEqual(self.gaps, [NOT_FOLLOWED + "apps/app/src/a.ts:1 (import of client)"])
        circle = {"packages/db/src/more.ts": 'export * from "./index";\n'}
        self.assertEqual(self.read(repository('export * from "./more";\n', **circle)), set())


class TestKeptAsBefore(Base):
    def test_a_delete_through_a_wrapped_client_is_a_write(self) -> None:
        soft = "new PrismaClient().$extends({ query: { item: { async delete({ args }) { return args; } } } })"
        for way in WAYS:
            with self.subTest(way=way):
                self.assertEqual(self.read(repository(made(way, soft))), {"writes Item"})

    def test_the_config_files_are_not_counted_as_read_or_as_places(self) -> None:
        from gungye_wiki.adapters.table_access.typescript import TypeScriptTableReader

        reader = TypeScriptTableReader()
        for name in ("package.json", "a/package.json", "tsconfig.json", "a/jsconfig.json", "tsconfig.app.json"):
            self.assertEqual(reader.language(name), "config", name)
        self.assertIsNone(reader.language("a/other.json"))
        self.assertEqual(reader.count_sites({"package.json": '{"scripts": {"x": "prisma.item.delete()"}}'}), 0)
        self.read(repository(made("plain")))
        self.assertEqual(self.found.files, 3)


@needs_parsers
class TestInKb(unittest.TestCase):
    def setUp(self) -> None:
        from scripts import add_source, ddl, init, record
        from test_map_kb import run
        from test_map_write import commit, git

        self.run_cli, self.commit, self.ddl_cli, self.record_cli = run, commit, ddl, record
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb = self.root / "kb"
        pack = Path(__file__).resolve().parent.parent / "packs" / "code-repo"
        self.assertEqual(run(init.main, "--kb", str(self.kb), "--pack", str(pack))[0], 0)
        files = repository(made("??"))
        for name, mine, settings in (("db", {"V1__start.sql": 'CREATE TABLE "Item" (id int PRIMARY KEY);\n'},
                                      {"ddl": {"dialect": "postgres"}}),
                                     ("api", files, {})):
            (self.root / name).mkdir()
            git(self.root / name, "init", "-b", "main")
            commit(self.root / name, mine)
            done = run(add_source.main, name, f"../{name}", "--kb", str(self.kb), "--kind", "code", "--branch", "main",
                       "--settings", json.dumps(settings))
            self.assertEqual(done[0], 0, done)
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as config:
            config.write('\n[fallback_ok]\napi = "test"\n')

    def draw(self) -> None:
        done = self.run_cli(self.ddl_cli.main, "--kb", str(self.kb))
        self.assertEqual(done[0], 0, done)

    def rows(self, table: str):
        from tests.living_codec import WikiCodec

        return WikiCodec().read(str(self.kb / "dumps")).table(table)

    def bind(self) -> None:
        from gungye_wiki.domain.writer_rules import attrs_of

        gap = next(n["id"] for n in self.rows("node") if n["type"] == "gap" and attrs_of(n).get("base") == "db:default")
        row = {"id": "bind.api/db%3Adefault", "type": "binding", "label": "db:default", "summary": "", "origin": "agent",
               "confidence": "heuristic", "attrs_json": json.dumps({"client": "api", "base": "db:default", "server": "db"})}
        done = self.run_cli(self.record_cli.main, "node", "--kb", str(self.kb), "--json", json.dumps(row), "--gap", gap, *sourced.of_gap(self.kb, gap))
        self.assertEqual(done[0], 0, done)

    def deletes(self) -> list[str]:
        return [e["dst"] for e in self.rows("edge") if e["rel"] == "deletes"]

    def open_gaps(self) -> dict[str, str]:
        from gungye_wiki.domain.writer_rules import attrs_of

        return {n["id"]: attrs_of(n).get("raw", "") for n in self.rows("node") if n["type"] == "gap" and attrs_of(n)["state"] == "open"}

    def test_a_change_of_package_json_alone_is_read_again_and_a_gap_keeps_its_id(self) -> None:
        from gungye_wiki.domain.node_id import gap_id

        self.draw()
        self.bind()
        self.draw()
        self.assertEqual(len(self.deletes()), 1, self.open_gaps())
        self.commit(self.root / "api", {"packages/db/package.json": json.dumps({"name": "@bakery/store", "main": "./src/index.ts"})})
        self.draw()
        self.assertEqual(self.deletes(), [])
        expected = gap_id("api", "apps/app/src/a.ts", "f", "table", {"rel": "writes", "raw": UNKNOWN})
        self.assertEqual(self.open_gaps().get(expected), NOT_FOLLOWED + "apps/app/src/a.ts:1 (import of client)", self.open_gaps())


if __name__ == "__main__":
    unittest.main()

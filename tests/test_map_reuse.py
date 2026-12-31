"""A map reads again only what a change can touch, and stores the same as one that reads everything."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from scripts import add_source, query  # noqa: E402
from test_map_kb import API, WEB, KbCase, git, run  # noqa: E402
from test_map_write import commit  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402

JAVA = "src/main/java/Orders.java"


@NEEDS_PARSERS
class TestOnlyWhatChanged(KbCase):
    def setUp(self) -> None:
        super().setUp()
        self.states.clear()  # every server answers: nothing was read by parsing in its place

    def read_again(self) -> set[tuple[str, str]]:
        """(source, language) of the servers the last map started."""
        return {(u.source, u.language) for servers in self.started for u in servers.account}

    def map(self, *args: str, code: int = 0) -> tuple[str, str]:
        self.started.clear()
        return super().map(*args, code=code)

    def same_as_full(self) -> None:
        def state() -> dict[str, bytes]:
            kept = {p.name: p.read_bytes() for p in (self.kb / ".state").glob("*.json") if p.name != "fetch-stamp.json"}
            return self.bytes() | kept

        before = state()
        self.map("--full")
        self.assertEqual(state(), before)

    def test_each_kind_of_change(self) -> None:
        self.map()
        web, api, shop = (self.root / n for n in ("web", "api", "shop"))
        ts = {("web", "typescript")}
        java = {("api", "java")}

        def settings() -> None:
            done = run(add_source.main, "api", "../api", "--kb", str(self.kb), "--kind", "code", "--branch", "main",
                       "--settings", json.dumps({"map": {"prefix": "/v2"}}))
            self.assertEqual(done[0], 0, done)

        def remove() -> None:
            git(web, "rm", "-q", "src/more.ts")
            git(web, "commit", "-qm", "x")

        def rename() -> None:
            git(api, "mv", JAVA, "src/main/java/Renamed.java")
            git(api, "commit", "-qm", "x")

        steps = (
            ("a binding", lambda: self.bind(), set()),
            ("a text file", lambda: commit(api, {"README.md": "hello\n"}), set()),
            ("a body", lambda: commit(api, {JAVA: API.replace("return all();", "log(); return all();")}), java),
            ("lines moved", lambda: commit(api, {JAVA: "// one\n// two\n" + API}), java),
            ("a route", lambda: commit(api, {JAVA: API.replace("/{id}", "/by/{id}")}), java),
            ("a new client file", lambda: commit(web, {"src/more.ts": WEB.replace("function ", "function my_")}), ts),
            ("a removed file", remove, ts),
            ("a file of another language", lambda: commit(web, {"tool.py": "def run():\n    run()\n"}), {("web", "python")}),
            ("a renamed file", rename, java),
            ("a settings file of the server", lambda: commit(api, {
                "src/main/resources/application.properties": "server.servlet.context-path=/ctx\n"}), java),
            ("the settings of the source", settings, java),
            ("a project file", lambda: commit(web, {"tsconfig.json": "{}\n"}), ts),
            ("a PHP route", lambda: commit(shop, {"routes/web.php": "<?php Route::get('x', 'X@y');\n"}), {("shop", "php")}),
        )
        for name, change, read in steps:
            with self.subTest(name):
                change()
                self.map()
                self.assertEqual(self.read_again(), read)
                self.same_as_full()

    def test_a_source_whose_calls_are_kept_names_its_functions_as_before(self) -> None:
        def named() -> set[str]:
            return {n["id"].partition("::")[2] for n in self.rows().table("node") if "Orders.java::" in n["id"]}

        self.map()
        self.assertEqual(named(), {"Orders.list()", "Orders.one(Long)"})
        self.bind()
        self.map()  # the routes are joined again, the calls of the server are kept
        self.assertEqual((self.read_again(), named()), (set(), {"Orders.list()", "Orders.one(Long)"}))
        self.same_as_full()

    def test_the_words_of_a_screen_are_kept_with_the_reading(self) -> None:
        commit(self.root / "web", {"src/Orders.tsx": (
            'import { list } from "./orders";\nexport const Orders = () => <><h1>Purchases</h1>'
            "<button onClick={list}>Refresh</button></>;\n"), "tools.py": "def pack():\n    return 1\n"})
        self.map()
        self.bind()

        def words() -> tuple[list, str]:
            rows = self.rows()
            proofs = [json.loads(e["locator_json"]) for e in rows.table("evidence") if "|requests|" in e["row_key"]]
            return [p["said"] for p in proofs if "said" in p], rows.get("node", ("mod.web/src/Orders.tsx",))["summary"]

        expected = [{"path": "src/Orders.tsx", "text": "Refresh"}], "Module src/Orders.tsx: Purchases, Refresh"
        self.map()
        self.assertEqual(self.read_again(), set())
        self.assertEqual(words(), ([expected[0]], expected[1]))
        self.same_as_full()
        self.extract()
        self.assertEqual(words(), ([expected[0]], expected[1]), "extraction leaves them")
        self.map()
        self.assertEqual(words(), ([expected[0]], expected[1]))
        code, found, told = run(query.main, "purchases", "--kb", str(self.kb))
        self.assertEqual(code, 0, told)
        self.assertIn("mod.web/src/Orders.tsx", found)

    def test_it_says_what_was_not_read_again(self) -> None:
        self.map()
        commit(self.root / "api", {JAVA: "// one\n" + API})
        out, _ = self.map()
        self.assertIn("language server api: java", out)
        self.assertNotIn("language server web", out)
        self.assertIn("same files and tools as last time in web, not read again: ts-calls", out)

    def test_another_tool_reads_again(self) -> None:
        self.map()
        self.bind()
        with mock.patch.object(TsCallReader, "version", "next"):
            self.map()
        self.assertEqual(self.read_again(), {("web", "typescript")})

    def test_a_failed_or_parsed_reading_is_not_kept(self) -> None:
        self.states["java"] = "breaks"
        self.map(code=1)
        self.states.clear()
        self.map()
        self.assertIn(("api", "java"), self.read_again())
        self.same_as_full()

    def test_a_damaged_or_foreign_file_is_not_used(self) -> None:
        self.map()
        files = sorted((self.root / "cache" / "readings").glob("*/*.json"))
        self.assertTrue(files)
        for path in files:
            path.write_text(path.read_text(encoding="utf-8").replace("orders", "ORDERS"), encoding="utf-8")
        self.bind()
        self.map()
        self.assertIn(("api", "java"), self.read_again())
        self.same_as_full()

    @unittest.skipUnless(hasattr(__import__("os"), "getuid"), "POSIX permissions")
    def test_a_folder_others_can_write_to_is_not_used(self) -> None:
        self.map()
        (self.root / "cache" / "readings").chmod(0o777)
        self.bind()
        self.map()
        self.assertIn(("api", "java"), self.read_again())

    def test_a_kb_without_a_cache_keeps_nothing(self) -> None:
        config = self.kb / "kb.toml"
        text = config.read_text(encoding="utf-8")
        self.assertIn("cache = ", text)
        lines = ['cache = "null"' if x.startswith("cache = ") else x for x in text.splitlines()]
        config.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.map()
        self.assertEqual(list((self.root / "cache").glob("readings/*/*.json")), [])


if __name__ == "__main__":
    unittest.main()

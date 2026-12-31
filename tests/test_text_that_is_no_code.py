"""Comments, texts and formats are read as what they are, not as the code or the setting they look like."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.route_map.spring_settings import ends_private  # noqa: E402
from gungye_wiki.domain.route_map import MapConfig  # noqa: E402
from scripts.ddl import _make_readers, _names_tables  # noqa: E402
from scripts.map import make_readers  # noqa: E402

# Of each language: what only looks like a place to read, and one that is one, by the reader that counts it.
QUIET = {
    "a.py": '# requests.get("/z") cursor.execute("SELECT 1 FROM a")\n"""\n@app.get("/y")\nsession.query(Order)\n"""\n',
    "a.ts": '// axios.get("/x"); prisma.order.findMany(); @Get("/z")\nconst s = `axios.get("/x")`;\n',
    "A.java": '// restTemplate.getForObject("/y", String.class)\nclass A { String s = "restTemplate.getForObject("; }\n',
    "routes/api.php": '<?php\n// Route::get("/x", [A::class, "b"]);\n# Http::get("/y")\n/* DB::table("a")->get(); */\n',
}
SAID = {
    "ts-calls": ("a.ts", 'import axios from "axios";\naxios.get("/x");\n'),
    "laravel-routes": ("routes/api.php", '<?php\nRoute::get("/x", [A::class, "b"]);\n'),
    "fastapi-routes": ("a.py", 'from fastapi import FastAPI\napp = FastAPI()\n@app.get("/y")\ndef y(): ...\n'),
    "spring-clients": ("A.java", 'class A { void f() { restTemplate.getForObject("/y", String.class); } }\n'),
    "php-clients": ("routes/api.php", '<?php\nHttp::get("/y");\n'),
    "python-clients": ("a.py", 'import requests\nrequests.get("/z")\n'),
    "php-tables": ("routes/api.php", '<?php\nDB::table("a")->get();\n'),
    "python-tables": ("a.py", "session.query(Order)\n"),
    "ts-tables": ("a.ts", "prisma.order.findMany();\n"),
}


class NoCodeTest(unittest.TestCase):
    def test_a_place_in_a_comment_or_a_text_is_not_counted(self) -> None:
        readers = {r.name: r for r in (*make_readers(), *_make_readers()[1])}
        for name, (file, source) in SAID.items():
            with self.subTest(name):
                self.assertGreater(readers[name].count_sites({file: source}), 0)
                self.assertEqual(readers[name].count_sites({file: QUIET[file]}), 0)

    def test_only_code_starts_the_reading_of_tables(self) -> None:
        for file, source, wanted in (
            ("A.java", '// @Entity @Table(name = "a")\nclass A {}', False),
            ("A.java", '@Entity @Table(name = "a") class A {}', True),
            ("A.java", '@Entity @Table(name = "a") class A {', True),  # damaged: the reader names it
            ("a.ts", "// import x from 'mongoose'", False),
            ("a.ts", "import 'mongoose';", True),
            ("a.ts", "import m frm 'mongoose';", True),
        ):
            with self.subTest(source):
                self.assertEqual(_names_tables({file: source}), wanted)

    def test_fastapi_imported_beside_another_module(self) -> None:
        reader = next(r for r in make_readers() if r.name == "fastapi-routes")
        found = reader.read("s", {"a.py": 'import os, fastapi\napp = fastapi.FastAPI()\n@app.get("/x")\ndef x(): ...\n'}, MapConfig())
        self.assertEqual([r.path for r in found.routes], [("x",)])

    def test_an_attribute_in_a_format_text_is_no_path(self) -> None:
        reader = next(r for r in make_readers() if r.name == "python-clients")
        found = reader.read("s", {"a.py": 'import requests\nrequests.get("/orders/{o.id}".format(o=o))\n'}, MapConfig())
        self.assertEqual([(g.reason, g.path) for g in found.gaps], [("non_literal_path", "")])

    def test_a_key_that_signs_is_private_for_queues_too(self) -> None:
        self.assertTrue(all(map(ends_private, ("queueauthkey", "jwtsigningkey", "encryptionkey2", "apikey"))))
        self.assertFalse(any(map(ends_private, ("queuename", "monkey", "keyspace"))))

    def test_a_table_of_a_down_part_is_not_missed(self) -> None:
        found = _make_readers()[0].read("s", "a.sql", "-- +goose Up\nCREATE TABLE a (b int);\n-- +goose Down\nCREATE TABLE z (b int);", "")
        self.assertEqual(found.create_tables_in_text, 1)


if __name__ == "__main__":
    unittest.main()

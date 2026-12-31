"""A command that reads one file for long names it before it is done, and a file that is given up is named too."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters import slow_files
from gungye_wiki.application import cut_files
from gungye_wiki.domain import now_reading
from gungye_wiki.domain.now_reading import one_by_one, unwatch, watch
from gungye_wiki.domain.route_map import MapConfig
from scripts import add_source, extract, fetch, ingest, init, update
from scripts import map as map_command
from tests import in_program, tell_where
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]


def time_is_up() -> None:
    """What the clock does after `AFTER` seconds, at a moment that the test chooses."""
    watcher = now_reading._watchers[0]
    assert isinstance(watcher, slow_files.SlowFiles)
    watcher.tell()


class SlowFilesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(self.top / "c"), GUNGYE_WIKI_CACHE_DIR=str(self.top / "k")))

    def kb(self, pack: str, kind: str, files: dict[str, str]) -> None:
        for name, text in files.items():
            (self.top / "shop" / name).parent.mkdir(parents=True, exist_ok=True)
            (self.top / "shop" / name).write_text(text, encoding="utf-8")
        if kind == "code":
            for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-qm", "one")):
                subprocess.run(
                    ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=self.top / "shop", check=True)
        for command, *args in ((init, "--pack", str(ROOT / "packs" / pack)), (add_source, "shop", str(self.top / "shop"), "--kind", kind), (fetch,)):
            self.assertEqual(self.said(command, *args)[0], 0)

    def said(self, command, *args: str) -> tuple[int, str]:
        done = run(command, *args, "--kb", str(self.top / "kb"))
        return done[0], "".join(map(str, done[1:]))

    def test_ingest_and_update_name_the_file_before_it_is_read(self) -> None:
        self.kb("policy-docs", "doc", {"a.md": "# A\n\nThe court has trees.\n", "slow.md": "# S\n\nThe lamp shines.\n"})
        split, ended = cut_files.chunk_markdown_sections, []

        def slowly(source: str, name: str, text: str):
            if name == "slow.md":
                time_is_up()
                print("the file is done", file=sys.stderr)
                ended.append(name)
            return split(source, name, text)

        for command in (ingest, update):
            with self.subTest(command.__name__):
                name = command.__name__.rpartition(".")[2]
                with mock.patch.object(slow_files, "AFTER", 3600), mock.patch.object(cut_files, "chunk_markdown_sections", slowly):
                    out = self.said(command)[1]
                self.assertLess(out.index(f"note {name}: still reading shop:slow.md"), out.index("the file is done"), out)
                self.assertRegex(out, rf"note {name}: shop:slow\.md took \d+ s")
                self.assertNotIn("a.md", "".join(line for line in out.splitlines() if "reading" in line))
                self.assertNotIn("reading", self.said(command)[1])
        self.assertTrue(ended)

    def test_the_map_and_extract_name_it_too(self) -> None:
        self.kb("code-repo", "code", {"src/Slow.java": "class Slow { int fee() { return 1; } }\n", "tool.py": "def fee():\n    return 1\n"})
        from gungye_wiki.adapters.analyzer import python_ast
        from gungye_wiki.adapters.call_graph import reader

        parse, facts = reader.parse_code, python_ast._Source.facts

        def slow_parse(name: str, *rest):
            time_is_up()
            return parse(name, *rest)

        def slow_facts(self, path: str):
            time_is_up()
            return facts(self, path)

        with mock.patch.object(slow_files, "AFTER", 3600), mock.patch.object(reader, "parse_code", slow_parse), \
                mock.patch.object(python_ast._Source, "facts", slow_facts):
            self.assertIn("note extract: still reading shop:tool.py", self.said(extract)[1])
            self.assertIn("note map: still reading src/Slow.java", self.said(map_command, "--servers", "off")[1])

    def test_the_clock_speaks_where_there_is_no_signal(self) -> None:
        spoke = threading.Event()
        watcher = slow_files.SlowFiles("ingest")
        watcher.by_signal = False
        with mock.patch.object(slow_files, "AFTER", 0.01), mock.patch.object(watcher, "say", lambda text: spoke.set()):
            watcher.begins("docs:a.md")
            self.addCleanup(watcher.stop)
            self.assertTrue(spoke.wait())  # it ends as soon as the clock has spoken

    @unittest.skipUnless(hasattr(slow_files.signal, "setitimer"), "no signal tells the time on Windows")
    def test_it_speaks_while_one_expression_runs(self) -> None:
        """The expression never ends: only what speaks while it runs can end it."""
        class Spoke(BaseException):
            pass

        class Told(io.StringIO):
            def write(self, text: str) -> int:
                written = super().write(text)
                if "still reading docs:a.md" in self.getvalue():
                    raise Spoke
                return written

        with redirect_stderr(Told()), mock.patch.object(slow_files, "AFTER", 0.1), self.assertRaises(Spoke):
            with slow_files.telling_slow_files("ingest"):
                for _ in one_by_one(["a.md"], "docs"):
                    re.search(r"(a+)+$", "a" * 64 + "b")

    def test_every_reader_of_the_map_says_which_file_it_reads(self) -> None:
        class Names:
            def __init__(self) -> None:
                self.read: list[str] = []

            def begins(self, name: str) -> None:
                self.read.append(name)

            def ends(self) -> None:
                pass

        files = {
            "a.py": "from fastapi import FastAPI\napp = FastAPI()\nimport requests\nrequests.get('/x')\n",
            "a.ts": "import { Controller } from '@nestjs/common';\nimport { useNavigation } from '@react-navigation/native';\nimport express from 'express';\nconst app = express();\nfetch('/x');\n",
            "a.java": "@RestController class A { RestTemplate t; }\n", "routes/a.php": "<?php Route::get('x', 'X@y'); Http::get('/x');\n",
            "a.html": '<form action="/x" method="post"></form>\n',
        }
        for reader in map_command.make_readers():
            mine = {name: text for name, text in files.items() if reader.language(name)}
            names = Names()
            self.assertTrue(mine and watch(names), reader.name)
            try:
                reader.read("api", mine, MapConfig())
            finally:
                unwatch()
            self.assertEqual(set(names.read), set(mine), reader.name)

    def test_nothing_is_said_or_left_when_files_are_read_quickly(self) -> None:
        told, before = io.StringIO(), threading.active_count()
        with redirect_stderr(told), mock.patch.object(slow_files, "AFTER", 1.0), slow_files.telling_slow_files("ingest"):
            for _ in one_by_one([("a.md", 1), ("b.md", 2)]):
                pass
            for _ in one_by_one(["c.md", "d.md"]):
                break
            time.sleep(1.2)
        self.assertEqual((told.getvalue(), threading.active_count()), ("", before))

    def test_where_a_long_test_stands_is_read_by_python_itself(self) -> None:
        """`faulthandler` reads the frames of a running thread without waiting for it, and has ended whole test runs."""
        class Told(io.StringIO):
            def flush(self) -> None:
                if self.getvalue().count("still running") >= 3:
                    stop.set()

        stop, told = threading.Event(), Told()
        teller = threading.Thread(target=tell_where, args=(told, 0.001, stop))
        teller.start()
        while not stop.is_set():
            json.loads(json.dumps(list(range(50))))
        teller.join()
        self.assertIn("test_where_a_long_test_stands_is_read_by_python_itself", told.getvalue())
        with mock.patch.dict(os.environ, {"GUNGYE_WIKI_TESTS_OWN_PROCESS": "0"}):
            self.assertFalse(in_program.needs_own_process("query"), "the thread that tells must not send each command to a process of its own")

    def test_a_file_with_too_many_names_within_names_is_named(self) -> None:
        self.kb("code-repo", "code", {
            "src/Deep.java": "class A{/*}*/\n" * 3000 + "}\n" * 3000, "src/deep.php": "<?php " + "function a(){#}\n" * 3000 + "}\n" * 3000,
            "src/Good.java": "class Good { int fee() { return 1; } }\n",
        })
        with (self.top / "kb/kb.toml").open("a", encoding="utf-8") as settings:
            settings.write('\n[fallback_ok]\nshop = "a test without a language server"\n')
        out = self.said(update)[1]
        for name in ("src/Deep.java", "src/deep.php"):
            self.assertIn(f"not read shop:{name}: nested too deeply", out)
        self.assertIn("coverage calls=partial", self.said(map_command, "--status")[1])
        self.assertIn("parse-error", self.said(map_command, "--gaps")[1])

    def test_a_file_taken_for_a_generated_one_is_named(self) -> None:
        good = {"src/Good.java": "class Good { int fee() { return 1; } }\n"}
        self.kb("code-repo", "code", {**good, "src/Long.java": "class Long { int[] all = {" + "1," * 3000 + "}; }\n"})
        with (self.top / "kb/kb.toml").open("a", encoding="utf-8") as settings:
            settings.write('\n[fallback_ok]\nshop = "a test without a language server"\n')
        code, out = self.said(update)
        self.assertEqual(code, 0, out)
        self.assertIn("not read shop:src/Long.java: taken for a generated file: a line over 5,000 characters", out)
        self.assertNotIn("Good.java:", out)
        self.assertIn("coverage calls=partial", self.said(map_command, "--status")[1])
        self.assertIn("src/Long.java", self.said(map_command, "--gaps")[1])

    def test_nothing_is_named_when_all_files_are_read(self) -> None:
        self.kb("code-repo", "code", {"src/Good.java": "class Good { int fee() { return 1; } }\n"})
        with (self.top / "kb/kb.toml").open("a", encoding="utf-8") as settings:
            settings.write('\n[fallback_ok]\nshop = "a test without a language server"\n')
        self.assertNotIn("not read shop", self.said(update)[1])
        self.assertNotIn("parse-error", self.said(map_command, "--status")[1])


if __name__ == "__main__":
    unittest.main()

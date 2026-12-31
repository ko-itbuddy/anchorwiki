"""A file that a language server cannot take is left out and named; the rest of the source is read."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters import slow_files
from gungye_wiki.adapters.cache.reading_cache import FolderReadings
from gungye_wiki.adapters.lsp import pool
from gungye_wiki.adapters.lsp.catalog import Ready
from gungye_wiki.adapters.lsp.patience import Watch
from gungye_wiki.adapters.lsp.refused_files import NotFound, find_refused
from gungye_wiki.application.map_uc import _without_refused
from gungye_wiki.ports.lsp import ServerFailed
from scripts import add_source, init, update
from scripts import map as map_command
from tests.test_lsp import NEEDS_TS
from tests.test_peers import run

SERVER = r'''
import json, os, pathlib, sys, urllib.parse, urllib.request
opened = {}
def read():
    size = 0
    while (line := sys.stdin.buffer.readline()) not in (b"\r\n", b""):
        if line.lower().startswith(b"content-length"): size = int(line.split(b":")[1])
    if not size: sys.exit(0)
    return json.loads(sys.stdin.buffer.read(size))
def write(data):
    body = json.dumps({"jsonrpc": "2.0", **data}).encode()
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(body) + body); sys.stdout.buffer.flush()
def path(uri): return pathlib.Path(urllib.request.url2pathname(urllib.parse.urlsplit(uri).path))
while True:
    m = read(); method = m.get("method")
    if method == "initialize": write({"id": m["id"], "result": {"capabilities": {"definitionProvider": True}}})
    elif method == "textDocument/didOpen": opened[m["params"]["textDocument"]["uri"]] = m["params"]["textDocument"]["text"]
    elif method == "textDocument/definition":
        uri = m["params"]["textDocument"]["uri"]; asked = path(uri); top = asked.parent
        while not (top / "gungye-wiki-canary").is_dir(): top = top.parent
        everything = "".join(p.read_text() for p in top.rglob("*.py"))
        if "SPOILS" in everything: write({"id": m["id"], "error": {"code": 1, "message": "a line of code"}}); continue
        if "KILLS ALL" in everything or "KILLS" in opened[uri]: sys.exit(3)
        if "SILENCES" in opened[uri]: write({"method": "gungye-wiki/silent"}); continue
        if "UNHEARD" in opened[uri]: write({"id": m["id"], "error": {"code": -32601, "message": "?"}}); continue
        if "ONCE" in opened[uri] and not os.path.exists(sys.argv[1]): open(sys.argv[1], "w").close(); sys.exit(3)
        target = top / "gungye-wiki-canary" / "gungye_wiki_canary_a.py"
        zero = {"line": 0, "character": 0}
        write({"id": m["id"], "result": [{"uri": target.as_uri(), "range": {"start": zero, "end": zero}}] if asked.parent == target.parent else []})
    elif method == "shutdown": write({"id": m["id"], "result": None})
    elif method == "exit": sys.exit(0)
'''


class FindRefusedTest(unittest.TestCase):
    def look(self, files: list[str], bad, **how) -> tuple[dict[str, str], int]:
        tries = []

        def why(names) -> str:
            tries.append(names)
            return "no" if bad(set(names)) else ""

        return find_refused(files, why, **how), len(tries)

    def test_each_of_them_is_found_with_few_servers(self) -> None:
        files = [f"src/f{i}.ts" for i in range(1000)]
        for wanted in ({files[0]}, {files[-1]}, {files[3], files[4], files[700]}):
            found, tries = self.look(files, wanted.__and__)
            self.assertEqual(found, dict.fromkeys(wanted, "no"))
            self.assertLess(tries, 25 * len(wanted))

    def test_a_template_is_found_through_its_component(self) -> None:
        files = [f"src/{n}.component.{end}" for n in "abcdef" for end in ("ts", "html")]
        pair = {"src/d.component.ts", "src/d.component.html"}
        self.assertEqual(self.look(files, pair.issubset)[0], {"src/d.component.html": "no"})
        self.assertEqual(self.look(files, {"src/d.component.ts"}.issubset)[0], {"src/d.component.ts": "no"})

    def test_no_file_is_blamed_for_the_server_itself_or_without_proof(self) -> None:
        for bad, how in ((lambda names: True, {}), ({"a.ts", "z.ts"}.issubset, {}), ({"a.ts"}.issubset, {"most": -1.0})):
            with self.assertRaises(NotFound):
                self.look(["a.ts", "b.ts", "y.ts", "z.ts"], bad, **how)
        self.assertEqual(self.look(["a.ts"], lambda names: False)[0], {})


class LeftOutTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        (self.top / "server.py").write_text(SERVER, encoding="utf-8")
        self.enterContext(mock.patch.object(pool, "find", lambda server, installed: Ready(
            server, (sys.executable, str(self.top / "server.py"), str(self.top / "seen")), server.version, "")))
        real_look = Watch.look

        def look_or_silenced(watch: Watch, seen: int = 0) -> None:
            real_look(watch, seen)
            if any(("gungye-wiki/silent", None) in getattr(s, "notes", ()) for s in watch._servers):
                watch._moved -= watch._patience.quiet + 1.0
                real_look(watch, seen)

        self.enterContext(mock.patch.object(Watch, "look", look_or_silenced))
        self.servers = pool.LocalServers()
        self.addCleanup(self.servers.close)
        self.readings = 0

    def read(self, files: dict[str, str]) -> tuple[list[str], dict[str, str]]:
        """Every file is asked about, as a reader does it; without a server nothing is found."""
        def ask(some: dict[str, str]) -> list[str]:
            self.readings += 1
            server = self.servers.open("shop", "python", some)
            if server is None:
                return []
            try:
                for name in some:
                    server.definition(name, 0, 0)
                return list(some)
            except ServerFailed:
                return []
            finally:
                self.servers.done(server)

        return _without_refused(self.servers, "shop", files, ask)

    def test_the_rest_is_read(self) -> None:
        good = {f"good{i}.py": "x = 1\n" for i in range(5)}
        for word, why in (("SPOILS", "refused with code 1"), ("KILLS ALL", ""), ("KILLS", ""), ("SILENCES", "no answer")):
            with self.subTest(word):
                self.servers = pool.LocalServers()
                self.addCleanup(self.servers.close)
                found, gone = self.read({**good, "bad.py": f"# {word}\n"})
                self.assertEqual((sorted(found), list(gone)), (sorted(good), ["bad.py"]))
                self.assertIn("parse_error: the python language server cannot take it", gone["bad.py"])
                self.assertIn(why, gone["bad.py"])
                self.assertNotIn("a line of code", gone["bad.py"])
                self.assertEqual({use.state for use in self.servers.uses()}, {"used"})

    def test_a_failure_that_is_not_of_one_file_stops_as_a_failure(self) -> None:
        for word in ("UNHEARD", "ONCE"):
            with self.subTest(word):
                self.servers, self.readings = pool.LocalServers(), 0
                self.addCleanup(self.servers.close)
                self.assertEqual(self.read({"a.py": "x = 1\n", "bad.py": f"# {word}\n"}), ([], {}))
                self.assertEqual((self.readings, [use.state for use in self.servers.uses()]), (1, ["failed"]))

    def test_after_three_files_the_server_is_given_up(self) -> None:
        found, gone = self.read({f"bad{i}.py": "# KILLS\n" for i in range(5)})
        self.assertEqual((found, len(gone), self.readings), ([], 3, 4))
        self.assertEqual(self.servers.uses()[-1].state, "failed")

    def test_a_missing_server_is_not_looked_into(self) -> None:
        def missing(server, installed):
            raise ServerFailed("not installed")

        with mock.patch.object(pool, "find", missing), mock.patch.object(pool, "find_refused") as search:
            self.assertEqual(self.read({"a.py": "x = 1\n"}), ([], {}))
        search.assert_not_called()
        self.assertEqual([use.state for use in self.servers.uses()], ["missing"])

    def next_run(self, files: dict[str, str], program: str = "p", **how) -> tuple[dict[str, str], int]:
        """What is left out by a new process, and how often it had to search."""
        self.servers = pool.LocalServers(
            store=FolderReadings(self.top / "k/readings", self.top, program), **how)
        self.addCleanup(self.servers.close)
        with mock.patch.object(pool, "find_refused", wraps=pool.find_refused) as search:
            found, gone = self.read(files)
        self.assertEqual(sorted([*found, *gone]), sorted(files))
        return gone, search.call_count

    def test_what_a_server_refuses_by_itself_is_searched_for_once(self) -> None:
        good, bad = {"a.py": "x = 1\n", "b.py": "y = 2\n"}, {"bad.py": "# SPOILS\n"}
        first = self.next_run({**good, **bad})
        self.assertEqual((list(first[0]), first[1]), (["bad.py"], 1))
        self.assertEqual(self.next_run({**good, **bad}), (first[0], 0))  # the same words, no search
        self.assertEqual(self.next_run({**good, "a.py": "x = 3\n", **bad}), (first[0], 0))
        self.assertEqual(self.next_run({**good, "bad.py": "z = 1\n"}), ({}, 0))  # repaired
        self.assertEqual(self.next_run({**good, "bad.py": "# SPOILS more\n"})[1], 1)
        self.assertEqual(self.next_run({**good, "bad.py": "# SPOILS more\n", "new.py": "# SPOILS too\n"})[1], 1)
        self.assertEqual(self.next_run({**good, "bad.py": "# SPOILS more\n", "new.py": "# SPOILS too\n"})[1], 0)
        self.assertEqual(self.next_run({**good, "bad.py": "# SPOILS more\n"}, fresh=True)[1], 1)

    def test_another_server_another_program_or_no_cache_searches_again(self) -> None:
        files = {"a.py": "x = 1\n", "bad.py": "# SPOILS\n"}
        first = self.next_run(files)
        with mock.patch.object(pool, "find", lambda server, installed: Ready(
                server, (sys.executable, str(self.top / "server.py"), str(self.top / "seen")), "another", "")):
            self.assertEqual(self.next_run(files), first)
        self.assertEqual(self.next_run(files, program="another"), first)
        shutil.rmtree(self.top / "k")
        self.assertEqual(self.next_run(files), first)

    def test_only_a_refusal_of_the_file_alone_is_kept(self) -> None:
        for word in ("KILLS ALL", "KILLS", "SILENCES"):  # may come from a busy computer
            with self.subTest(word):
                files = {"a.py": "x = 1\n", "bad.py": f"# {word}\n"}
                first = self.next_run(files)
                self.assertEqual(list(first[0]), ["bad.py"])
                self.assertEqual(self.next_run(files), first)
        files = {"a.py": "x = 1\n", "pair.py": "y = 1\n"}  # refused only beside a.py: alone the server answers
        for _ in range(2):
            with mock.patch.object(pool, "_ask_the_known", side_effect=[ServerFailed("refused with code 1")] + [None] * 9), \
                    mock.patch.object(pool.LocalServers, "_try", return_value=""), \
                    mock.patch.object(pool, "find_refused", return_value={"pair.py": "refused with code 1"}) as search:
                servers = pool.LocalServers(store=FolderReadings(self.top / "k/readings", self.top, "p"))
                self.addCleanup(servers.close)
                self.assertIsNone(servers.open("shop", "python", files))
                self.assertEqual((list(servers.left_out("shop")), search.call_count), (["pair.py"], 1))

    def test_a_long_search_says_what_it_does(self) -> None:
        with mock.patch.object(slow_files.SlowFiles, "begins", autospec=True) as begins, slow_files.telling_slow_files("map"):
            self.read({"a.py": "x = 1\n", "bad.py": "# SPOILS\n"})
        self.assertIn("parts of shop (looking for files that the python language server cannot take)", [call.args[1] for call in begins.call_args_list])

    def test_update_names_the_file_and_keeps_what_was_stored_of_it(self) -> None:
        shop, kb = self.top / "shop", ("--kb", str(self.top / "kb"))
        shop.mkdir()

        def commit(**files: str) -> None:
            for name, text in files.items():
                (shop / f"{name}.py").write_text(text, encoding="utf-8")
            for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-qm", "one")):
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=shop, check=True)

        def stored() -> set[str]:
            text = "".join(p.read_text(encoding="utf-8") for p in (self.top / "kb").rglob("*.sql"))
            return {name for name in ("pay", "fee", "tax") if f".py::{name}" in text}

        def said(command, *args: str) -> tuple[int, str]:
            done = run(command, *args, *kb)
            return done[0], "".join(map(str, done[1:]))

        two = "def pay():\n    return 1\n\n\ndef {}():\n    return pay()\n"
        commit(good=two.format("fee"), bad=two.format("tax"))
        with mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(self.top / "c"), GUNGYE_WIKI_CACHE_DIR=str(self.top / "k")):
            said(init, "--pack", str(Path(__file__).resolve().parents[1] / "packs/code-repo"))
            said(add_source, "shop", str(shop), "--kind", "code")
            for command in (update, map_command):  # update.py goes on with a map that is there
                code, out = said(command)
                self.assertEqual(code, 0, out)
            self.assertIn("coverage calls=full", said(map_command, "--status")[1])
            commit(bad=two.format("tax") + "# SPOILS\n", good=two.format("fee") + "# more\n")
            code, out = said(update)
            self.assertEqual(code, 0, out)
            self.assertIn("not read shop:bad.py: the python language server cannot take it", out)
            self.assertIn("files_failed_to_parse=1", out)
            self.assertIn("coverage calls=partial", said(map_command, "--status")[1])
            self.assertEqual(stored(), {"pay", "fee", "tax"})


@NEEDS_TS
class RealServerTest(unittest.TestCase):
    def test_a_deep_file_does_not_stop_the_typescript_server(self) -> None:
        servers = pool.LocalServers()
        self.addCleanup(servers.close)
        good = {"a.ts": "export function pay() {}\n", "b.ts": "import { pay } from './a'\npay()\n"}

        def ask(files: dict[str, str]) -> list[str]:
            server = servers.open("shop", "typescript", files)
            if server is None:
                return []
            found = [place.file for place in server.definition("b.ts", 1, 0)]
            servers.done(server)
            return found

        found, gone = _without_refused(servers, "shop", {**good, "deep.ts": "function a(){\n" * 3000 + "}\n" * 3000}, ask)
        self.assertEqual((found, list(gone)), (["a.ts"], ["deep.ts"]))


if __name__ == "__main__":
    unittest.main()

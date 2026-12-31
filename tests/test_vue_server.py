"""A .vue file asked of the TypeScript server: what a template leads to, and what is said without the plugin.

The tests with a real server are skipped where the server or the pinned Vue plugin is not installed.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.call_graph.reader import TsFunctionCallReader  # noqa: E402
from gungye_wiki.adapters.lsp.catalog import Pinned, find, load_catalog  # noqa: E402
from gungye_wiki.adapters.lsp.installer import RECEIPT, Installer  # noqa: E402
from gungye_wiki.adapters.lsp.patience import Patience  # noqa: E402
from gungye_wiki.adapters.lsp.pool import LocalServers  # noqa: E402
from gungye_wiki.adapters.lsp.workspace import _named_imports, read_jsonc  # noqa: E402
from gungye_wiki.adapters.route_map.ts_calls import script_of  # noqa: E402
from gungye_wiki.ports.lsp import ServerFailed  # noqa: E402

HAS_PARSERS = all(importlib.util.find_spec(m) for m in ("tree_sitter", "tree_sitter_html", "tree_sitter_typescript"))


def _real() -> bool:
    try:
        server = load_catalog()["typescript"]
        find(server, Installer().home(server))
    except ServerFailed:
        return False
    return HAS_PARSERS and bool(LocalServers()._vue_plugin()[0])


class NoPlugin(Installer):
    """The installed servers, without the one that brings the plugin."""

    def home(self, server: Pinned) -> Path | None:
        return None if server.name == "vue" else super().home(server)


FILES = {
    "api.ts": "export function load(): any[] { return []; }\nexport default { send() {} };\n",
    "Card.vue": '<script setup lang="ts">\ndefineProps<{ title: string }>();\n</script>\n<template>{{ title }}</template>\n',
    "box/TheBox.vue": "<template><div /></template>\n<script>\nexport default { methods: { grow() {} } };\n</script>\n",
    "a.vue": '<script setup>\nimport * as api from "./api";\nimport net from "./api";\nimport Card from "./Card.vue";\n'
             'import TheBox from "./box/TheBox.vue";\n</script>\n<template>\n  é <b @click="api.load()" />\n'
             '  <b @x="net.send()" />\n  <Card title="x" /><card />\n  <the-box /><router-view />\n</template>\n',
    "o.vue": '<template><TheBox @x="go" /></template>\n<script>\nimport TheBox from "./box/TheBox.vue";\n'
             "export default { components: { TheBox }, methods: { go() {} } };\n</script>\n",
}


def read(servers: LocalServers) -> dict[str, list[tuple[int, str, str, tuple[str, str] | None]]]:
    facts = TsFunctionCallReader(servers).read("s", FILES)
    assert not [f for f in facts if f.error or f.unaccounted], facts
    return {f.path: [(r.line, r.rel, r.name, r.target) for r in f.refs] for f in facts if f.path.endswith(".vue")}


@unittest.skipUnless(_real(), "TypeScript language server, the Vue plugin or parsers missing")
class VueByServerTest(unittest.TestCase):
    def test_a_template_leads_to_the_definitions(self) -> None:
        servers = LocalServers()
        self.addCleanup(servers.close)
        found = read(servers)
        card, box = ("Card.vue", ""), ("box/TheBox.vue", "")
        self.assertEqual(found["a.vue"], [
            (8, "calls", "load", ("api.ts", "load")), (9, "calls", "send", ("api.ts", "send")),
            (10, "uses_component", "Card", card), (10, "uses_component", "card", card),
            (11, "uses_component", "the-box", box)])
        self.assertEqual(found["o.vue"], [(1, "calls", "go", ("o.vue", "methods.go")), (1, "uses_component", "TheBox", box)])
        (use,) = servers.uses()
        self.assertEqual((use.state, use.reason), ("used", ""))

    def test_a_prop_leads_to_its_declaration(self) -> None:
        servers = LocalServers()
        self.addCleanup(servers.close)
        session = servers.open("s", "typescript", FILES)
        assert session is not None
        for file, row, column in (("a.vue", 9, 8), ("Card.vue", 3, 13)):  # `<Card title=..>` and `{{ title }}`
            (place,) = session.definition(file, row, column)
            self.assertEqual((place.file, place.row), ("Card.vue", 1), file)

    def test_without_the_plugin_the_scripts_are_read_and_that_is_said(self) -> None:
        servers = LocalServers(installer=NoPlugin())
        self.addCleanup(servers.close)
        found = read(servers)
        self.assertEqual([r for r in found["a.vue"] if r[1] == "uses_component"], [])
        (use,) = servers.uses()
        self.assertEqual(use.state, "used")
        self.assertIn("templates of .vue files were read by the parser alone", use.reason)
        self.assertIn("gye install vue --yes", use.reason)


# A server that answers the questions with a known answer: `late` waits first, `loading` has nothing yet,
# `deaf` knows nothing of .vue files, as a server does when its plugin did not load.
FAKE = r'''
import json, os, sys, time
mode = sys.argv[1]
def read():
    size = 0
    while (line := sys.stdin.buffer.readline()) not in (b"\r\n", b""):
        if line.lower().startswith(b"content-length"): size = int(line.split(b":")[1])
    if not size: sys.exit(0)
    return json.loads(sys.stdin.buffer.read(size))
def write(data):
    body = json.dumps(data).encode()
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    sys.stdout.buffer.flush()
first = True
while True:
    m = read(); method = m.get("method")
    if method == "textDocument/definition":
        uri = m["params"]["textDocument"]["uri"]
        row = m["params"]["position"]["line"]
        base = uri.rsplit("/gungye-wiki-canary/", 1)[0]
        if mode == "late" and first: time.sleep(1.5)
        first = False
        target = base + ("/gungye-wiki-stubs/libraries.d.ts" if uri.endswith("b.ts") and row == 3 else "/gungye-wiki-canary/a.ts")
        nothing = mode == "loading" or mode == "deaf" and uri.endswith(".vue")
        start = {"line": 0, "character": 0}
        write({"id": m["id"], "result": [] if nothing else [{"uri": target, "range": {"start": start, "end": start}}]})
    elif method == "exit": sys.exit(0)
    elif "id" in m: write({"id": m["id"], "result": {}})
'''


class FakeServerTest(unittest.TestCase):
    def servers(self, mode: str) -> LocalServers:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        (root / "fake.py").write_text(FAKE, encoding="utf-8")
        vue = root / "share" / "servers" / "vue" / "1.0"
        (vue / "node_modules" / "@vue" / "typescript-plugin").mkdir(parents=True)
        (vue / "node_modules" / "@vue" / "typescript-plugin" / "package.json").write_text("{}", encoding="utf-8")
        (vue / RECEIPT).write_text(json.dumps({"name": "vue", "version": "1.0", "sha256": "0" * 64}), encoding="utf-8")

        def pinned(name: str, **more: object) -> Pinned:
            return Pinned(name, name, ("typescript",), "1.0", "MIT", "https://example.com/x", "file", "0" * 64, 1, ("x",), **more)

        catalog = {"typescript": pinned("fake", on_path=(sys.executable, str(root / "fake.py"), mode)), "vue": pinned("vue")}
        servers = LocalServers(catalog, Installer(share=root / "share"), Patience(quiet=20.0))
        self.addCleanup(servers.close)
        return servers

    def test_a_server_that_answers_late_is_waited_for(self) -> None:
        servers = self.servers("late")
        session = servers.open("s", "typescript", {"a.vue": "<template />\n"})
        assert session is not None
        self.assertTrue(session.templates)
        servers.done(session)
        (use,) = servers.uses()
        self.assertEqual((use.state, use.reason), ("used", ""))

    def test_one_that_has_nothing_yet_is_not_believed(self) -> None:
        servers = self.servers("loading")
        self.assertIsNone(servers.open("s", "typescript", {"a.ts": ""}))
        (use,) = servers.uses()
        self.assertEqual(use.state, "failed")

    def test_without_an_answer_in_a_vue_file_the_scripts_alone_are_given(self) -> None:
        servers = self.servers("deaf")
        session = servers.open("s", "typescript", {"a.vue": "<template />\n<script>\n</script>\n"})
        assert session is not None
        self.assertFalse(session.templates)
        self.assertIn("a.vue.js", session.space.files)
        servers.done(session)
        (use,) = servers.uses()
        self.assertEqual(use.state, "used")
        self.assertIn("with the Vue plugin the server failed", use.reason)


@unittest.skipUnless(HAS_PARSERS, "parsers missing")
class WhatStandsInStringsAndCommentsTest(unittest.TestCase):
    def test_a_script_block_in_a_comment_is_none(self) -> None:
        script, grammar = script_of('<!-- <script lang="ts"> no() </script> -->\n<script lang=ts>yes()</script>\n')
        self.assertEqual((script.split(), grammar), (["yes()"], "typescript"))

    def test_an_import_in_a_string_is_none(self) -> None:
        source = "const example = `import { No } from 'a'`; // import { Nor } from 'b'\nimport X, { Yes as Y } from 'c';\n"
        self.assertEqual(list(_named_imports(source)), [("c", "Yes")])

    def test_a_config_keeps_what_its_strings_say(self) -> None:
        text = '{/* a */ "a": "//x, }", "b": [1, 2,], // c\n "c": {"d": 1,},}'
        self.assertEqual(read_jsonc(text), {"a": "//x, }", "b": [1, 2], "c": {"d": 1}})
        with self.assertRaises(ValueError):
            read_jsonc("{'a': 1}")


if __name__ == "__main__":
    unittest.main()

"""Ask each server one question whose answer is known.

A server that starts but stays silent, or answers "nothing found", has failed: an empty
answer is only worth something from a server that has just answered this one.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from gungye_wiki.adapters.lsp.catalog import Ready
from gungye_wiki.adapters.lsp.launch import start
from gungye_wiki.adapters.lsp.patience import Patience
from gungye_wiki.ports.lsp import ServerFailed


@dataclass(frozen=True)
class Probe:
    language: str  # LSP language id
    files: dict[str, str]
    ask: str  # file with the use; the question is where `target` is defined
    word: str  # the use, unique in `ask`
    target: str  # file that must be in the answer


_TS_CONFIG = '{"compilerOptions": {"module": "esnext", "moduleResolution": "bundler"}}\n'
PROBES: dict[str, Probe] = {
    "typescript": Probe(
        "typescript",
        {"tsconfig.json": _TS_CONFIG, "a.ts": "export function target() { return 1; }\n",
         "b.ts": "import { target } from './a';\nexport const used = target ();\n"},
        "b.ts", "target ()", "a.ts"),
    "java": Probe(
        "java",
        {"src/p/A.java": "package p;\npublic class A { public static int target() { return 1; } }\n",
         "src/p/B.java": "package p;\npublic class B { int used = A.target (); }\n",
         ".project": "<projectDescription><name>probe</name><buildSpec/><natures>"
                     "<nature>org.eclipse.jdt.core.javanature</nature></natures></projectDescription>\n",
         ".classpath": '<classpath><classpathentry kind="src" path="src"/><classpathentry kind="con" '
                       'path="org.eclipse.jdt.launching.JRE_CONTAINER"/>'
                       '<classpathentry kind="output" path="bin"/></classpath>\n'},
        "src/p/B.java", "target ()", "src/p/A.java"),
    "php": Probe(
        "php",
        {"A.php": "<?php\nnamespace P;\nclass A { public static function target() { return 1; } }\n",
         "B.php": "<?php\nnamespace P;\n$used = A::target ();\n"},
        "B.php", "target ()", "A.php"),
    "python": Probe(
        "python",
        {"a.py": "def target():\n    return 1\n", "b.py": "from a import target\n\nused = target ()\n"},
        "b.py", "target ()", "a.py"),
    "luau": Probe(
        "luau",
        {"a.luau": "local M = {}\nfunction M.target() return 1 end\nreturn M\n",
         "b.luau": 'local M = require("./a")\nreturn M.target()\n'},
        "b.luau", "target()", "a.luau"),
}


def _answers(result: object) -> list[str]:
    items = result if isinstance(result, list) else [result] if result else []
    return [str(i.get("targetUri") or i.get("uri")) for i in items if isinstance(i, dict)]


def check(ready: Ready, folder: Path, patience: Patience = Patience()) -> tuple[bool, dict[str, object]]:
    """(a known question was answered, capabilities); ServerFailed when the answer was wrong or missing."""
    root, data = folder / "project", folder / "data"
    data.mkdir(parents=True)
    root.mkdir()
    probe = PROBES.get(ready.server.name)
    for name, content in (probe.files if probe else {}).items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="")
    client, can = start(ready, root, data, patience)
    try:
        if probe is None:
            return False, can
        for name, content in probe.files.items():
            if name.endswith((".ts", ".java", ".php", ".py")) or (probe.language == "luau" and name == probe.ask):
                client.notify("textDocument/didOpen", {"textDocument": {
                    "uri": (root / name).as_uri(), "languageId": probe.language, "version": 1, "text": content}})
        before = probe.files[probe.ask][: probe.files[probe.ask].index(probe.word)]
        position = {"line": before.count("\n"), "character": len(before) - before.rfind("\n") - 1}
        watch = client.watch("the known question got no answer")
        while True:  # some servers answer "nothing" until their index is ready
            found = _answers(client.request("textDocument/definition", {
                "textDocument": {"uri": (root / probe.ask).as_uri()}, "position": position}))
            if any(uri.endswith("/" + probe.target) for uri in found):
                return True, can
            if found:
                raise ServerFailed("the known question got a wrong answer")
            watch.look()
            time.sleep(max(0.2, watch.pause()))
    finally:
        client.close()

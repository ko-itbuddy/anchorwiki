"""Start the language server a source needs, once per run, and keep the account of what it did."""

from __future__ import annotations

import re
import shutil
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from kagkit.adapters.lsp.catalog import Pinned, Ready, find, load_catalog
from kagkit.adapters.lsp.client import LspClient
from kagkit.adapters.lsp.installer import Installer
from kagkit.adapters.lsp.launch import start
from kagkit.adapters.lsp.patience import Patience
from kagkit.adapters.lsp.spring import CANARY, SpringServer, bundles, libraries
from kagkit.adapters.lsp.workspace import STUB_DIR, Workspace
from kagkit.ports.lsp import FrameworkRoute, Place, ServerFailed, ServerUse

_SUFFIXES = {
    "typescript": (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"),
    "java": (".java",),
    "angular": (".ts", ".html"),
    "php": (".php",),
    "python": (".py",),
}
_IDS = {".tsx": "typescriptreact", ".jsx": "javascriptreact", ".js": "javascript", ".mjs": "javascript",
        ".cjs": "javascript", ".java": "java",
        ".html": "html", ".php": "php", ".py": "python"}
_CLASS_FILE = re.compile(r"jdt://contents/[^/]+/([\w.]+)/(\w+)\.(?:class|java)\b")
_SPRING = "org.springframework."
# One question with a known answer for each source, asked before any answer is believed.
_CANARY = {
    "typescript": (
        {"anchorwiki-canary/a.ts": "export function target() { return 1; }\n",
         "anchorwiki-canary/b.ts": "import axios from 'axios';\nimport { target } from './a';\n"
                                   "target();\naxios.get('/');\n"},
        "anchorwiki-canary/b.ts", ((2, 0, "anchorwiki-canary/a.ts"), (3, 6, STUB_DIR))),
    "java": (
        {"anchorwiki-canary/anchorwikicanary/A.java":
            "package anchorwikicanary;\nclass A { static int target() { return 1; } }\n",
         "anchorwiki-canary/anchorwikicanary/B.java":
            "package anchorwikicanary;\n@org.springframework.stereotype.Controller\n"
            "class B { int used = A.target();\n"
            f"@org.springframework.web.bind.annotation.GetMapping(\"{CANARY}\") void c() {{}} }}\n"},
        "anchorwiki-canary/anchorwikicanary/B.java",
        ((2, 23, "anchorwiki-canary/anchorwikicanary/A.java"), (1, 34, STUB_DIR))),
    "angular": (
        {"anchorwiki-canary/a.ts": "import { Component } from '@angular/core';\n@Component({ selector: 'anchorwiki-canary',"
                                   " templateUrl: './a.html' })\nexport class Canary { target() {} }\n",
         "anchorwiki-canary/a.html": "<b (click)=\"target()\"></b>\n"},
        "anchorwiki-canary/a.html", ((0, 12, "anchorwiki-canary/a.ts"),)),
    "php": (
        {"anchorwiki-canary/A.php": "<?php\nnamespace AnchorwikiCanary;\nclass A { static function target() {} }\n",
         "anchorwiki-canary/B.php": "<?php\nuse AnchorwikiCanary\\A;\nA::target();\n"},
        "anchorwiki-canary/B.php", ((2, 3, "anchorwiki-canary/A.php"),)),
    "python": (
        {"anchorwiki-canary/anchorwiki_canary_a.py": "def target():\n    pass\n",
         "anchorwiki-canary/b.py": "from anchorwiki_canary_a import target\ntarget()\n"},
        "anchorwiki-canary/b.py", ((1, 0, "anchorwiki-canary/anchorwiki_canary_a.py"),)),
}


class ServerSession:
    """One running server and the private copy of the files it reads."""

    def __init__(self, client: LspClient, space: Workspace, language: str) -> None:
        self.client, self.space, self.language = client, space, language
        self.routes: list[FrameworkRoute] | None = None
        self.asked = self.answered = 0
        self.failure = ""
        self._opened: set[str] = set()
        self._known: dict[tuple[str, str, int, int], list[Place]] = {}

    def definition(self, file: str, row: int, column: int) -> list[Place]:
        return self._ask("definition", file, row, column)

    def implementations(self, file: str, row: int, column: int) -> list[Place]:
        return self._ask("implementation", file, row, column)

    def framework_routes(self) -> list[FrameworkRoute] | None:
        return self.routes

    def _ask(self, question: str, file: str, row: int, column: int) -> list[Place]:
        key = (question, file, row, column)
        if key in self._known:
            return self._known[key]
        if self.failure:
            raise ServerFailed(self.failure)
        try:
            self._open(file)
            result = self.client.request(f"textDocument/{question}", {
                "textDocument": {"uri": self.space.uri(file)},
                "position": self.space.to_server(file, row, column),
            })
        except ServerFailed as error:
            self.failure = str(error)  # after one failure nothing of this server is believed
            raise
        self.asked += 1
        items = result if isinstance(result, list) else [result] if result else []
        places = [place for item in items if (place := self._place(item)) is not None]
        found = list(dict.fromkeys(places))
        self.answered += bool(found)
        self._known[key] = found
        return found

    def _open(self, file: str) -> None:
        if file in self._opened:
            return
        self._opened.add(file)
        if self.language == "angular" and file.endswith(".html"):
            # A template is known through its component.
            for name, source in self.space.files.items():
                if name.endswith(".ts") and file.rpartition("/")[2] in source:
                    self._open(name)
        text = self.space.files.get(file)
        if text is None:
            text = (self.space.root / file).read_text(encoding="utf-8")
        self.client.notify("textDocument/didOpen", {"textDocument": {
            "uri": self.space.uri(file), "version": 1, "text": text,
            "languageId": _IDS.get(Path(file).suffix, "typescript"),
        }})

    def _place(self, item: dict[str, Any]) -> Place | None:
        """None for a file that is not there: the TypeScript server names one for a broken import."""
        uri = item.get("targetUri") or item["uri"]
        if (compiled := _CLASS_FILE.match(uri)) is not None:
            return Place("", 0, 0, 0, f"{compiled.group(1)}.{compiled.group(2)}")
        name = self.space.name_of(uri)
        span = item.get("targetSelectionRange") or item["range"]
        if name is None:
            return Place("", 0, 0, 0)
        if not (self.space.root / name).is_file():
            return None
        row, column = self.space.from_server(name, span["start"])
        _, end = self.space.from_server(name, span["end"])
        if name.startswith(STUB_DIR + "/"):
            return Place("", row, column, end, self._library(name, row, column, end))
        return Place(name, row, column, end)

    def _library(self, name: str, row: int, column: int, end: int) -> str:
        """`module::Type.member` of a declaration in the supplied library stubs."""
        if name.endswith(".java"):
            return name[len(STUB_DIR) + 1:-len(".java")].replace("/", ".")
        lines = (self.space.root / name).read_text(encoding="utf-8").splitlines()
        word = lines[row].encode("utf-8")[column:end].decode("utf-8")
        module = holder = ""
        for line in lines[: row + 1]:
            parts = line.split()
            if line.startswith("declare module"):
                module, holder = line.split("'")[1], ""
            elif line.startswith("  export") and line.rstrip().endswith("{"):
                holder = parts[2]
        member = lines[row].startswith("    ")
        return f"{module}::{holder}.{word}" if member else f"{module}::{word}"


class LocalServers:
    """Language servers of this machine; a server is started once for each source and language.

    A server that is done stays for the next reader of the same files, until another source is
    opened: the readers of routes and of calls ask about the same code.
    """

    def __init__(
        self, catalog: dict[str, Pinned] | None = None, installer: Installer | None = None,
        patience: Patience = Patience(),
    ) -> None:
        self._catalog = catalog if catalog is not None else load_catalog()
        self._installer = installer or Installer()
        self._patience = patience
        self._running: list[tuple[int, ServerSession, Path, float]] = []
        self._uses: list[ServerUse] = []
        self._idle: list[tuple[str, str, dict[str, str], ServerSession]] = []
        self._lost: set[tuple[str, str]] = set()  # (source, language) whose server is missing or failed

    def open(self, source: str, language: str, files: dict[str, str]) -> ServerSession | None:
        wanted = {n: t for n, t in files.items() if n.endswith(_SUFFIXES[language])}
        if not wanted:
            return None
        if language in ("typescript", "angular"):
            wanted |= {n: t for n, t in files.items() if n.endswith(".json")}  # tsconfig and what it extends
        if (source, language) in self._lost:
            return None  # it would only fail again; its account is written down already
        for item in list(self._idle):
            if item[:3] == (source, language, wanted):
                self._idle.remove(item)
                return item[3]
            if item[0] != source:
                self._idle.remove(item)
                self._stop(item[3])
        begun = time.monotonic()
        server = self._catalog[language]
        use = ServerUse(source, language, server.name, "", "missing")
        folder = Path(tempfile.mkdtemp(prefix="anchorwiki-")).resolve()
        client = None
        framework = self._framework(source, wanted) if language == "java" else None
        try:
            ready = find(server, self._installer.home(server))
            use = replace(use, version=ready.version, state="failed")
            canary, asks, answers = _CANARY[language]
            space = Workspace(folder / "source", language, {**wanted, **canary}, libraries(framework) if framework else ())
            (folder / "data").mkdir()
            client, _ = start(
                ready, space.root, folder / "data", self._patience, bundles=bundles(framework) if framework else ())
            session = ServerSession(client, space, language)
            for row, column, target in answers:
                places = session.definition(asks, row, column)
                if not any(p.file == target or (target == STUB_DIR and p.library) for p in places):
                    raise ServerFailed("gave no answer to a question with a known answer")
            if framework is not None:
                session.routes = self._list_routes(source, framework, session, folder)
        except ServerFailed as error:
            if client is not None:
                client.close()
            shutil.rmtree(folder, ignore_errors=True)
            self._lost.add((source, language))
            self._uses.append(replace(use, reason=str(error), seconds=time.monotonic() - begun))
            if framework is not None:
                self._uses.append(ServerUse(
                    source, "spring", "spring", framework.version, "failed", "needs the Java server"))
            return None
        session.asked = session.answered = 0
        self._running.append((len(self._uses), session, folder, begun))
        self._uses.append(replace(use, state="used"))
        return session

    def _framework(self, source: str, files: dict[str, str]) -> Ready | None:
        """The Spring server when this source uses Spring; a missing one is written down."""
        if not any(_SPRING in text for text in files.values()):
            return None
        server = self._catalog["spring"]
        try:
            return find(server, self._installer.home(server))
        except ServerFailed as error:
            self._uses.append(ServerUse(source, "spring", server.name, "", "missing", str(error)))
            return None

    def _list_routes(
        self, source: str, ready: Ready, session: ServerSession, folder: Path
    ) -> list[FrameworkRoute] | None:
        begun = time.monotonic()
        use = ServerUse(source, "spring", ready.server.name, ready.version, "used", asked=1)
        spring = None
        (folder / "spring").mkdir()
        try:
            spring = SpringServer(ready, session.client, session.space, folder / "spring", self._patience)
            routes = spring.routes()
            self._uses.append(replace(use, answered=1, seconds=time.monotonic() - begun))
            return routes
        except ServerFailed as error:
            self._uses.append(replace(use, state="failed", reason=str(error), seconds=time.monotonic() - begun))
            return None
        finally:
            session.client.relay = None
            if spring is not None:
                spring.client.close()

    def done(self, session: ServerSession) -> None:
        """Its account is written down; the server itself waits for the next reader."""
        for index, running, _, begun in self._running:
            if running is session:
                self._account(index, session, begun)
                if session.failure:
                    self._lost.add((self._uses[index].source, session.language))
                    self._stop(session)
                else:
                    kept = {n: t for n, t in session.space.files.items() if n not in _CANARY[session.language][0]}
                    self._idle.append((self._uses[index].source, session.language, kept, session))
                return

    def _account(self, index: int, session: ServerSession, begun: float) -> None:
        self._uses[index] = replace(
            self._uses[index], asked=session.asked, answered=session.answered,
            state="failed" if session.failure else "used", reason=session.failure,
            seconds=time.monotonic() - begun)

    def _stop(self, session: ServerSession) -> None:
        for item in [i for i in self._running if i[1] is session]:
            _, _, folder, _ = item
            self._running.remove(item)
            session.client.close()
            shutil.rmtree(folder, ignore_errors=True)

    def uses(self) -> list[ServerUse]:
        return list(self._uses)

    def close(self) -> None:
        idle = [item[3] for item in self._idle]
        for index, session, _, begun in list(self._running):
            if session not in idle:
                self._account(index, session, begun)
            self._stop(session)
        self._idle.clear()

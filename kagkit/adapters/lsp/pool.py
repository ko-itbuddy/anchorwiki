"""Start the language server a source needs, once per run, and keep the account of what it did."""

from __future__ import annotations

import re
import shutil
import tempfile
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from kagkit.adapters.lsp.catalog import Pinned, Ready, find, load_catalog
from kagkit.adapters.lsp.client import LspClient
from kagkit.adapters.lsp.installer import Installer
from kagkit.adapters.lsp.launch import start
from kagkit.adapters.lsp.patience import Patience
from kagkit.adapters.lsp.refused_files import NotFound, find_refused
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


Question = tuple[str, str, int, int]  # what is asked, file, row, column
_MOST_BLAMED = 3  # files of one source and language left out because of a question about them; each needs new servers
_NOT_KNOWN = "code -32601"  # the server does not know the question itself


class ServerSession:
    """One running server and the private copy of the files it reads."""

    def __init__(self, client: LspClient, space: Workspace, language: str) -> None:
        self.client, self.space, self.language = client, space, language
        self.routes: list[FrameworkRoute] | None = None
        self.asked = self.answered = 0
        self.failure = ""
        self.failed_at: Question | None = None
        self._opened: set[str] = set()
        self._known: dict[tuple[str, str, int, int], list[Place]] = {}

    def definition(self, file: str, row: int, column: int) -> list[Place]:
        return self._ask("definition", file, row, column)

    def implementations(self, file: str, row: int, column: int) -> list[Place]:
        return self._ask("implementation", file, row, column)

    def ask(self, question: Question) -> list[Place]:
        return self._ask(*question)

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
            self.failed_at = key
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


def _ask_the_known(session: ServerSession) -> None:
    _, asks, answers = _CANARY[session.language]
    for row, column, target in answers:
        places = session.definition(asks, row, column)
        if not any(p.file == target or (target == STUB_DIR and p.library) for p in places):
            raise ServerFailed("gave no answer to a question with a known answer")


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
        self._refused: dict[tuple[str, str], dict[str, str]] = {}  # (source, language) -> file -> why
        self._blamed: dict[tuple[str, str], int] = {}  # files left out because the server failed at a question about them
        self._lost: set[tuple[str, str]] = set()  # (source, language) whose server is missing or failed

    def open(self, source: str, language: str, files: dict[str, str]) -> ServerSession | None:
        wanted = {n: t for n, t in files.items() if n.endswith(_SUFFIXES[language])}
        wanted = {n: t for n, t in wanted.items() if n not in self._refused.get((source, language), {})}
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
            space = self._space(folder, language, wanted, libraries(framework) if framework else ())
            client, _ = start(
                ready, space.root, folder / "data", self._patience, bundles=bundles(framework) if framework else ())
            session = ServerSession(client, space, language)
            _ask_the_known(session)
            if framework is not None:
                session.routes = self._list_routes(source, framework, session, folder)
        except ServerFailed as error:
            if client is not None:
                client.close()
            shutil.rmtree(folder, ignore_errors=True)
            if client is not None and self._leave_out(source, language, wanted):
                return None  # the reader is asked again without them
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

    def _space(self, folder: Path, language: str, files: dict[str, str], extra: Sequence[Path] = ()) -> Workspace:
        (folder / "data").mkdir()
        return Workspace(folder / "source", language, {**files, **_CANARY[language][0]}, extra)

    def _leave_out(self, source: str, language: str, files: dict[str, str]) -> bool:
        """Look for the files that keep the server from answering; False when it is the server itself."""
        settings = {n: t for n, t in files.items() if n.endswith(".json")}

        def why(names: Sequence[str]) -> str:
            return self._try(language, {**settings, **{n: files[n] for n in names}})

        try:
            found = find_refused([n for n in files if n not in settings], why)
        except NotFound:
            return False
        self._refused.setdefault((source, language), {}).update(found)
        return bool(found)

    def _try(self, language: str, files: dict[str, str], asks: Question | None = None) -> str:
        """Why a fresh server does not answer with these files, "" when it does."""
        server = self._catalog[language]
        folder = Path(tempfile.mkdtemp(prefix="anchorwiki-")).resolve()
        client = None
        try:
            space = self._space(folder, language, files)
            client, _ = start(find(server, self._installer.home(server)), space.root, folder / "data", self._patience)
            session = ServerSession(client, space, language)
            _ask_the_known(session)
            if asks is not None:
                session.ask(asks)
            return ""
        except ServerFailed as error:
            return str(error)
        finally:
            if client is not None:
                client.close()
            shutil.rmtree(folder, ignore_errors=True)

    def _blame(self, source: str, session: ServerSession, files: dict[str, str]) -> bool:
        """After a failure on the way: leave out the file it was asked about, when it fails there again."""
        key, asks = (source, session.language), session.failed_at
        if asks is None or asks[1] not in files or self._blamed.get(key, 0) >= _MOST_BLAMED:
            return False
        if self._try(session.language, files):
            return self._leave_out(source, session.language, files)
        if not (reason := self._try(session.language, files, asks)) or _NOT_KNOWN in reason:
            return False
        self._blamed[key] = self._blamed.get(key, 0) + 1
        self._refused.setdefault(key, {})[asks[1]] = reason
        return True

    def left_out(self, source: str) -> dict[str, str]:
        return {file: f"the {language} language server cannot take it: {why}"
                for (of, language), files in self._refused.items() if of == source for file, why in files.items()}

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
                source = self._uses[index].source
                kept = {n: t for n, t in session.space.files.items() if n not in _CANARY[session.language][0]}
                if not session.failure:
                    self._account(index, session, begun)
                    self._idle.append((source, session.language, kept, session))
                    return
                self._stop(session)
                if self._blame(source, session, kept):
                    session.failure = ""  # it was the file
                else:
                    self._lost.add((source, session.language))
                self._account(index, session, begun)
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

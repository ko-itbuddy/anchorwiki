"""Start the language server a source needs, once per run, and keep the account of what it did."""

from __future__ import annotations

import shutil
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from kagkit.adapters.lsp.catalog import Pinned, find, load_catalog
from kagkit.adapters.lsp.client import LspClient
from kagkit.adapters.lsp.installer import Installer
from kagkit.adapters.lsp.launch import start
from kagkit.adapters.lsp.workspace import STUB_DIR, Workspace
from kagkit.ports.lsp import Place, ServerFailed, ServerUse

_SUFFIXES = {
    "typescript": (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"),
    "java": (".java",),
}
_IDS = {".tsx": "typescriptreact", ".jsx": "javascriptreact", ".js": "javascript", ".mjs": "javascript",
        ".cjs": "javascript", ".java": "java"}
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
            "class B { int used = A.target(); }\n"},
        "anchorwiki-canary/anchorwikicanary/B.java",
        ((2, 23, "anchorwiki-canary/anchorwikicanary/A.java"), (1, 34, STUB_DIR))),
}


class ServerSession:
    """One running server and the private copy of the files it reads."""

    def __init__(self, client: LspClient, space: Workspace, language: str) -> None:
        self.client, self.space, self.language = client, space, language
        self.asked = self.answered = 0
        self.failure = ""
        self._opened: set[str] = set()
        self._known: dict[tuple[str, str, int, int], list[Place]] = {}

    def definition(self, file: str, row: int, column: int) -> list[Place]:
        return self._ask("definition", file, row, column)

    def implementations(self, file: str, row: int, column: int) -> list[Place]:
        return self._ask("implementation", file, row, column)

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
        text = self.space.files.get(file)
        if text is None:
            text = (self.space.root / file).read_text(encoding="utf-8")
        self.client.notify("textDocument/didOpen", {"textDocument": {
            "uri": self.space.uri(file), "version": 1, "text": text,
            "languageId": _IDS.get(Path(file).suffix, "typescript"),
        }})

    def _place(self, item: dict[str, Any]) -> Place | None:
        """None for a file that is not there: the TypeScript server names one for a broken import."""
        name = self.space.name_of(item.get("targetUri") or item["uri"])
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
    """Language servers of this machine; a server is started once for each source and language."""

    def __init__(
        self, catalog: dict[str, Pinned] | None = None, installer: Installer | None = None, timeout: float = 60.0
    ) -> None:
        self._catalog = catalog if catalog is not None else load_catalog()
        self._installer = installer or Installer()
        self._timeout = timeout
        self._running: list[tuple[int, ServerSession, Path, float]] = []
        self._uses: list[ServerUse] = []

    def open(self, source: str, language: str, files: dict[str, str]) -> ServerSession | None:
        wanted = {n: t for n, t in files.items() if n.endswith(_SUFFIXES[language])}
        if not wanted:
            return None
        if language == "typescript":
            wanted |= {n: t for n, t in files.items() if n.endswith(".json")}  # tsconfig and what it extends
        begun = time.monotonic()
        server = self._catalog[language]
        use = ServerUse(source, language, server.name, "", "missing")
        folder = Path(tempfile.mkdtemp(prefix="anchorwiki-")).resolve()
        client = None
        try:
            ready = find(server, self._installer.home(server))
            use = replace(use, version=ready.version, state="failed")
            canary, asks, answers = _CANARY[language]
            space = Workspace(folder / "source", language, {**wanted, **canary})
            (folder / "data").mkdir()
            client, _ = start(ready, space.root, folder / "data", self._timeout)
            session = ServerSession(client, space, language)
            for row, column, target in answers:
                places = session.definition(asks, row, column)
                if not any(p.file == target or (target == STUB_DIR and p.library) for p in places):
                    raise ServerFailed("gave no answer to a question with a known answer")
        except ServerFailed as error:
            if client is not None:
                client.close()
            shutil.rmtree(folder, ignore_errors=True)
            self._uses.append(replace(use, reason=str(error), seconds=time.monotonic() - begun))
            return None
        session.asked = session.answered = 0
        self._running.append((len(self._uses), session, folder, begun))
        self._uses.append(replace(use, state="used"))
        return session

    def done(self, session: ServerSession) -> None:
        """Stop one server; its account stays."""
        for item in [i for i in self._running if i[1] is session]:
            index, _, folder, begun = item
            self._running.remove(item)
            session.client.close()
            shutil.rmtree(folder, ignore_errors=True)
            self._uses[index] = replace(
                self._uses[index], asked=session.asked, answered=session.answered,
                state="failed" if session.failure else "used", reason=session.failure,
                seconds=time.monotonic() - begun)

    def uses(self) -> list[ServerUse]:
        return list(self._uses)

    def close(self) -> None:
        for _, session, _, _ in list(self._running):
            self.done(session)

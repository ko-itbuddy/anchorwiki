"""Start the language server a source needs, once per run, and keep the account of what it did."""

from __future__ import annotations

import hashlib
import shutil
import tempfile
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from markdown_it import MarkdownIt

from gungye_wiki.adapters.lsp import phpactor
from gungye_wiki.adapters.lsp.catalog import Pinned, Ready, find, load_catalog
from gungye_wiki.adapters.lsp.client import LspClient
from gungye_wiki.adapters.lsp.installer import Installer
from gungye_wiki.adapters.lsp.runtimes import unmet
from gungye_wiki.adapters.lsp.launch import start
from gungye_wiki.adapters.lsp.patience import Patience
from gungye_wiki.adapters.lsp.probe import PROBES
from gungye_wiki.adapters.lsp.refused_files import NotFound, find_refused
from gungye_wiki.adapters.lsp.spring import CANARY, SpringServer, bundles, libraries
from gungye_wiki.adapters.lsp.values import Asking, Edit, Finding
from gungye_wiki.adapters.lsp.workspace import STUB_DIR, Workspace, is_rojo_config, is_ts_config
from gungye_wiki.adapters.route_map.ts_calls import script_of
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.signs import is_word
from gungye_wiki.ports.lsp import FieldUse, FrameworkRoute, LanguageServer, Place, ServerFailed, ServerUse, Symbol
from gungye_wiki.ports.route_map import Readings

_SUFFIXES = {
    "typescript": (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".vue"),
    "java": (".java",),
    "angular": (".ts", ".html"),
    "php": (".php",),
    "python": (".py",),
    "csharp": (".cs",),
    "luau": (".lua", ".luau"),
}
_IDS = {".tsx": "typescriptreact", ".jsx": "javascriptreact", ".js": "javascript", ".mjs": "javascript",
        ".cjs": "javascript", ".java": "java", ".cs": "csharp",
        ".html": "html", ".php": "php", ".py": "python", ".vue": "vue", ".lua": "luau", ".luau": "luau"}
_SPRING = "org.springframework."


def _library_class(uri: str) -> str:
    """`java.util.List` of `jdt://contents/rt.jar/java.util/List.class?..`; "" for any other address."""
    parts = urlsplit(uri)
    *_, package, file = ["", "", *parts.path.split("/")]
    name, _, ending = file.partition(".")
    known = parts.scheme == "jdt" and parts.netloc == "contents" and ending in ("class", "java") and is_word(name) and is_word(package, "_.")
    return f"{package}.{name}" if known else ""


# One question with a known answer for each source, asked before any answer is believed.
_LUAU_CANARY = PROBES["luau"]
_CANARY = {
    "typescript": (
        {"gungye-wiki-canary/a.ts": "export function target() { return 1; }\n",
         "gungye-wiki-canary/b.ts": "import axios from 'axios';\nimport { target } from './a';\n"
                                   "target();\naxios.get('/');\n"},
        "gungye-wiki-canary/b.ts", ((2, 0, "gungye-wiki-canary/a.ts"), (3, 6, STUB_DIR))),
    "java": (
        {"gungye-wiki-canary/gungye-wikicanary/A.java":
            "package gungye-wikicanary;\nclass A { static int target() { return 1; } }\n",
         "gungye-wiki-canary/gungye-wikicanary/B.java":
            "package gungye-wikicanary;\n@org.springframework.stereotype.Controller\n"
            "class B { int used = A.target();\n"
            f"@org.springframework.web.bind.annotation.GetMapping(\"{CANARY}\") void c() {{}} }}\n"},
        "gungye-wiki-canary/gungye-wikicanary/B.java",
        ((2, 23, "gungye-wiki-canary/gungye-wikicanary/A.java"), (1, 34, STUB_DIR))),
    "angular": (
        {"gungye-wiki-canary/a.ts": "import { Component } from '@angular/core';\n@Component({ selector: 'gungye-wiki-canary',"
                                   " templateUrl: './a.html' })\nexport class Canary { target() {} }\n",
         "gungye-wiki-canary/a.html": "<b (click)=\"target()\"></b>\n"},
        "gungye-wiki-canary/a.html", ((0, 12, "gungye-wiki-canary/a.ts"),)),
    "php": (
        {"gungye-wiki-canary/A.php": "<?php\nnamespace AnchorwikiCanary;\nclass A { static function target() {} }\n",
         "gungye-wiki-canary/B.php": "<?php\nuse AnchorwikiCanary\\A;\nA::target();\n"},
        "gungye-wiki-canary/B.php", ((2, 3, "gungye-wiki-canary/A.php"),)),
    "python": (
        {"gungye-wiki-canary/gungye_wiki_canary_a.py": "def target():\n    pass\n",
         "gungye-wiki-canary/b.py": "from gungye_wiki_canary_a import target\ntarget()\n",
         "gungye-wiki-canary/c.py": "from gungye_wiki_canary_a import target\ntarget()\n"},
        "gungye-wiki-canary/b.py", ((1, 0, "gungye-wiki-canary/gungye_wiki_canary_a.py"),)),
    "csharp": (
        {"gungye-wiki-canary/A.cs": "namespace AnchorwikiCanary { class A { public static int Target() { return 1; } } }\n",
         "gungye-wiki-canary/B.cs": "namespace AnchorwikiCanary { class B { int used = A.Target(); } }\n"},
        "gungye-wiki-canary/B.cs", ((0, 51, "gungye-wiki-canary/A.cs"),)),
    "luau": (
        {f"gungye-wiki-canary/{name}": text for name, text in _LUAU_CANARY.files.items()},
        f"gungye-wiki-canary/{_LUAU_CANARY.ask}", ((1, 9, f"gungye-wiki-canary/{_LUAU_CANARY.target}"),)),
}

# A use in a file that is never opened. Until this server has listed the folder it names only uses in open files, and does
# not say that there are more.
_NEVER_OPENED = {"python": "gungye-wiki-canary/c.py"}

# Asked too when .vue files are given whole: without the plugin nothing answers in a template.
_VUE_CANARY = {"gungye-wiki-canary/c.vue": "<script setup lang=\"ts\">\nimport { target } from './a';\n</script>\n"
                                          "<template><b @click=\"target()\" /></template>\n"}
_PLUGIN = "node_modules/@vue/typescript-plugin/package.json"
_UNREAD_TEMPLATES = "templates of .vue files were read by the parser alone"

ReadErrors = Callable[["ServerSession", str, "Edit | None"], list[Finding]]
Question = tuple[str, str, int, int]  # what is asked, file, row, column
_MOST_BLAMED = 3  # files of one source and language left out because of a question about them; each needs new servers
_MOST_TYPES = 8  # of one value, of which each is asked
_ALONE_SECONDS = 60.0  # for the servers that get one file alone
_REFUSED = "refused with code"
_NOT_KNOWN = "code -32601"  # the server does not know the question itself
_SOME_REFUSED = "it refused to give some types, which are as the text says"
_CODE = {"typescript": "typescript", "php": "php"}  # the name a server gives the code in its Markdown


class ServerSession:
    """One running server and the private copy of the files it reads."""

    def __init__(
        self, client: LspClient, space: Workspace, language: str, can: dict[str, Any] | None = None,
        shown: dict[str, str] | None = None, note: str = "", values: bool = False,
    ) -> None:
        """`values`: it checks for null and may be asked what happens without a value. `can`: what the server said of itself when it started. `shown`: file of the source -> its name in the copy,
        where only the script of a .vue file is there. `note`: what this server does not read."""
        self.client, self.space, self.language, self.can = client, space, language, can or {}
        self._shown, self.note = shown or {}, note
        self._real = {there: here for here, there in self._shown.items()}
        self.templates = any(n.endswith(".vue") for n in space.files)  # a template can be asked about
        self.routes: list[FrameworkRoute] | None = None
        self.asked = self.answered = 0
        self.failure = ""
        self.failed_at: Question | None = None
        self._opened: set[str] = set()
        self._known: dict[tuple[str, str, int, int], list[Place]] = {}
        self._symbols: dict[str, tuple[Symbol, ...]] = {}
        self._listed: dict[str, list[dict[str, Any]]] = {}  # file -> what it declares, as the server writes it
        self.values = values
        self._versions: dict[str, int] = {}
        self.marks = 0  # how many texts were marked, so that no mark comes twice
        self._errors: dict[str, list[Finding]] = {}  # of the files as they are

    def definition(self, file: str, row: int, column: int) -> list[Place]:
        return self._ask("definition", file, row, column)

    def implementations(self, file: str, row: int, column: int) -> list[Place]:
        return self._ask("implementation", file, row, column)

    def references(self, file: str, row: int, column: int) -> list[Place]:
        return self._ask("references", file, row, column)

    def type_of(self, file: str, row: int, column: int) -> list[Place]:
        """Where the type of what is named there is declared; of a list, also the type of its members."""
        return self._ask("typeDefinition", file, row, column)

    def if_empty(self, file: str, row: int, column: int) -> FieldUse:
        return Asking(self).ask(file, row, column)

    # ---- for the questions about a value: names here are those of the copy ----

    def copy_name(self, file: str) -> str:
        return self._shown.get(file, file)

    def real_name(self, file: str) -> str:
        return self._real.get(file, file)

    def source_files(self) -> list[str]:
        return [n for n in self.space.files if n.endswith(_SUFFIXES[self.language]) and not n.startswith("gungye-wiki-canary/")]

    def first_files(self) -> list[str]:
        """One file of each project of its own."""
        folders = [n.rpartition("/")[0] for n in self.space.files if is_ts_config(n)] if self.language == "typescript" else []
        files = self.source_files()
        return list(dict.fromkeys(f for one in ["", *folders] for f in [next((n for n in files if n.startswith(f"{one}/" if one else "")), "")] if f))

    def open_file(self, file: str) -> None:
        self._open(file)

    def change(self, file: str, text: str) -> None:
        """Another text of the file, in the memory of the server only."""
        if self.failure:
            raise ServerFailed(self.failure)
        self._versions[file] = self._versions.get(file, 1) + 1
        try:
            self._open(file)
            self.client.notify("textDocument/didChange", {
                "textDocument": {"uri": self.space.uri(file), "version": self._versions[file]}, "contentChanges": [{"text": text}]})
        except ServerFailed as error:
            self.failure = str(error)
            raise

    def errors(self, files: Iterable[str], read: ReadErrors, edit: tuple[str, Edit] | None = None) -> list[Finding]:
        """The errors of the files, with one of them edited or all as they are; the latter are asked once."""
        found: list[Finding] = []
        for file in files:
            known = self._errors.get(file) if edit is None else None
            if known is None:
                try:
                    known = read(self, file, edit[1] if edit is not None and edit[0] == file else None)
                except ServerFailed as error:
                    self.failure = str(error)  # what it holds in memory is not known any more
                    raise
                if edit is None:
                    self._errors[file] = known
            found += known
        return found

    def ask(self, question: Question) -> list[Place]:
        return self._ask(*question)

    def framework_routes(self) -> list[FrameworkRoute] | None:
        return self.routes

    def symbols(self, file: str) -> tuple[Symbol, ...]:
        file = self._shown.get(file, file)
        if file in self._symbols:
            return self._symbols[file]
        if self.failure:
            raise ServerFailed(self.failure)
        if not self.can.get("documentSymbolProvider"):
            raise ServerFailed("the server does not tell what a file declares")
        document, stays = {"textDocument": {"uri": self.space.uri(file)}}, file in self._opened
        try:
            self._open(file)
            result = self.client.request("textDocument/documentSymbol", document)
            if not stays:  # a server checks every open file again and again
                self.client.notify("textDocument/didClose", document)
                self._opened.discard(file)
        except ServerFailed as error:
            self.failure = str(error)
            raise
        self.asked += 1
        self.answered += bool(result)
        found = self._symbols[file] = tuple(_symbol(item) for item in result or [] if "range" in item)
        return found

    def declaration(self, file: str, row: int, column: int) -> str:
        file = self._shown.get(file, file)
        if self.failure:
            raise ServerFailed(self.failure)
        if not self.can.get("hoverProvider") or self.language not in _CODE:
            return ""
        try:
            self._open(file)
            result = self.client.request("textDocument/hover", {
                "textDocument": {"uri": self.space.uri(file)}, "position": self.space.to_server(file, row, column)})
        except ServerFailed as error:
            if _REFUSED not in str(error):
                self.failure = str(error)
                raise
            result = None  # it stumbles over this one name; the text still says what it takes
            if _SOME_REFUSED not in self.note:
                self.tell(f"{_SOME_REFUSED} ({error})")
        said = _code_in(result, _CODE[self.language])
        self.asked += 1
        self.answered += bool(said)
        return said

    def forget(self) -> None:
        """What was answered so far is asked again."""
        self._known.clear()

    def tell(self, what: str) -> None:
        self.note = f"{self.note}; {what}" if self.note else what

    def _ask(self, question: str, file: str, row: int, column: int) -> list[Place]:
        file = self._shown.get(file, file)
        key = (question, file, row, column)
        if key in self._known:
            return self._known[key]
        if self.failure:
            raise ServerFailed(self.failure)
        try:
            self._open(file)
            asked = {
                "textDocument": {"uri": self.space.uri(file)},
                "position": self.space.to_server(file, row, column),
                **({"context": {"includeDeclaration": True}} if question == "references" else {}),
            }
            method = f"textDocument/{question}"
            result = self._of_each_type(method, asked) if self.language == "php" else self.client.request(method, asked)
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

    def _of_each_type(self, method: str, asked: dict[str, Any]) -> list[Any]:
        """Every place, for a server that names one and asks back which is meant when a value may be of several types."""
        found: list[Any] = []
        offered: list[Any] = [None]
        for index in range(_MOST_TYPES):
            def choose(question: dict[str, Any], index: int = index) -> Any:
                if question.get("message") != phpactor.WHICH_TYPE:
                    return None
                offered[:] = question.get("actions") or [None]
                return offered[index]

            self.client.choose = choose
            try:
                result = self.client.request(method, asked)
            finally:
                self.client.choose = None
            found += result if isinstance(result, list) else [result] if result else []
            if index + 1 >= len(offered):
                break
        return [{**item, "range": self._name_span(item)} for item in found]

    def _name_span(self, item: dict[str, Any]) -> dict[str, Any]:
        """Where the name stands in the declaration that the server gives as a whole."""
        name = self.space.name_of(item["uri"])
        if name is None or not (self.space.root / name).is_file():
            return item["range"]
        if name not in self._listed:
            self._open(name)
            self._listed[name] = self.client.request("textDocument/documentSymbol", {"textDocument": {"uri": item["uri"]}}) or []
        return phpactor.name_span(self._listed[name], item["range"])

    def _open(self, file: str) -> None:
        if file in self._opened:
            return
        if self.templates:  # one at a time: the server checks every open file again, which with .vue files takes long
            for other in [o for o in self._opened if not o.startswith("gungye-wiki-canary/")]:  # these hold the project
                self.client.notify("textDocument/didClose", {"textDocument": {"uri": self.space.uri(other)}})
                self._opened.discard(other)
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
        if compiled := _library_class(uri):
            return Place("", 0, 0, 0, compiled)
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
        return Place(self._real.get(name, name), row, column, end)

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


def _symbol(item: dict[str, Any]) -> Symbol:
    span = item["range"]
    return Symbol(item["name"], item["kind"], span["start"]["line"], span["end"]["line"],
                  tuple(_symbol(child) for child in item.get("children") or []), item.get("detail") or "")


def _code_in(answer: Any, language: str) -> str:
    """The one block of code in the Markdown of an answer; "" when there is none, or more than one."""
    said = answer.get("contents") if isinstance(answer, dict) else None
    if not isinstance(said, dict) or said.get("kind") != "markdown":
        return ""
    blocks = [t.content for t in MarkdownIt().parse(said["value"]) if t.type == "fence" and t.info.strip() == language]
    return blocks[0].strip() if len(blocks) == 1 else ""


def _content(name: str, text: str) -> str:
    return hashlib.sha256(f"{Path(name).suffix}\0{text}".encode("utf-8", "surrogateescape")).hexdigest()


def _known_files(language: str, files: dict[str, str]) -> dict[str, str]:
    vue = _VUE_CANARY if any(n.endswith(".vue") for n in files) else {}
    return {**_CANARY[language][0], **vue}


def _ask_the_known(session: ServerSession) -> None:
    _, asks, answers = _CANARY[session.language]
    questions = [(asks, row, column, target) for row, column, target in answers]
    questions += [(name, 3, 21, "gungye-wiki-canary/a.ts") for name in _VUE_CANARY if name in session.space.files]
    for asks, row, column, target in questions:
        places = session.definition(asks, row, column)
        if not any(p.file == target or (target == STUB_DIR and p.library) for p in places):
            raise ServerFailed("gave no answer to a question with a known answer")
    if session.values and session.language in _NEVER_OPENED:
        _wait_for_the_folder(session, *questions[0][:3], _NEVER_OPENED[session.language])


def _wait_for_the_folder(session: ServerSession, asks: str, row: int, column: int, never_opened: str) -> None:
    watch = session.client.watch("it did not name a use in a file that is not open")
    while True:
        with watch.asking():
            places = session.references(asks, row, column)
        if any(p.file == never_opened for p in places):
            return
        time.sleep(watch.pause())
        watch.look()
        session.forget()


class LocalServers:
    """Language servers of this machine; a server is started once for each source and language.

    A server that is done stays for the next reader of the same files, until another source is
    opened: the readers of routes and of calls ask about the same code.
    """

    def __init__(
        self, catalog: dict[str, Pinned] | None = None, installer: Installer | None = None,
        patience: Patience = Patience(), store: Readings | None = None, fresh: bool = False,
    ) -> None:
        """`store` keeps which files a server refuses by themselves; `fresh` finds them anew."""
        self._catalog = catalog if catalog is not None else load_catalog()
        self._installer = installer or Installer()
        self._patience = patience
        self._store, self._fresh = store, fresh
        self._running: list[tuple[int, ServerSession, Path, float]] = []
        self._uses: list[ServerUse] = []
        self._idle: list[tuple[str, str, dict[str, str], ServerSession]] = []
        self._refused: dict[tuple[str, str], dict[str, str]] = {}  # (source, language) -> file -> why
        self._alone: dict[tuple[str, str], dict[str, str]] = {}  # (source, language) -> content -> why
        self._blamed: dict[tuple[str, str], int] = {}  # files left out because the server failed at a question about them
        self._lost: set[tuple[str, str, bool]] = set()  # (source, language, asked for values) whose server is missing or failed
        self._plugin_failed = ""

    def _vue_plugin(self) -> tuple[str, str]:
        """(the folder whose pinned plugin reads .vue files, "") or ("", why templates are not asked)."""
        server = self._catalog.get("vue")
        home = self._installer.home(server) if server else None
        if self._plugin_failed:
            return "", self._plugin_failed
        if home is None or not (home / _PLUGIN).is_file():
            return "", f"{_UNREAD_TEMPLATES}: the Vue plugin is not installed; run `gye install vue --yes`"
        return str(home), ""

    def _start(self, server: Pinned, space: Workspace, folder: Path, **more: Any) -> tuple[LspClient, dict[str, Any]]:
        vue = self._vue_plugin()[0] if any(n.endswith(".vue") for n in space.files) else ""
        ready = find(server, self._installer.home(server))
        return start(ready, space.root, folder / "data", self._patience, vue=vue, **more)

    def open(
        self, source: str, language: str, files: dict[str, str], *, routes: bool = True, values: bool = False,
    ) -> ServerSession | None:
        wanted = {n: t for n, t in files.items() if n.endswith(_SUFFIXES[language])}
        shown: dict[str, str] = {}
        note = ""
        if language == "typescript" and any(n.endswith(".vue") for n in wanted):
            plugin, note = self._vue_plugin() if not values else ("", _UNREAD_TEMPLATES)
            if not plugin:  # only the script, with every line where it was
                for name in [n for n in wanted if n.endswith(".vue")]:
                    script, grammar = script_of(wanted.pop(name))
                    shown[name] = f"{name}.ts" if grammar == "typescript" else f"{name}.js"
                    wanted[shown[name]] = script
        wanted = {n: t for n, t in wanted.items() if n not in self._refused.get((source, language), {})}
        if not wanted:
            return None
        if language in ("typescript", "angular"):
            wanted |= {n: t for n, t in files.items() if n.endswith(".json")}  # tsconfig and what it extends
        if language == "luau":
            wanted |= {n: t for n, t in files.items() if is_rojo_config(n)}
        if (source, language, values) in self._lost:
            return None  # it would only fail again; its account is written down already
        for item in list(self._idle):
            if item[:3] == (source, language, wanted) and item[3].values == values:
                self._idle.remove(item)
                return item[3]
            if item[0] != source:
                self._idle.remove(item)
                self._stop(item[3])
        begun = time.monotonic()
        server = self._catalog.get(language)
        if server is None:
            self._lost.add((source, language, values))
            self._uses.append(ServerUse(source, language, language, "", "missing", "no pinned server for this system"))
            return None
        use = ServerUse(source, language, server.name, "", "missing")
        folder = Path(tempfile.mkdtemp(prefix="gungye-wiki-")).resolve()
        client = None
        framework = self._framework(source, wanted) if language == "java" and routes else None
        try:
            ready = find(server, self._installer.home(server))
            use = replace(use, version=ready.version, state="failed")
            if self._remember(source, ready, language, wanted):
                shutil.rmtree(folder, ignore_errors=True)
                return None  # the reader is asked again without them
            space = self._space(folder, language, wanted, libraries(framework) if framework else (), values)
            client, can = self._start(server, space, folder, bundles=bundles(framework) if framework else (), values=values)
            session = ServerSession(client, space, language, can, shown, note, values)
            _ask_the_known(session)
            if framework is not None:
                session.routes = self._list_routes(source, framework, session, folder)
        except ServerFailed as error:
            if client is not None:
                client.close()
            shutil.rmtree(folder, ignore_errors=True)
            if client is not None and any(n.endswith(".vue") for n in wanted) and not self._plugin_failed:
                self._plugin_failed = f"{_UNREAD_TEMPLATES}: with the Vue plugin the server failed ({error})"
                return self.open(source, language, files, routes=routes, values=values)  # once more, the scripts alone
            if client is not None and self._leave_out(source, language, wanted):
                return None  # the reader is asked again without them
            self._lost.add((source, language, values))
            # a runtime that is too old ends the server at once, and the server itself is not heard
            self._uses.append(replace(use, reason=use.state == "failed" and unmet(server) or str(error), seconds=time.monotonic() - begun))
            if framework is not None:
                self._uses.append(ServerUse(
                    source, "spring", "spring", framework.version, "failed", "needs the Java server"))
            return None
        except BaseException:  # stopped by the user, too: no copy of the source stays behind
            if client is not None:
                client.close()
            shutil.rmtree(folder, ignore_errors=True)
            raise
        session.asked = session.answered = 0
        self._running.append((len(self._uses), session, folder, begun))
        self._uses.append(replace(use, state="used"))
        return session

    def _space(self, folder: Path, language: str, files: dict[str, str], extra: Sequence[Path] = (), values: bool = False) -> Workspace:
        (folder / "data").mkdir()
        return Workspace(folder / "source", language, {**files, **_known_files(language, files)}, extra, values)

    def _leave_out(self, source: str, language: str, files: dict[str, str]) -> bool:
        """Look for the files that keep the server from answering; False when it is the server itself."""
        settings = {n: t for n, t in files.items() if n.endswith(".json")}

        def why(names: Sequence[str]) -> str:
            return self._try(language, {**settings, **{n: files[n] for n in names}})

        found: dict[str, str] = {}
        for _ in one_by_one([f"parts of {source} (looking for files that the {language} language server cannot take)"]):
            try:
                found = find_refused([n for n in files if n not in settings], why)
            except NotFound:
                return False
            self._refused.setdefault((source, language), {}).update(found)
            self._keep(source, language, files, found)
        return bool(found)

    def _remember(self, source: str, ready: Ready, language: str, files: dict[str, str]) -> bool:
        """Leave out the files that this very server refused by themselves, with the same content."""
        if self._store is None or self._fresh or (source, language) in self._refused:
            return False
        kept = self._store.get(source, f"refused by {language}", self._tool(ready))
        found = {name: str(kept[key]) for name, text in files.items() if (key := _content(name, text)) in kept} if kept else {}
        if found:
            self._refused[(source, language)] = found
            self._alone[(source, language)] = {_content(name, files[name]): why for name, why in found.items()}
        return bool(found)

    def _keep(self, source: str, language: str, files: dict[str, str], found: dict[str, str], asks: Question | None = None) -> None:
        """For the next run: what a fresh server refuses with this one file alone. Death and silence may come
        from a busy computer, so they are not kept."""
        if self._store is None:
            return
        server, end = self._catalog[language], time.monotonic() + _ALONE_SECONDS
        for name in found:
            if time.monotonic() < end and _REFUSED in (why := self._try(language, {name: files[name]}, asks)):
                self._alone.setdefault((source, language), {})[_content(name, files[name])] = why
        if alone := self._alone.get((source, language)):
            self._store.put(source, f"refused by {language}", self._tool(find(server, self._installer.home(server))), alone)

    def _tool(self, ready: Ready) -> str:
        said = f"{self._store.program if self._store else ''} {ready.server.name} {ready.version}"
        return hashlib.sha256(said.encode("utf-8")).hexdigest()

    def _try(self, language: str, files: dict[str, str], asks: Question | None = None) -> str:
        """Why a fresh server does not answer with these files, "" when it does."""
        server = self._catalog[language]
        folder = Path(tempfile.mkdtemp(prefix="gungye-wiki-")).resolve()
        client = None
        try:
            space = self._space(folder, language, files)
            client, _ = self._start(server, space, folder)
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
        for _ in one_by_one([f"{asks[1]} of {source} once more (the {session.language} language server failed at it)"]):
            if self._try(session.language, files):
                return self._leave_out(source, session.language, files)
            if not (reason := self._try(session.language, files, asks)) or _NOT_KNOWN in reason:
                return False
            self._blamed[key] = self._blamed.get(key, 0) + 1
            self._refused.setdefault(key, {})[asks[1]] = reason
            self._keep(source, session.language, files, {asks[1]: reason}, asks)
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

    def done(self, server: LanguageServer) -> None:
        """Its account is written down; the server itself waits for the next reader."""
        for index, session, _, begun in self._running:
            if session is server:
                source = self._uses[index].source
                kept = {n: t for n, t in session.space.files.items() if not n.startswith("gungye-wiki-canary/")}
                if not session.failure:
                    self._account(index, session, begun)
                    self._idle.append((source, session.language, kept, session))
                    return
                self._stop(session)
                if self._blame(source, session, kept):
                    session.failure = ""  # it was the file
                else:
                    self._lost.add((source, session.language, session.values))
                self._account(index, session, begun)
                return

    def _account(self, index: int, session: ServerSession, begun: float) -> None:
        self._uses[index] = replace(
            self._uses[index], asked=session.asked, answered=session.answered,
            state="failed" if session.failure else "used", reason=session.failure or session.note,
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

"""Start one pinned server in a folder and say hello to it."""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.lsp import phpactor
from gungye_wiki.adapters.lsp.catalog import Ready
from gungye_wiki.adapters.lsp.client import LspClient
from gungye_wiki.adapters.lsp.patience import Patience
from gungye_wiki.ports.lsp import ServerFailed

# No build import: Gradle and Maven would run code of the analyzed repository.
_JAVA = {"java": {
    "import": {"gradle": {"enabled": False}, "maven": {"enabled": False}, "exclusions": []},
    "autobuild": {"enabled": False},
    "configuration": {"updateBuildConfiguration": "disabled"},
    "eclipse": {"downloadSources": False}, "maven": {"downloadSources": False},
}}
# To find what fails without a value it needs two annotations; `Workspace` writes them into its copy.
NULLABLE, NON_NULL = "gungye-wiki.values.Nullable", "gungye-wiki.values.NonNull"
_JAVA_VALUES = {"java": {**_JAVA["java"], "compile": {"nullAnalysis": {
    "mode": "automatic", "nullable": [NULLABLE], "nonnull": [NON_NULL], "nonnullbydefault": []}}}}
_SETTINGS: dict[str, dict[str, Any]] = {
    "java": _JAVA,
    "python": {"python": {"analysis": {"diagnosticMode": "workspace", "autoSearchPaths": True}}},
}
# What a server says when it has read the whole folder; before that it answers "nothing".
_READY: dict[str, Callable[[str, Any], bool]] = {
    "java": lambda method, params: method == "language/status" and params.get("type") == "ServiceReady",
    "php": lambda method, params: method == "$/progress" and params["value"].get("kind") == "end",
}
_CAPABILITIES: dict[str, dict[str, Any]] = {
    "general": {"positionEncodings": ["utf-16"]},
    "textDocument": {
        "synchronization": {},
        "definition": {"linkSupport": True}, "implementation": {"linkSupport": True},
        "references": {}, "typeDefinition": {"linkSupport": True},
        "documentSymbol": {"hierarchicalDocumentSymbolSupport": True},
    },
    # The Spring server does not start for an editor without `executeCommand`.
    "workspace": {"configuration": True, "workspaceFolders": True, "executeCommand": {}},
    "window": {"workDoneProgress": True},
}
_CAPABILITIES_VALUES = {**_CAPABILITIES, "textDocument": {**_CAPABILITIES["textDocument"], "diagnostic": {}}}  # it is asked for errors


def _tsserver(ready: Ready) -> str:
    """The TypeScript beside the server, so that a copy inside the analyzed repository never runs."""
    start = Path(os.path.realpath(ready.home))
    for folder in [start, *start.parents]:
        for candidate in (folder / "node_modules" / "typescript", folder / "typescript"):
            if (candidate / "lib" / "tsserver.js").is_file():
                return str(candidate / "lib" / "tsserver.js")
    raise ServerFailed("no TypeScript beside the server")


def _options(ready: Ready, data: Path, vue: str, settings: dict[str, Any]) -> dict[str, Any]:
    name = ready.server.name
    if name == "typescript":
        plugin = {"name": "@vue/typescript-plugin", "location": vue, "languages": ["vue"]}
        return {
            "disableAutomaticTypingAcquisition": True,  # it would download type packages
            # The syntax-only helper answers "nothing found" while the project loads.
            "tsserver": {"path": _tsserver(ready), "useSyntaxServer": "never"},
            **({"plugins": [plugin]} if vue else {}),
        }
    if name == "java":
        return {"settings": settings, "extendedClientCapabilities": {
            "classFileContentsSupport": True, "executeClientCommandSupport": True}}
    if name == "php":
        return phpactor.options(data)
    if name == "vue":
        return {"typescript": {"tsdk": str(Path(_tsserver(ready)).parent)}}
    return {}


def start(
    ready: Ready, root: Path, data: Path, patience: Patience = Patience(), *, bundles: Sequence[str] = (),
    relay: Callable[[str, Any], Any] | None = None, partners: Sequence[LspClient] = (),
    started: list[LspClient] | None = None, vue: str = "", values: bool = False,
) -> tuple[LspClient, dict[str, Any]]:
    """(client, what the server says it can do); the caller closes the client. `values`: it checks for null.

    `vue` is the installed folder whose TypeScript plugin reads .vue files. `bundles` are extensions JDT LS loads, `partners` the servers this one asks. A client with a `relay` may be asked before it is
    initialized, so it is put into `started` at once.
    """
    settings = _JAVA_VALUES if values and ready.server.name == "java" else _SETTINGS.get(ready.server.name, {})
    options = _options(ready, data, vue, settings)
    if bundles:
        options["bundles"] = list(bundles)
    command = [part.replace("{data}", str(data)) for part in ready.command]
    env = phpactor.environment(data) if ready.server.name == "php" else None
    client = LspClient(command, str(root), env=env, settings=settings, patience=patience)
    client.relay = relay
    client.errors = {} if values else None
    client.partners = list(partners)
    if started is not None:
        started.append(client)
    try:
        answer = client.request("initialize", {
            "processId": os.getpid(), "clientInfo": {"name": "gungye-wiki"},
            "rootUri": root.as_uri(), "rootPath": str(root), "capabilities": _CAPABILITIES_VALUES if values else _CAPABILITIES,
            "workspaceFolders": [{"uri": root.as_uri(), "name": root.name}],
            "initializationOptions": options,
        })
        client.notify("initialized", {})
        client.notify("workspace/didChangeConfiguration", {"settings": settings})
        said = _READY.get(ready.server.name)
        if said is not None:
            client.wait_note(said, "it did not say that it is ready")
    except ServerFailed:
        client.close()
        raise
    return client, answer.get("capabilities", {})

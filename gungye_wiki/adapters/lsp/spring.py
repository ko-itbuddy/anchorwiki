"""The Spring Boot language server beside JDT LS: it lists the routes of a Spring source.

It asks its editor for everything it needs to know about Java, so the two servers are
connected here. It finds nothing without Spring on the class path; the jars it ships with
serve for that, and the analyzed project is neither built nor downloaded.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.lsp.catalog import Ready
from gungye_wiki.adapters.lsp.client import LspClient
from gungye_wiki.adapters.lsp.launch import start
from gungye_wiki.adapters.lsp.patience import Patience
from gungye_wiki.adapters.lsp.workspace import Workspace
from gungye_wiki.ports.lsp import FrameworkRoute, ServerFailed

CANARY = "/gungye-wiki-canary"
_TO_JAVA = {
    "sts/addClasspathListener": "sts.java.addClasspathListener",
    "sts/removeClasspathListener": "sts.java.removeClasspathListener",
    "sts/javadoc": "sts.java.javadoc",
    "sts/javaType": "sts.java.type",
    "sts/javaLocation": "sts.java.location",
    "sts/javaSearchTypes": "sts.java.search.types",
    "sts/javaSearchPackages": "sts.java.search.packages",
    "sts/javaSubTypes": "sts.java.hierarchy.subtypes",
    "sts/javaSuperTypes": "sts.java.hierarchy.supertypes",
    "sts/project/gav": "sts.project.gav",
}


def _route(symbol: str) -> tuple[str, list[str]] | None:
    """(path, verbs) of `@/orders -- GET,POST`; one that names no verb takes any."""
    path, *more = symbol.split() or [""]
    if not path.startswith("@/"):
        return None
    says = len(more) > 1 and more[0] == "--" and more[1].replace(",", "").isupper()
    return path[1:], more[1].split(",") if says else ["ANY"]


def bundles(ready: Ready) -> list[str]:
    """The parts JDT LS must load so that the Spring server can ask it."""
    folder = Path(ready.home) / "extension"
    declared = json.loads((folder / "package.json").read_text(encoding="utf-8"))
    return [str((folder / name).resolve()) for name in declared["contributes"]["javaExtensions"]]


def libraries(ready: Ready) -> list[Path]:
    return sorted((Path(ready.home) / "extension" / "language-server" / "lib").glob("spring-*.jar"))


class SpringServer:
    def __init__(self, ready: Ready, java: LspClient, space: Workspace, data: Path, patience: Patience) -> None:
        self._space = space
        started: list[LspClient] = []

        def to_java(method: str, params: Any) -> Any:
            command = _TO_JAVA.get(method)
            if command is None:
                raise ServerFailed("not supported")
            listener = isinstance(params, dict) and "callbackCommandId" in params
            arguments = [params["callbackCommandId"]] if listener else [params]
            return java.request("workspace/executeCommand", {"command": command, "arguments": arguments})

        def to_spring(method: str, params: Any) -> Any:
            if method != "workspace/executeClientCommand" or not started:
                raise ServerFailed("not supported")
            return started[0].request("workspace/executeCommand", params)

        java.relay = to_spring
        self.client, _ = start(
            ready, space.root, data, patience, relay=to_java, partners=[java], started=started)

    def routes(self) -> list[FrameworkRoute]:
        """Every route it lists, once the known one is there and the list has stopped growing."""
        watch = self.client.watch("did not list a route that is known to be there")
        before: list[FrameworkRoute] | None = None
        while True:
            found = self._listed()
            if found == before and any(r.path == CANARY for r in found):
                return [r for r in found if r.path != CANARY]
            before = found
            watch.look(len(found))
            time.sleep(max(0.5, watch.pause()))

    def _listed(self) -> list[FrameworkRoute]:
        found = []
        for symbol in self.client.request("workspace/symbol", {"query": "@/"}) or []:
            route = _route(symbol["name"])
            name = self._space.name_of(symbol["location"]["uri"])
            if route is not None and name is not None:
                span = symbol["location"]["range"]
                found += [
                    FrameworkRoute(verb, route[0], name, span["start"]["line"], span["end"]["line"]) for verb in route[1]
                ]
        return sorted(set(found), key=lambda r: (r.file, r.row, r.verb, r.path, r.end_row))

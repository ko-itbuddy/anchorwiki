"""The declared bodies of the routes and requests that somebody asks for, and of no others."""

from __future__ import annotations

from collections.abc import Sequence

from gungye_wiki.adapters.route_map.backend import with_server
from gungye_wiki.adapters.route_map.java_bodies import JavaBodies
from gungye_wiki.adapters.route_map.python_bodies import PythonBodies
from gungye_wiki.adapters.route_map.spring_settings import is_application_file
from gungye_wiki.adapters.route_map.syntax import grammar_version
from gungye_wiki.adapters.route_map.ts_bodies import TsBodies
from gungye_wiki.adapters.route_map.ts_calls import _EXTENSIONS, configures_typescript
from gungye_wiki.domain.bodies import REQUEST, RESPONSE, Body, OpenBody
from gungye_wiki.domain.route_map import SCREEN, Call, Route
from gungye_wiki.ports.lsp import LanguageServer, Servers


def _language(path: str) -> str:
    return "java" if path.endswith(".java") else "python" if path.endswith(".py") else "typescript" if path.endswith(_EXTENSIONS) else ""


def _unread(item: Route | Call) -> tuple[Body, ...]:
    """Both sides open: no reader knows types at this place."""
    if isinstance(item, Call):
        file, (first, last) = item.file, (item.line, item.line_end or item.line)
    else:
        file, (first, last) = item.handler_file or item.file, item.handler_lines if item.handler_file else (item.line, item.line)
    ending = file.rpartition(".")[2]
    return tuple(Body(side, "", (), (OpenBody(file, first, last, (), f"no reader for the types of .{ending}"),)) for side in (REQUEST, RESPONSE))


class DeclaredBodies:
    """A `BodyReader` for Spring, FastAPI, NestJS, Express and Next.js, and for requests in TypeScript."""

    name = "bodies"
    version = f"1+{grammar_version('tree-sitter-java')}+{grammar_version('tree-sitter-typescript')}"

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers

    def language(self, rel_path: str) -> str | None:
        if is_application_file(rel_path):
            return "spring-config"
        if self._servers is not None and configures_typescript(rel_path):
            return "typescript-config"
        return None if rel_path.endswith((".d.ts", ".min.js")) else _language(rel_path) or None

    def read(self, repo: str, files: dict[str, str], wanted: Sequence[Route | Call]) -> dict[Route | Call, tuple[Body, ...]]:
        """The bodies of each of `wanted`, all of one source. Nothing wanted: no file is looked at."""
        found: dict[Route | Call, tuple[Body, ...]] = {}
        parts: dict[str, list[Route | Call]] = {}
        for item in dict.fromkeys(wanted):
            if item.repo != repo:
                raise ValueError(f"asked {repo!r} for a body of {item.repo!r}")
            if item.verb != SCREEN:  # a screen of an app has none
                place = item.file if isinstance(item, Call) else item.handler_file or item.file
                parts.setdefault(_language(place), []).append(item)
        for language, items in parts.items():
            if language == "typescript":
                found.update(self._typescript(repo, files, items))
                continue
            routes = [i for i in items if isinstance(i, Route)] if language else []
            reader = (JavaBodies if language == "java" else PythonBodies)(repo, files) if routes else None
            for item in items:
                found[item] = reader.bodies(item) if reader is not None and isinstance(item, Route) else _unread(item)
        return found

    def _typescript(self, repo: str, files: dict[str, str], items: list[Route | Call]) -> dict[Route | Call, tuple[Body, ...]]:
        code = {n: t for n, t in files.items() if _language(n) == "typescript"}

        def read(server: LanguageServer | None) -> dict[Route | Call, tuple[Body, ...]]:
            bodies = TsBodies(repo, code, server)
            return {i: bodies.of_route(i) if isinstance(i, Route) else bodies.of_call(i) for i in items}

        return with_server(self._servers, repo, "typescript", files, read)

"""Which functions use or set an item of a body, as the language server of its language ties the names in the code."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from gungye_wiki.domain.bodies import BodyField
from gungye_wiki.domain.code_facts import SymbolFact
from gungye_wiki.domain.code_map import CodePlace
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.signatures import one_per_name
from gungye_wiki.domain.value_use import SETS_VALUE, USES_VALUE
from gungye_wiki.ports.lsp import LanguageServer, Servers

Definitions = Callable[[Source, str, str], Sequence[SymbolFact]]  # (source, commit, path) -> what the map finds defined there
_RELS = {"uses": USES_VALUE, "sets": SETS_VALUE}


@dataclass(frozen=True)
class UsedAt:
    """One place in one function. `seen`: the line that decides what happens there, a test for example."""

    at: CodePlace
    rel: str
    line: int
    seen: int
    if_empty: str


@dataclass(frozen=True)
class MayBeUsed:
    """A place through which the value may go unseen, or a question that got no answer."""

    at: CodePlace
    line: int
    why: str


@dataclass(frozen=True)
class Uses:
    places: tuple[UsedAt, ...] = ()
    open: tuple[MayBeUsed, ...] = ()


class AskedServers:
    """Asks once for each declaration; a server that was started stays for the next item of its source."""

    def __init__(self, servers: Servers | None, definitions: Definitions) -> None:
        self._servers, self._definitions = servers, definitions
        self._open: dict[tuple[str, str], tuple[LanguageServer | None, str]] = {}
        self._found: dict[tuple[str, str, tuple[int, int] | None], Uses] = {}
        self._defined: dict[tuple[str, str], list[SymbolFact]] = {}

    def _server(self, source: str, language: str, files: Mapping[str, str]) -> tuple[LanguageServer | None, str]:
        if (source, language) not in self._open:
            if self._servers is None:
                self._open[source, language] = None, "the language servers are turned off"
            else:
                server = self._servers.open(source, language, dict(files), routes=False, values=True)
                told = [use for use in self._servers.uses() if (use.source, use.language) == (source, language)] if server is None else []
                self._open[source, language] = server, told[-1].reason or told[-1].state if told else "it did not start"
        return self._open[source, language]

    def _function(self, source: Source, commit: str, file: str, line: int) -> CodePlace:
        """The innermost function around the line; outside of any the class, else the file."""
        if (source.name, file) not in self._defined:
            try:
                self._defined[source.name, file] = one_per_name(self._definitions(source, commit, file))
            except FileNotFoundError:
                self._defined[source.name, file] = []
        around = [s for s in self._defined[source.name, file] if s.kind in ("function", "class") and s.line <= line <= s.line_end]
        if not around:
            return CodePlace(source.name, file, "", line, line)
        one = min(around, key=lambda s: (s.kind != "function", s.line_end - s.line, -s.line))
        return CodePlace(source.name, file, one.qualname, one.line, one.line_end, one.kind, signature=one.signature)

    def uses(self, source: Source, commit: str, files: Mapping[str, str], language: str, item: BodyField) -> Uses:
        key = source.name, item.file, item.named_at
        if key not in self._found:
            self._found[key] = self._ask(source, commit, files, language, item)
        return self._found[key]

    def _ask(self, source: Source, commit: str, files: Mapping[str, str], language: str, item: BodyField) -> Uses:
        def left(why: str) -> MayBeUsed:
            return MayBeUsed(self._function(source, commit, item.file, item.line), item.line, why)

        if item.named_at is None:
            return Uses(open=(left("its declaration gives no name to ask for"),))
        server, reason = self._server(source.name, language, files)
        if server is None:
            return Uses(open=(left(f"no {language} language server was asked: {reason}"),))
        found = server.if_empty(item.file, *item.named_at)
        places = [UsedAt(self._function(source, commit, p.file, p.row + 1), _RELS[p.does], p.row + 1, p.seen_row + 1, p.if_empty) for p in found.places]
        may = [MayBeUsed(self._function(source, commit, o.file, o.row + 1), o.row + 1, o.why) for o in found.open]
        return Uses(tuple(places), (*may, *map(left, found.unread)))

    def done(self) -> None:
        for server, _ in self._open.values():
            if server is not None and self._servers is not None:
                self._servers.done(server)
        self._open.clear()


__all__ = ["AskedServers", "Definitions", "MayBeUsed", "UsedAt", "Uses"]

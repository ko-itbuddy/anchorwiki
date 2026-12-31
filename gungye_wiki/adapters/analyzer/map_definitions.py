"""What the readers of `map.py` define in one file, for moving hand-written rows to the map's ids."""

from __future__ import annotations

from gungye_wiki.adapters.call_graph.reader import READERS
from gungye_wiki.adapters.route_map.source_tree import skip_reason, text_or_reason
from gungye_wiki.adapters.route_map.syntax import MissingParsers, require_parsers
from gungye_wiki.domain.code_facts import SymbolFact
from gungye_wiki.domain.model import Source
from gungye_wiki.ports.protocols import VersionControl


class MapDefinitions:
    def __init__(self, vcs: VersionControl) -> None:
        self.vcs = vcs
        self._readers = tuple(reader() for reader in READERS)  # no language server: definitions need none
        self._found: dict[tuple[str, str, str], tuple[SymbolFact, ...]] = {}

    def missing(self) -> str:
        try:
            require_parsers()
        except MissingParsers:
            return "uv run --extra map"
        return ""

    def reads(self, rel_path: str) -> bool:
        language, _ = skip_reason(rel_path, self._readers)
        return language not in ("", "typescript-config", "html")

    def definitions(self, src: Source, sha: str, rel_path: str) -> tuple[SymbolFact, ...]:
        key = (src.name, sha, rel_path)
        if key not in self._found:
            self._found[key] = self._read(src, sha, rel_path)
        return self._found[key]

    def _read(self, src: Source, sha: str, rel_path: str) -> tuple[SymbolFact, ...]:
        try:
            text, reason = text_or_reason(self.vcs.show(src, sha, rel_path).encode("utf-8"))
        except UnicodeDecodeError:
            return ()  # the map names the file
        if reason:
            return ()
        found = {
            symbol
            for reader in self._readers
            if reader.language(rel_path)
            for facts in reader.read(src.name, {rel_path: text})
            for symbol in facts.symbols
        }
        return tuple(sorted(found, key=lambda s: (s.line, s.qualname)))

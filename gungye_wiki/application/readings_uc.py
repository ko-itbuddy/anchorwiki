"""What one reader found in one source, kept on this machine for the next map.

A reader sees the files it wants, its settings and the answers of its language servers, and the
servers see only those files. So the same reader finds the same again as long as the files, the
settings, the tools and this program are the same, whatever else changed in the KB or the source.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, fields
from typing import Any

from gungye_wiki.domain.code_facts import FileFacts, RefFact, SymbolFact
from gungye_wiki.domain.model import canonical_json
from gungye_wiki.domain.route_map import Call, Gap, MapConfig, Nameless, Prefix, Registration, Route, Screen, Unread, Use
from gungye_wiki.ports.lsp import ServerUse
from gungye_wiki.ports.route_map import Readings, ReadResult

_PARTS = {"calls": Call, "routes": Route, "gaps": Gap, "unread": Unread, "uses": Use, "prefixes": Prefix,
          "registered": Registration, "screens": Screen, "nameless": Nameless}


@dataclass(frozen=True)
class Kept:
    """`found` is a ReadResult, or the facts of a reader of calls."""

    found: Any
    sites: int
    servers: tuple[ServerUse, ...]  # asked nothing this time


class Shelf:
    """The kept readings of one run. `full` takes none of them, but keeps what is read."""

    def __init__(self, store: Readings, pinned: Mapping[str, str], full: bool = False) -> None:
        self.store, self.pinned, self.full = store, pinned, full
        self._hashes: dict[tuple[str, str], str] = {}

    def key(self, source: str, name: str, version: str, languages: Sequence[str], files: Mapping[str, str], config: MapConfig | None) -> str:
        seen = []
        for path, text in sorted(files.items()):
            if (source, path) not in self._hashes:
                self._hashes[(source, path)] = hashlib.sha256(text.encode("utf-8")).hexdigest()
            seen.append([path, self._hashes[(source, path)]])
        settings: list[Any] = []
        if config is not None:  # the bindings of base addresses are used only when calls are joined
            own = config.source(source)
            queues = {b: t for b, t in {**config.bindings, **own.bindings}.items() if b.startswith("mq:")}
            settings = [own.prefix, dict(own.file_prefixes), {b: [t.server, t.prefix] for b, t in queues.items()}]
        tools = [name, version, {s: self.pinned.get(s, "") for s in languages}]
        return hashlib.sha256(canonical_json([self.store.program, tools, settings, seen]).encode("utf-8")).hexdigest()

    def take(self, source: str, name: str, key: str) -> Kept | None:
        data = None if self.full else self.store.get(source, name, key)
        if data is None:
            return None
        try:
            found: Any = (
                [_facts(x) for x in data["facts"]] if "facts" in data
                else ReadResult(excluded=[tuple(x) for x in data["excluded"]],
                                **{part: [_made(cls, x) for x in data[part]] for part, cls in _PARTS.items()}))
            uses = tuple(ServerUse(source, language, server, version, "used") for language, server, version in data["servers"])
            return Kept(found, int(data["sites"]), uses)
        except (KeyError, TypeError, ValueError):
            return None

    def keep(
        self, source: str, name: str, key: str, languages: Sequence[str], found: Any, sites: int,
        uses: Iterable[ServerUse], code: Collection[str],
    ) -> None:
        """Only what the pinned servers answered: parsing in their place is read again each time."""
        mine = [u for u in uses if u.source == source and u.language in languages]
        if any(u.state != "used" or u.reason or u.version != self.pinned.get(u.server, u.version) for u in mine):
            return
        if not isinstance(found, ReadResult) and any(f.unaccounted for f in found):
            return  # a miscount is read again, not repeated
        if code and languages and languages[0] not in {u.language for u in mine}:
            return
        data: dict[str, Any] = {"sites": sites, "servers": sorted({(u.language, u.server, u.version) for u in mine})}
        if isinstance(found, ReadResult):
            data["excluded"] = found.excluded
            data.update({part: [_flat(x) for x in getattr(found, part)] for part in _PARTS})
        else:
            data["facts"] = [
                [f.path, [_flat(s) for s in f.symbols], [_flat(r) for r in f.refs], f.error, f.doc, f.line_count,
                 f.calls_read, f.outside_by_server, f.outside_by_receiver, f.components_read, f.components_outside, f.receiver_lines]
                for f in found]
        self.store.put(source, name, key, data)


def _flat(item: Any) -> list[Any]:
    return [dict(v) if isinstance(v, Mapping) else v for v in (getattr(item, f.name) for f in fields(item))]


def _tuples(value: Any) -> Any:
    return tuple(_tuples(v) for v in value) if isinstance(value, list) else value


def _made(cls: type, values: list[Any]) -> Any:
    if len(values) != len(fields(cls)):
        raise ValueError(f"{cls.__name__} has other fields")
    return cls(*(_tuples(v) for v in values))


def _facts(item: list[Any]) -> FileFacts:
    path, symbols, refs, error, doc, *counts = item
    if len(counts) != 7:
        raise ValueError("FileFacts has other fields")
    counts[-1] = tuple(counts[-1])
    return FileFacts(
        path, tuple(_made(SymbolFact, s) for s in symbols), tuple(_made(RefFact, r) for r in refs), error, doc, *counts)

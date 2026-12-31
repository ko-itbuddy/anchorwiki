"""The index of each code source: what was read, at which commit, by which analyzers."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.code_files import map_reads, without_reader
from gungye_wiki.domain.code_map import excluded_places
from gungye_wiki.domain.index_type import INDEX
from gungye_wiki.domain.model import TOOL_CHECKED, Rows, Source, SourceUnreachableError, canonical_json
from gungye_wiki.domain.node_id import new_id
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.refuted import without_refuted
from gungye_wiki.domain.row_hash import row_key_for_row
from gungye_wiki.domain.writer_rules import FILLED, GAP, NONE, OPEN, attrs_of, writer_of
from gungye_wiki.ports.protocols import VersionControl, WorkspaceFS

_DRAWN_BY = {"extract": "tool", "agent": "model", "owner": "person"}
SERVER = "lsp."  # before the name of a language server among the analyzers
MAP_KINDS = ("requests", "routes", "calls")  # what the map reads; other commands list their own kinds
USE_KIND = "tables"  # what ddl.py reads: which code reads and writes a table
NESTED = "nested."  # before a kind among the inputs: read since nested paths are told apart
STALE = "stale"  # coverage of a kind that was last read when the source had other content
JOBS = "jobs"  # commit last processed by extract --jobs


def _pairs(text: str, separator: str) -> dict[str, str]:
    return dict(part.split(separator, 1) for part in text.split() if separator in part)


def index_inputs(attrs: Mapping[str, Any]) -> dict[str, str]:
    """What was read -> hash of what it depends on, from the attributes of an index row."""
    return _pairs(str(attrs.get("inputs", "")), "=")


def unresolved_count(index: Mapping[str, Any]) -> int:
    value = _pairs(attrs_of(index).get("coverage", ""), "=").get("unresolved", "")
    return int(value) if value.isdecimal() and len(value) < 20 else 0


def index_row(
    rows: Rows,
    vcs: VersionControl,
    src: Source,
    commit: str,
    analyzers: Mapping[str, str],
    coverage: Mapping[str, str],
    methods: Mapping[str, str] | None = None,
    inputs: Mapping[str, str] | None = None,
    unaccounted: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """The `source_index` row of a source read at `commit`.

    Two commands may read the same content with different analyzers: then both stay listed.
    Once the content differs, what the other one read is `stale` until it runs again.
    An analyzer with the version "" did not read it this time and is taken off the list.
    Files with calls that are nowhere stay named until the calls are counted again without one.
    """
    tree = vcs.blob_sha(src, commit, "")
    current = rows.get("node", (new_id(INDEX, src.name, ""),))
    old = attrs_of(current) if current else {}
    methods, inputs = methods or {}, dict(inputs or {})
    if vcs.has_nested(src, commit):
        inputs |= {NESTED + kind: "1" for kind in coverage}
    if old.get("tree") == tree:
        analyzers = {**_pairs(old["analyzers"], "@"), **analyzers}
        coverage = {**_pairs(old["coverage"], "="), **coverage}
        methods = {**_pairs(old.get("methods", ""), "="), **methods}
        prior = index_inputs(old)
        if "map" in inputs:
            prior = {k: v for k, v in prior.items() if not k.startswith("excluded.") or
                     (k.startswith("excluded.receiver.") and "calls" not in inputs)}
        inputs = {**prior, **inputs}
    else:
        coverage = {**dict.fromkeys(_pairs(old.get("coverage", ""), "="), STALE), **coverage}
        if (last_jobs := index_inputs(old).get(JOBS)) and JOBS not in inputs:
            inputs[JOBS] = last_jobs
    attrs = {
        "source": src.name,
        "commit": commit,
        "tree": tree,
        "analyzers": " ".join(f"{k}@{v}" for k, v in sorted(analyzers.items()) if v),
        "coverage": " ".join(f"{k}={v}" for k, v in sorted(coverage.items())),
    }
    if methods:
        attrs["methods"] = " ".join(f"{k}={v}" for k, v in sorted(methods.items()))
    if inputs:
        attrs["inputs"] = " ".join(f"{k}={v}" for k, v in sorted(inputs.items()))
    lost = canonical_json(dict(unaccounted)) if unaccounted else ""
    if unaccounted is None:
        lost = old.get("unaccounted", "")
    if lost:
        attrs["unaccounted"] = lost
    if current and {**old, "commit": commit} == attrs:
        return current  # nothing new was read: a commit that did not touch the source changes no row
    return {
        "id": new_id(INDEX, src.name, ""),
        "type": INDEX,
        "label": src.name,
        "summary": "",
        "attrs_json": canonical_json(attrs),
        "origin": "extract",
        "confidence": TOOL_CHECKED,
    }


def indexed_tree(rows: Rows, source: str) -> str:
    """The content of the source when it was last read, "" when it never was."""
    current = rows.get("node", (new_id(INDEX, source, ""),))
    return str(attrs_of(current).get("tree", "")) if current else ""


def map_was_drawn(rows: Rows) -> bool:
    """Whether `map.py` has read a source: only then its row names the inputs of a map."""
    return any("map" in index_inputs(attrs_of(n)) for n in rows.table("node") if n["type"] == INDEX)


def unaccounted_calls(rows: Rows) -> list[str]:
    """What the map lost by a miscount of its own, one entry for each file."""
    return [
        f"{attrs['source']}: {path}: {count} calls read but not accounted for"
        for node in rows.table("node") if node["type"] == INDEX and (attrs := attrs_of(node)).get("unaccounted")
        for path, count in sorted(json.loads(attrs["unaccounted"]).items())
    ]


def calls_are_mapped(rows: Rows, vcs: VersionControl, src: Source, commit: str) -> bool:
    """The map has read the calls of exactly this content; extraction knows no better."""
    current = rows.get("node", (new_id(INDEX, src.name, ""),))
    old = attrs_of(current) if current else {}
    return "calls" in _pairs(old.get("methods", ""), "=") and old["tree"] == vcs.blob_sha(src, commit, "")


def mixed_up(attrs: Mapping[str, str], kinds: Iterable[str] | None = None) -> list[str]:
    """Kinds of a source with nested paths for which one file has the text of another."""
    known, coverage = _pairs(attrs.get("inputs", ""), "="), _pairs(attrs.get("coverage", ""), "=")
    return sorted(
        k for k, state in coverage.items() if state != STALE and NESTED + k not in known and (kinds is None or k in kinds)
    )


def up_to_date(rows: Rows, source: str, tree: str, inputs: Mapping[str, str], nested: bool = False) -> bool:
    """Reading `source` again would give what is stored: same content, same tools, same settings.

    What parsing read in place of a server is always read again; the server may be back.
    """
    current = rows.get("node", (new_id(INDEX, source, ""),))
    old = attrs_of(current) if current else {}
    if old.get("tree") != tree or not inputs.items() <= _pairs(old.get("inputs", ""), "=").items():
        return False
    if nested and mixed_up(old, MAP_KINDS) or old.get("unaccounted"):
        return False
    coverage, methods = _pairs(old["coverage"], "="), _pairs(old.get("methods", ""), "=")
    return not any(coverage.get(k) == STALE or methods.get(k) in ("parse", "mixed") for k in MAP_KINDS)


@dataclass(frozen=True)
class SourceStatus:
    source: str
    branch: str
    tip: str = ""  # latest commit of the source
    indexed: str = ""  # commit the index was made at; "" = never indexed
    behind: bool = False  # the content changed between `indexed` and `tip`
    analyzers: dict[str, str] = field(default_factory=dict)
    coverage: dict[str, str] = field(default_factory=dict)
    methods: dict[str, str] = field(default_factory=dict)  # kind -> server | mixed | parse | none
    links: int = 0
    calls: int = 0  # relations inside the source
    components: int = 0  # relations from a part of the source to a component that it shows
    open_gaps: dict[str, int] = field(default_factory=dict)  # reason -> rows; uncertain calls are counted one by one
    excluded: dict[str, list[str]] = field(default_factory=dict)
    drawn_by: dict[str, int] = field(default_factory=dict)  # tool | model | person -> relations
    unreviewed: int = 0  # relations of a model or a person that did not pass review (yet)
    error: str = ""  # the tip could not be read
    mixed: tuple[str, ...] = ()  # kinds that were read from the wrong files
    not_read: dict[str, str] = field(default_factory=dict)  # code file -> its language, which no reader understands
    own_reader: str = ""  # the program of the user that reads it, in the words of kb.toml
    left_out: int = 0  # files that Gungye Wiki could read, of a source that a program of the user reads
    cited: bool = False  # some row that is not refuted has its evidence there

    @property
    def problem(self) -> str:
        """Why nothing can be said about this source; "" when it is indexed."""
        if self.error:
            return f"{self.source}: cannot read its latest commit ({self.error})"
        if self.own_reader and not self.cited:
            return f"{self.source}: kb.toml [own_reader] says that it is read by {self.own_reader!r}, and no row cites it"
        if not self.indexed and not self.own_reader:
            return f"{self.source}: not indexed"
        if self.mixed and not self.own_reader:
            return (
                f"{self.source}: {', '.join(self.mixed)} read by a version that mixed up files whose path"
                " repeats the name of the source folder"
            )
        return ""

    def without(self, kinds: Iterable[str]) -> bool:
        """No command has read these kinds of it: not only is what was read an older state."""
        return not self.indexed or any(kind not in self.coverage for kind in kinds)

    @property
    def parsed(self) -> bool:
        """Parsing stood in for a language server, for all of it or a part."""
        return bool({"parse", "mixed"} & set(self.methods.values()))

    def other_versions(self, pinned: Mapping[str, str]) -> list[str]:
        """Language servers that read it in another version than the pinned one."""
        found = []
        for name, version in self.analyzers.items():
            wanted = pinned.get(name.removeprefix(SERVER)) if name.startswith(SERVER) else version
            if version != wanted:
                found.append(f"{self.source}: read by {name}@{version}, pinned {wanted or 'nowhere'}")
        return found

    @property
    def lag(self) -> str:
        """What changed since the source was indexed; "" when the index is up to date, or a program of the user reads it."""
        if self.own_reader:
            return ""
        if self.behind:
            return f"{self.source}: indexed at {self.indexed[:7]}, but its files changed up to {self.tip[:7]}"
        if stale := [kind for kind, state in self.coverage.items() if state == STALE]:
            return f"{self.source}: its files changed after {', '.join(stale)} were read"
        if self.methods and "calls" not in self.methods:
            return f"{self.source}: the calls inside it were not read"
        return ""


def code_index_ids(pack: Pack, sources: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """id of the index row that a read of it leaves -> name, of the code sources."""
    return {new_id(INDEX, str(s["name"]), ""): str(s["name"]) for s in sources
            if (spec := pack.evidence_kinds.get(str(s["kind"]))) is not None and spec.adapter == "code"}


def never_read(store: Any, pack: Pack, sources: Iterable[Mapping[str, Any]]) -> list[str]:
    """The code sources that no run of extract.py or map.py has left an index of; each is looked up by its key."""
    if INDEX not in pack.node_types:
        return []
    ids = code_index_ids(pack, sources)
    found = {n["id"] for n in store.neighbours(list(ids), depth=0)[0]} if ids else set()
    return sorted(name for node_id, name in ids.items() if node_id not in found)


def source_status(
    rows: Rows, pack: Pack, vcs: VersionControl, fs: WorkspaceFS, kb_dir: str, unreached: Mapping[str, str] | None = None,
    own_reader: Mapping[str, str] | None = None,
) -> list[SourceStatus]:
    """One entry for each registered code source, computed now; only the index itself is stored.
    `unreached` are sources that must not be opened, with the reason."""
    first = {e["row_key"]: str(e["source"]) for e in rows.table("evidence") if int(e["seq"]) == 1}
    sound = without_refuted(rows).table("edge")
    links, calls, components = (
        Counter(first.get(f"edge:{e['src']}|{e['rel']}|{e['dst']}") for e in sound if e["rel"] in rels)
        for rels in (("requests",), ("calls", "overrides"), ("uses_component",))
    )
    cited = {str(e["source"]) for e in without_refuted(rows).table("evidence")} if own_reader else set()
    indexes: dict[str, dict[str, Any]] = {}
    gaps: dict[str, Counter[str]] = {}
    unreviewed: Counter[str] = Counter()
    for node in rows.table("node"):
        if node["type"] == INDEX:
            attrs = attrs_of(node)
            indexes[attrs["source"]] = attrs
        elif node["type"] == GAP:
            attrs = attrs_of(node)
            count = gaps.setdefault(first.get(f"node:{node['id']}", ""), Counter())
            if attrs["reason"] in ("call-unresolved", "component-unresolved"):
                count[attrs["reason"]] += attrs["waits"]
            elif attrs["reason"] == "call-ambiguous":  # one of the calls counted above
                count["call-unresolved"] -= attrs["waits"] if attrs["state"] in (FILLED, NONE) else 0
                if attrs["state"] == NONE:
                    unreviewed[first.get(f"node:{node['id']}", "")] += node["confidence"] != "confirmed"
            elif attrs["state"] == OPEN:
                count[attrs["reason"]] += 1
    drawn: dict[str, Counter[str]] = {}
    in_force = {a.get("filled_by") for n in rows.table("node") if n["type"] == GAP and (a := attrs_of(n))["state"] == FILLED}
    for edge in sound:
        key = row_key_for_row("edge", edge)
        if writer_of(rows, pack, "edge", edge) != "tool" or (edge["origin"] == "agent" and key not in in_force):
            continue  # what a model wrote counts while it fills its gap
        name = first.get(key, "")
        drawn.setdefault(name, Counter())[_DRAWN_BY[edge["origin"]]] += 1
        unreviewed[name] += edge["origin"] != "extract" and edge["confidence"] != "confirmed"

    found: list[SourceStatus] = []
    for raw in own_sources(rows.table("source")):
        if pack.adapter_of(raw["kind"]) != "code":
            continue
        name = str(raw["name"])
        found.append(replace(
            _state_now(raw, indexes.get(name, {}), vcs, fs, kb_dir, (unreached or {}).get(name, ""), own := (own_reader or {}).get(name, "")),
            links=links[name],
            calls=calls[name],
            components=components[name],
            open_gaps={k: n for k, n in sorted(gaps.get(name, Counter()).items()) if n > 0},
            drawn_by={k: drawn.get(name, Counter())[k] for k in ("tool", "model", "person")},
            unreviewed=unreviewed[name],
            own_reader=own,
            cited=name in cited,
        ))
    return found


def _state_now(raw: Mapping[str, Any], index: Mapping[str, Any], vcs: VersionControl, fs: WorkspaceFS, kb_dir: str, error: str = "", own_reader: str = "") -> SourceStatus:
    """Of one code source: its index (empty: never read) beside its latest commit, without what is counted over all rows."""
    src = resolve_source(raw, kb_dir, fs)
    tip = tree = ""
    mixed: list[str] = []
    not_read: dict[str, str] = {}
    left_out = 0
    try:
        if not error:
            tip = vcs.head(src)
            tree = vcs.blob_sha(src, tip, "")
            files = vcs.list_files(src, tip)
            not_read = without_reader(files)
            left_out = sum(map(map_reads, files)) if own_reader else 0
    except (RuntimeError, OSError) as exc:
        error = str(exc)
    if index and not error and (kinds := mixed_up(index)):
        try:
            mixed = kinds if vcs.has_nested(src, index["commit"]) else []
        except (RuntimeError, OSError):
            mixed = kinds if vcs.has_nested(src, tip) else []  # that commit is not here any more
    return SourceStatus(
        source=src.name,
        branch=src.main_branch or "HEAD",
        tip=tip,
        indexed=index.get("commit", ""),
        behind=bool(index) and not error and index["tree"] != tree,
        analyzers=_pairs(index.get("analyzers", ""), "@"),
        coverage={kind: "partial" if not_read and state == "full" and kind != "ddl" else state for kind, state in _pairs(index.get("coverage", ""), "=").items()},
        methods=_pairs(index.get("methods", ""), "="),
        excluded=excluded_places(index_inputs(index)),
        error=error,
        mixed=tuple(mixed),
        not_read=not_read,
        left_out=left_out,
    )


def states_now(store: Any, pack: Pack, sources: Iterable[Mapping[str, Any]], vcs: VersionControl, fs: WorkspaceFS, kb_dir: str) -> list[SourceStatus]:
    """How far each of these code sources was read; every index is looked up by its key and nothing is counted."""
    code = [raw for raw in sources if pack.adapter_of(str(raw["kind"])) == "code"]
    ids = code_index_ids(pack, code) if INDEX in pack.node_types else {}
    indexes = {ids[str(n["id"])]: attrs_of(n) for n in store.neighbours(list(ids), depth=0)[0]} if ids else {}

    def state(raw: Mapping[str, Any]) -> SourceStatus:
        index = indexes.get(str(raw["name"]), {})
        try:
            return _state_now(raw, index, vcs, fs, kb_dir)
        except SourceUnreachableError as exc:  # one that is away must not end a question about the others
            return _state_now(raw, index, vcs, fs, kb_dir, str(exc) or "unreachable")

    return [state(raw) for raw in code]

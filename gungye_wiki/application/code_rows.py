"""Compute the code rows of a KB from its sources (no writing to disk)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from typing import Any

from gungye_wiki.domain.code_files import first_code
from gungye_wiki.domain.code_facts import FileFacts
from gungye_wiki.domain.extraction import Candidate, code_candidates
from gungye_wiki.domain.model import Anchor, DriftStatus, Locator, Rows, Source
from gungye_wiki.domain.node_id import evidence_by_key, is_code_evidence
from gungye_wiki.domain.not_seen import why_unreadable
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.path_pattern import path_matches
from gungye_wiki.domain.row_hash import compute_row_sha256, format_row_key, row_key_for_row
from gungye_wiki.domain.signatures import carried
from gungye_wiki.domain.writer_rules import attrs_of
from gungye_wiki.domain.screen_titles import buttons_of, titles_of, with_titles
from gungye_wiki.ports.protocols import CodeAnalyzer, EvidenceAdapter, VersionControl

_BUILT_IN_KINDS = frozenset({"function", "class", "module"})


@dataclass(frozen=True)
class SourceRead:
    """What extraction read of one source, for its index."""

    source: Source
    commit: str
    analyzers: dict[str, str]
    coverage: dict[str, str]


@dataclass
class CodeRows:
    made: set[str] = field(default_factory=set)  # row keys extraction found, written or not
    nodes: int = 0
    edges: int = 0
    parsed: int = 0
    unresolved: int = 0
    redefined: int = 0
    unparsed: list[str] = field(default_factory=list)
    unread: list[tuple[str, str, str]] = field(default_factory=list)  # (source, file, why): not text
    downgraded: list[str] = field(default_factory=list)
    stranded: list[str] = field(default_factory=list)
    read: list[SourceRead] = field(default_factory=list)
    without_code: dict[str, str] = field(default_factory=dict)  # sources with nothing to extract -> a code file, when the pack takes no code at all
    nothing_read: dict[str, str] = field(default_factory=dict)  # source -> why no fact came from it
    tables_only: list[str] = field(default_factory=list)  # the same, and their table definitions are for the map to read


def analyze_source(src: Source, sha: str, files: list[str], analyzers: dict[str, CodeAnalyzer]) -> list[FileFacts]:
    """Python files go to the syntax tree, plus the pack's own definition rules; the rest to regex."""
    python = [f for f in files if f.endswith(".py")]
    others = [f for f in files if not f.endswith(".py")]
    facts = {f.path: f for f in analyzers["python"].analyze(src, sha, python)} if python else {}
    for extra in analyzers["rules"].analyze(src, sha, python) if python else []:
        own = tuple(s for s in extra.symbols if s.kind not in _BUILT_IN_KINDS)
        if own and not facts[extra.path].error:
            facts[extra.path] = replace(facts[extra.path], symbols=facts[extra.path].symbols + own)
    for item in analyzers["rules"].analyze(src, sha, others) if others else []:
        facts[item.path] = item
    return [facts[f] for f in files]


class _Writer:
    """Upsert extracted rows without overwriting what a person or a reviewer stands behind."""

    def __init__(
        self, working: Rows, pack: Pack, adapter: EvidenceAdapter, result: CodeRows, keep: frozenset[str]
    ) -> None:
        self.rows, self.pack, self.adapter, self.result = working, pack, adapter, result
        self.keep = keep
        self.evidence = evidence_by_key(working)
        self.reviews: dict[str, set[str]] = {}
        for review in working.table("review"):
            self.reviews.setdefault(str(review["row_key"]), set()).add(str(review["row_sha256"]))

    def _outdated(self, src: Source, key: str) -> bool:
        first = next((e for e in self.evidence.get(key, []) if int(e["seq"]) == 1), None)
        if first is None or first["source"] != src.name or not is_code_evidence(first, self.pack):
            return False
        locator = Locator(kind="code", data=json.loads(first["locator_json"]))
        anchor = Anchor(kind="code", data=json.loads(first["anchor_json"]))
        return self.adapter.is_current(src, locator, anchor).status in (DriftStatus.CHANGED, DriftStatus.GONE)

    def put(self, src: Source, table: str, row: dict[str, Any], evidence: dict[str, Any] | None) -> None:
        key = row_key_for_row(table, row)
        self.result.made.add(key)
        current = self.rows.get(table, tuple(key.split(":", 1)[1].split("|")))
        if current is not None:
            if key in self.keep:
                # A migration does not rewrite reviewed wording, even when the source moved on.
                if evidence is not None and self._outdated(src, key):
                    self.rows.upsert(table, dict(current, confidence="heuristic"))
                    self.result.downgraded.append(key)
                return
            if current.get("origin") != "extract":
                return
            reviewed = bool(self.reviews.get(key)) and compute_row_sha256(
                table, current, self.evidence.get(key, [])
            ) in self.reviews[key]
            if current["confidence"] == "confirmed" or reviewed:
                if evidence is None or not self._outdated(src, key):
                    return
                self.result.downgraded.append(key)
        if current is not None and row.get("type") == "module":
            row = with_titles(row, titles_of(current), buttons_of(current))  # the map reads them
        if current is not None and table == "node" and not str(attrs_of(row).get("path", "")).endswith(".py"):
            row = carried(row, current)  # only the map reads the signature of this language
        self.rows.upsert(table, row)
        if evidence is not None:
            self.rows.upsert("evidence", evidence)


def _not_text(vcs: VersionControl, src: Source, sha: str, path: str) -> str:
    """Why the file is no text, or "" when it can be read."""
    try:
        vcs.show(src, sha, path)
    except UnicodeDecodeError as exc:
        return why_unreadable(exc)
    except (OSError, RuntimeError, ValueError):
        pass  # it stays with the files that could not be parsed
    return ""


def extract_code_rows(
    working: Rows,
    pack: Pack,
    sources: list[Source],
    vcs: VersionControl,
    adapter: EvidenceAdapter,
    analyzers: dict[str, CodeAnalyzer],
    keep: frozenset[str] = frozenset(),
    mapped: frozenset[str] = frozenset(),
) -> CodeRows:
    """Upsert into `working` the code rows of `sources` (git sources of the `code` adapter).

    The calls of the sources in `mapped` were read by the map with a language server and stay.
    """
    result = CodeRows()
    globs = [g for r in pack.extractors if r.source_kind == "code" for g in r.globs]
    writer = _Writer(working, pack, adapter, result, keep)
    chunks: dict[tuple[str, str, str], str] = {}
    for chunk in working.table("chunk"):
        locator = json.loads(chunk["locator_json"])
        if locator.get("path") and locator.get("symbol"):
            chunks[(chunk["source"], str(locator["path"]), str(locator["symbol"]))] = chunk["chunk_id"]
    present: dict[str, set[str]] = {}

    for src in sources:
        sha = vcs.head(src)
        files = vcs.list_files(src, sha)
        present[src.name] = set(files)
        matched = [f for f in files if any(path_matches(f, g) for g in globs)]
        facts = analyze_source(src, sha, matched, analyzers)
        found = code_candidates(src.name, facts, pack)
        result.parsed += sum(1 for f in facts if not f.error)
        result.unresolved += found.unresolved
        result.redefined += found.redefined
        for path in found.unparsed:
            if why := _not_text(vcs, src, sha, path):
                result.unread.append((src.name, path, why))
            else:
                result.unparsed.append(f"{src.name}:{path}")
        if any(not f.error for f in facts):
            used = {"python" if f.path.endswith(".py") else "rules" for f in facts}
            # `full` is claimed only when every call was resolved and every file was read.
            whole = used == {"python"} and not found.unresolved and not found.unparsed
            result.read.append(
                SourceRead(
                    src,
                    sha,
                    {analyzers[name].name: analyzers[name].version for name in sorted(used)},
                    {**({} if src.name in mapped else {"calls": "full" if whole else "partial" if "python" in used else "none"}),
                     **({"unresolved": str(found.unresolved)} if "python" in used else {})},
                )
            )

        elif not files:  # the folder may be a wrong one
            result.nothing_read[src.name] = f"no file of its folder is in commit {sha[:12]}; commit them, or correct the folder"
        elif (code_file := first_code(files)) and globs:
            result.nothing_read[src.name] = (
                f"no extractor of pack {pack.name!r} takes its code, as {code_file}" if not matched else f"no file that the pack takes could be read, as {matched[0]}")
        else:
            if src.settings.get("ddl") is not None:
                result.tables_only.append(src.name)
            else:
                result.without_code[src.name] = code_file
                result.read.append(SourceRead(src, sha, {}, {} if src.name in mapped else {"calls": "none"}))

        def evidence_row(key: str, candidate: Candidate) -> dict[str, Any]:
            locator = Locator(kind="code", data=candidate.locator)
            anchor = adapter.anchor(src, Locator(kind="code", data={**candidate.locator, "commit": sha}))
            return {
                "row_key": key,
                "seq": 1,
                "kind": src.kind,
                "source": src.name,
                "locator_json": locator.to_json(),
                "anchor_json": anchor.to_json(),
            }

        for candidate in found.nodes:
            node = candidate.row
            writer.put(src, "node", node, evidence_row(format_row_key("node", (node["id"],)), candidate))
            result.nodes += 1
            chunk_id = chunks.get((src.name, candidate.source_path, candidate.locator["symbol"]))
            if chunk_id:
                link = {"chunk_id": chunk_id, "node_id": node["id"], "origin": "extract", "confidence": "heuristic"}
                writer.put(src, "chunk_node", link, None)

        for candidate in found.edges:
            edge = candidate.row
            spec = pack.rels.get(edge["rel"])
            first, second = working.get("node", (edge["src"],)), working.get("node", (edge["dst"],))
            if edge["rel"] == "calls" and src.name in mapped:
                continue
            if spec is None or first is None or second is None or not spec.allows(first["type"], second["type"]):
                continue
            key = format_row_key("edge", (edge["src"], edge["rel"], edge["dst"]))
            writer.put(src, "edge", edge, evidence_row(key, candidate))
            result.edges += 1

    result.stranded = _stranded(working, pack, present)
    return result


def _stranded(rows: Rows, pack: Pack, present: dict[str, set[str]]) -> list[str]:
    """Nodes of a vanished file that hand-written or reviewed rows still depend on."""
    evidence = evidence_by_key(rows)
    gone = set()
    for node in rows.table("node"):
        first = next(iter(evidence.get(format_row_key("node", (node["id"],)), [])), None)
        if "/" not in node["id"] or first is None or first["source"] not in present:
            continue
        if is_code_evidence(first, pack) and json.loads(first["locator_json"]).get("path") not in present[first["source"]]:
            gone.add(node["id"])
    if not gone:
        return []
    reviewed = {r["row_key"] for r in rows.table("review")}
    needed = {
        n["id"]
        for n in rows.table("node")
        if n["id"] in gone and (n["origin"] != "extract" or row_key_for_row("node", n) in reviewed)
    }
    for table, columns in (("edge", ("src", "dst")), ("node_concept", ("node_id",)), ("chunk_node", ("node_id",))):
        for row in rows.table(table):
            if table == "node_concept" or row["origin"] != "extract" or row_key_for_row(table, row) in reviewed:
                needed.update(row[c] for c in columns if row[c] in gone)
    return sorted(needed)

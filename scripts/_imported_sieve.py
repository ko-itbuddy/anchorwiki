"""Read-only wiring for the imported relation sieve."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from gungye_wiki.adapters.call_graph.plain_code import without_comments
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.imported import imported_from
from gungye_wiki.domain.imported_sieve import CLASSES, Edge, Import, Site, Sieve, names, summary
from gungye_wiki.domain.model import Rows, Source
from gungye_wiki.domain.node_id import evidence_by_key, is_code_evidence, new_id, old_form_nodes, place_of, source_of
from gungye_wiki.domain.qualified_name import last
from gungye_wiki.domain.redaction import mask_tree
from gungye_wiki.domain.refuted import refuted_rows
from gungye_wiki.domain.row_hash import format_row_key, row_key_for_row
from gungye_wiki.domain.writer_rules import attrs_of
from scripts._wiring import KBContext, make_vcs_by_kind


def _site(proof: Mapping[str, Any]) -> Site:
    at = json.loads(proof["locator_json"])
    return Site(str(proof["source"]), str(at.get("path") or ""), int(at.get("line_start") or at.get("line") or 0))


def _sites(proofs: Iterable[dict[str, Any]], ctx: KBContext) -> tuple[Site, ...]:
    return tuple(sorted({site for proof in proofs if is_code_evidence(proof, ctx.pack)
                         and (site := _site(proof)).path and site.line > 0}))


def _explicit_group(raw: Mapping[str, Any]) -> str:
    ddl = json.loads(raw.get("settings_json") or "{}").get("ddl")
    group = ddl.get("group") if isinstance(ddl, dict) else None
    return group if isinstance(group, str) else ""


def _node_source(node: str, evidence: Mapping[str, list[dict[str, Any]]]) -> str:
    sources = {str(proof["source"]) for proof in evidence.get(format_row_key("node", (node,)), [])}
    return source_of(node) or (next(iter(sources)) if len(sources) == 1 else "")


def _aliases(ctx: KBContext, rows: Rows, nodes: Mapping[str, dict[str, Any]]) -> dict[str, str]:
    aliases = {}
    for node, proof in old_form_nodes(rows, ctx.pack).items():
        site = _site(proof)
        symbol = str(attrs_of(nodes[node]).get("symbol") or "")
        aliases[node] = new_id(str(nodes[node]["type"]), site.source, site.path, symbol)
    return aliases


class CurrentCode:
    def __init__(self, vcs: GitVersionControl, sources: Mapping[str, Source]) -> None:
        self.vcs, self.sources = vcs, sources
        self.commits: dict[str, str] = {}
        self.files: dict[tuple[str, str], tuple[str | None, bool]] = {}
        self.lines: dict[tuple[str, str], list[str]] = {}

    def file(self, source: str, path: str) -> tuple[str | None, bool]:
        """Current text and whether Git could establish that the file is absent."""
        key = source, path
        if key not in self.files:
            self.files[key] = self._read(source, path)
        return self.files[key]

    def _read(self, source: str, path: str) -> tuple[str | None, bool]:
        if (src := self.sources.get(source)) is None:
            return None, False
        try:
            if source not in self.commits:
                self.commits[source] = self.vcs.head(src)
            commit = self.commits[source]
            if commit:
                try:
                    return self.vcs.show(src, commit, path), False
                except FileNotFoundError:
                    return None, not self.vcs.exists(src, commit, path)
        except (OSError, RuntimeError, ValueError):
            pass
        return None, False

    def line(self, site: Site) -> str:
        key = site.source, site.path
        if key not in self.lines:
            text, _ = self.file(*key)
            self.lines[key] = without_comments(site.path, text, imports=False).splitlines() if text is not None else []
        lines = self.lines[key]
        return lines[site.line - 1] if 0 < site.line <= len(lines) else ""

    def missing(self, node: str, defined: bool) -> bool:
        if not defined:
            return True
        if (place := place_of(node)) is None:
            return False
        _, source, path, symbol = place
        text, missing = self.file(source, path)
        return missing or (text is not None and bool(symbol) and not names(text, last(symbol)))


def findings(ctx: KBContext, *, offline: bool = False) -> list[dict[str, Any]]:
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        stored = unit.everything()
    rows = ctx.peers.readable(stored) if ctx.peers else stored
    evidence = evidence_by_key(rows)
    imported = {
        key: tool for key, proofs in evidence.items() if key.startswith("edge:") and (tool := imported_from(proofs))
    }
    if not imported:
        return []
    nodes = {str(node["id"]): node for node in rows.table("node")}
    aliases = _aliases(ctx, rows, nodes)
    tools, imports = [], []
    refuted = refuted_rows(rows)
    for row in rows.table("edge"):
        key = row_key_for_row("edge", row)
        src, rel, dst = str(row["src"]), str(row["rel"]), str(row["dst"])
        edge: Edge = aliases.get(src, src), rel, aliases.get(dst, dst)
        proofs = evidence.get(key, [])
        if row["origin"] == "extract" and key not in refuted:
            tools.append((edge, _sites(proofs, ctx)))
        elif row["origin"] != "extract" and row["confidence"] == "heuristic" and (importer := imported.get(key)):
            imports.append((key, importer, edge, dst, _sites(proofs, ctx)))
    if not imports:
        return []
    raw_sources = own_sources(rows.table("source"))
    groups = {raw["name"]: _explicit_group(raw) for raw in raw_sources}
    unavailable = set(ctx.unseen()) | set(ctx.unreached) if not offline else set()
    sources = {
        raw["name"]: resolve_source(raw, str(ctx.kb_dir), ctx.fs) for raw in raw_sources
        if not offline and raw["name"] not in unavailable and raw["kind"] == "code"
    }
    code = CurrentCode(make_vcs_by_kind(ctx.kb_dir)["code"], sources)
    sieve = Sieve(tools)
    found = []
    for key, tool, edge, original_dst, sites in imports:
        src, _, dst = edge
        node = nodes.get(original_dst, {})
        attrs = attrs_of(node) if node else {}
        target = last(str(attrs.get("symbol") or node.get("label") or ""))
        source = _node_source(src, evidence)
        cited = {site.source for site in sites}
        if not source and len(cited) == 1:
            source = next(iter(cited))
        target_source = _node_source(dst, evidence)
        item = Import(edge, sites, target, groups.get(source, ""), groups.get(target_source, ""))
        category = sieve.classify(item, code.line, lambda: code.missing(dst, bool(node)))
        found.append({
            "row_key": key, "imported_from": tool, "class": category,
            "places": [{"source": site.source, "place": f"{site.path}:{site.line}"} for site in sites],
        })
    return mask_tree(sorted(found, key=lambda item: item["row_key"]))


def counts(rows: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    by_class = Counter(row["class"] for row in rows)
    return {name: by_class[name] for name in CLASSES}


def print_findings(ctx: KBContext, only: str | None, *, as_json: bool) -> None:
    rows = findings(ctx)
    totals = counts(rows)
    selected = [row for row in rows if not only or row["class"] == only]
    if as_json:
        print(json.dumps({"counts": totals, "rows": selected}, ensure_ascii=False))
        return
    print(summary(totals))
    for row in selected:
        places = ", ".join(f"{site['source']} {site['place']}" for site in row["places"])
        print(f"  {row['class']} {row['row_key']}" + (f" {places}" if places else ""))

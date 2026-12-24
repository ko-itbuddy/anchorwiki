"""The gaps a model may fill: list them, and prepare the write that fills one.

A map leaves many uncertain calls. They are not rows: `draw_map` keeps them in
`<kb>/.state/open-calls.json` on this machine, each with a stable gap id and its candidates, and
the gap becomes a row in the same write as the relation that fills it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from kagkit.application.db_kb_uc import ddl_setting
from kagkit.application.index_uc import INDEX, SourceStatus, index_inputs
from kagkit.application.map_write_uc import call_gap_changes
from kagkit.application.gateway import same_place
from kagkit.application.proof_uc import CitedCode, call_problem, none_problem
from kagkit.application.sources import own_sources, resolve_source
from kagkit.domain.code_map import CodePlace, OpenCall
from kagkit.domain.earlier_answers import answered_before
from kagkit.domain.model import Change, Rows, Source, canonical_json
from kagkit.domain.node_id import evidence_by_key, new_id, source_of
from kagkit.domain.pack_schema import Pack
from kagkit.domain.row_hash import format_row_key, latest_verdicts, parse_row_key
from kagkit.domain.table_access import EITHER, READ, WRITE, asks_for
from kagkit.domain.writer_rules import GAP, OPEN, attrs_of
from kagkit.ports.protocols import EvidenceAdapter, VersionControl, WorkspaceFS

LIST_REL = ".state/open-calls.json"
_FORMAT = 1


@dataclass(frozen=True)
class OpenCalls:
    """The uncertain calls of one source, true for one content read by one set of tools."""

    commit: str
    tree: str
    inputs: str  # hash of the readers and servers, as in the index row
    calls: Mapping[str, OpenCall] = field(default_factory=dict)  # gap id -> call


def save_open_calls(fs: WorkspaceFS, kb_dir: str, read: Mapping[str, OpenCalls], sources: Sequence[str]) -> None:
    """Replace the lists of the sources in `read`; drop those of sources no longer registered."""
    kept = {n: x for n, x in load_open_calls(fs, kb_dir).items() if n in sources}
    data: dict[str, Any] = {}
    for name, found in sorted({**kept, **read}.items()):
        places: dict[CodePlace, int] = {}

        def at(place: CodePlace) -> int:
            return places.setdefault(place, len(places))

        items = [
            [key, at(c.at), c.line, c.line_end, c.name, [at(p) for p in c.candidates], c.waits, c.tool]
            for key, c in sorted(found.calls.items())
        ]
        data[name] = {
            "commit": found.commit, "tree": found.tree, "inputs": found.inputs, "calls": items,
            "places": [[p.path, p.qualname, p.line, p.line_end, p.kind, p.signature] for p in places],
        }
    fs.mkdir(fs.join_path(kb_dir, ".state"))
    fs.replace_text(fs.join_path(kb_dir, LIST_REL), canonical_json({"format": _FORMAT, "sources": data}) + "\n")


def load_open_calls(fs: WorkspaceFS, kb_dir: str) -> dict[str, OpenCalls]:
    """What this machine knows; nothing when the file is missing, broken or of another format."""
    try:
        data = json.loads(fs.read_text(fs.join_path(kb_dir, LIST_REL)))
        if data["format"] != _FORMAT:
            return {}
        found = {}
        for name, item in data["sources"].items():
            places = [CodePlace(name, path, qualname, line, line_end, kind, signature="".join(said))
                      for path, qualname, line, line_end, kind, *said in item["places"]]
            calls = {
                key: OpenCall(places[at], line, line_end, called, tuple(places[i] for i in among), waits, tool)
                for key, at, line, line_end, called, among, waits, tool in item["calls"]
            }
            found[name] = OpenCalls(item["commit"], item["tree"], item["inputs"], calls)
        return found
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return {}


def usable_calls(rows: Rows, known: Mapping[str, OpenCalls]) -> tuple[dict[str, OpenCalls], list[str]]:
    """(lists that belong to the stored map, sources whose list is missing or of another state)."""
    good: dict[str, OpenCalls] = {}
    lost: list[str] = []
    for node in rows.table("node"):
        if node["type"] != INDEX:
            continue
        attrs = attrs_of(node)
        inputs = index_inputs(attrs).get("calls")
        if inputs is None:
            continue  # its calls were never read; the status says so
        found = known.get(attrs["source"])
        if found is not None and (found.tree, found.inputs) == (attrs["tree"], inputs):
            good[attrs["source"]] = found
        else:
            lost.append(attrs["source"])
    return good, lost


def _answers(rel: str, pack: Pack) -> list[str]:
    """The relations that can stand for an open place, the ones that say most first."""
    return sorted((r for r in pack.rels if asks_for(rel, r)), key=lambda r: (r == WRITE, r))


def _empty_row(rel: str, pack: Pack, attrs: Mapping[str, Any], gap_id: str) -> dict[str, Any]:
    """The row that would fill the gap; the writer sets what is empty."""
    by = {"origin": "agent", "confidence": "heuristic"}
    if rel in pack.rels or rel == EITHER:
        several = len(_answers(rel, pack)) > 1
        return {"table": "edge", "row": {"src": attrs.get("from", ""), "rel": "" if several else rel, "dst": "", **by}}
    if rel == "binding":
        client, base = source_of(gap_id), str(attrs.get("base", ""))
        node_id, label = new_id("binding", client, base), base
        # A connection to a database is bound to a server and a schema, an address to a server and the path before it.
        values = {"client": client, "base": base, "server": "", "schema" if base.startswith("db:") else "prefix": ""}
    else:
        node_id, label, values = "", "", {"method": attrs.get("method", ""), "path": ""}
    row = {"id": node_id, "type": rel, "label": label, "summary": "", "attrs_json": canonical_json(values), **by}
    return {"table": "node", "row": row}


def _refuted_targets(rows: Rows) -> dict[tuple[str, str], set[str]]:
    """(start, relation) -> targets that review refuted."""
    found: dict[tuple[str, str], set[str]] = {}
    for key, review in latest_verdicts(rows).items():
        table, pk = parse_row_key(key)
        if table == "edge" and review["verdict"] == "refuted":
            found.setdefault((pk[0], pk[1]), set()).add(pk[2])
    return found


def offered_places(rows: Rows, sources: Mapping[str, Source], candidates: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
    """(server, schema) a binding of a database connection can name, one for each schema among the candidates.

    The server is a source that defines the database of the schema, the first by name where several do. A schema whose
    database no registered source defines is not offered.
    """
    servers: dict[str, str] = {}
    for name, src in sorted(sources.items()):
        try:
            setting = ddl_setting(src)
        except ValueError:
            continue  # ddl.py refuses such settings and says so
        if setting is not None:
            servers.setdefault(setting.group, name)
    found = []
    for candidate in candidates:
        node = rows.get("node", (candidate.get("id", ""),))
        if node is not None and node["type"] == "schema" and (server := servers.get(str(attrs_of(node)["database"]))):
            found.append({"server": server, "schema": str(node["label"])})
    return found


def fillable_gaps(
    rows: Rows, pack: Pack, known: Mapping[str, OpenCalls], statuses: Sequence[SourceStatus],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """(open gaps a model may fill, by id; source -> why its gaps are not all in the list).

    Gaps of a source that changed since it was indexed are left out: the map comes first.
    """
    skipped = {s.source: f"{s.problem or s.lag}; run the map first" for s in statuses if s.problem or s.lag}
    usable, lost = usable_calls(rows, known)
    for name in lost:
        skipped.setdefault(name, f"its uncertain calls are not listed on this machine; run map.py --full")
    proofs = evidence_by_key(rows)
    nodes = {str(n["id"]) for n in rows.table("node")}
    found: dict[str, dict[str, Any]] = {}
    closed: set[str] = set()
    doubted = {str(r["row_key"]) for r in rows.table("review") if r["verdict"] == "refuted"}
    wrong, earlier = _refuted_targets(rows), answered_before(rows)
    moved = {s.source for s in statuses if s.problem or s.lag}

    def add(gap_id: str, source: str, where: Mapping[str, Any], commit: str, attrs: Mapping[str, Any], among: list[dict[str, str]]) -> None:
        refuted = set().union(*(wrong.get((attrs.get("from", ""), rel), set()) for rel in ((READ, WRITE) if attrs["rel"] == EITHER else (attrs["rel"],))))
        among = [c for c in among if c.get("id") not in refuted]
        if attrs["reason"] == "call-ambiguous" and not among:
            return
        found[gap_id] = {
            "id": gap_id, "reason": attrs["reason"], "at": f"{source}:{where['path']}:{where['line']}",
            "line_end": where.get("line_end", where["line"]), "commit": commit,
            **{k: attrs[k] for k in ("from", "rel", "raw", "method", "path", "base", "waits") if attrs.get(k)},
            **({"rel_is_one_of": several} if len(several := _answers(attrs["rel"], pack)) > 1 else {}),
            "candidates": among, "refuted": sorted(refuted),
            **({"answered_before": told} if (told := earlier(gap_id)) else {}),
            **({"none_refuted": True} if f"node:{gap_id}" in doubted else {}), "fill": _empty_row(attrs["rel"], pack, attrs, gap_id),
        }

    for node in rows.table("node"):
        if node["type"] != GAP:
            continue
        attrs, proof = attrs_of(node), proofs.get(f"node:{node['id']}", [])
        if attrs["state"] != OPEN:
            closed.add(node["id"])
        elif attrs["reason"] != "call-ambiguous" and pack.gap_reasons.get(attrs["reason"]) == "model" and proof:
            source = str(proof[0]["source"])
            if source not in moved:
                among = [{"id": c} if c in nodes else {"at": c} for c in json.loads(attrs.get("candidates") or "[]")]
                commit = str(json.loads(proof[0]["anchor_json"]).get("commit", ""))
                add(node["id"], source, json.loads(proof[0]["locator_json"]), commit, attrs, among)
    for source, listed in usable.items():
        for gap_id, call in listed.calls.items() if source not in skipped else ():
            if gap_id not in closed:
                attrs = {"reason": "call-ambiguous", "from": call.at.node_id, "rel": "calls", "raw": call.name, "waits": call.waits}
                where = {"path": call.at.path, "line": call.line, "line_end": call.line_end}
                among = [{"id": c.node_id, "at": f"{source}:{c.path}:{c.line}"} for c in call.candidates]
                add(gap_id, source, where, listed.commit, attrs, among)
    return [found[k] for k in sorted(found)], skipped


def _call_now(
    fs: WorkspaceFS, rows: Rows, vcs: VersionControl, kb_dir: str, gap_id: str
) -> tuple[OpenCall | None, Source | None, str, str]:
    """(call, its source, the commit it was read at, why it cannot be answered now)."""
    known = load_open_calls(fs, kb_dir)
    source = next((n for n, listed in known.items() if gap_id in listed.calls), None)
    if source is None:
        stored = rows.get("node", (gap_id,))
        if stored is not None and stored["type"] == GAP and attrs_of(stored)["reason"] == "call-ambiguous":
            return None, None, "", f"gap {gap_id!r} is not in the last map of this machine; run map.py --full first"
        return None, None, "", ""
    listed = usable_calls(rows, known)[0].get(source)
    if listed is None:
        return None, None, "", f"the uncertain calls of {source!r} are not from the stored map; run map.py --full"
    src = resolve_source(next(s for s in own_sources(rows.table("source")) if s["name"] == source), kb_dir, fs)
    if vcs.blob_sha(src, vcs.head(src), "") != listed.tree:
        return None, None, "", f"source {source!r} changed since it was mapped; run map.py first"
    return listed.calls[gap_id], src, listed.commit, ""


def prepare_none(
    fs: WorkspaceFS, rows: Rows, pack: Pack, vcs: VersionControl, adapter: EvidenceAdapter, kb_dir: str, gap_id: str,
    evidence: Sequence[Mapping[str, Any]] = (),
) -> tuple[list[str], list[Change], str]:
    """(the candidates of the call, its gap and caller as rows, why "none of them" is refused).

    `evidence` is what the writer cites: it has to show what the call belongs to, and stays with the gap.
    """
    call, src, commit, problem = _call_now(fs, rows, vcs, kb_dir, gap_id)
    if call is None or src is None:
        return [], [], problem or f"{gap_id!r} is no uncertain call with candidates; map.py --gaps --fillable lists them"
    changes = call_gap_changes(src, commit, adapter, pack, gap_id, replace(call, candidates=()))
    key = f"node:{gap_id}"
    own = [c.row for c in changes if c.table == "evidence" and c.row["row_key"] == key]
    if problem := none_problem(call.name, own[0], evidence, CitedCode(fs, rows, pack, adapter, kb_dir)):
        return [], [], problem
    more = [e for e in evidence if same_place(e) not in {same_place(o) for o in own}]
    changes += [
        Change("upsert", "evidence", {"row_key": key, "seq": seq, **{k: e[k] for k in ("kind", "source", "locator_json", "anchor_json")}})
        for seq, e in enumerate(more, len(own) + 1)]
    return [c.node_id for c in call.candidates], changes, ""


def prepare_call_fill(
    fs: WorkspaceFS, rows: Rows, pack: Pack, vcs: VersionControl, adapter: EvidenceAdapter, kb_dir: str,
    gap_id: str, row: Mapping[str, Any], evidence: Sequence[Mapping[str, Any]] = (),
) -> tuple[list[Change], str]:
    """(tool rows that the relation needs and the KB lacks, why it is refused).

    `evidence` is what the writer cites: it has to show whose method is called.

    Only for uncertain calls: any other gap is a row already, and gives ([], "").
    """
    call, src, commit, problem = _call_now(fs, rows, vcs, kb_dir, gap_id)
    if call is None or src is None:
        return [], problem
    target = next((c for c in call.candidates if c.node_id == row.get("dst")), None)
    if row.get("rel") == "calls" and target is None:
        return [], f"{row.get('dst')!r} is not among the {len(call.candidates)} candidates of gap {gap_id!r}"
    call = replace(call, candidates=(target,) if target else ())
    changes = call_gap_changes(src, commit, adapter, pack, gap_id, call)
    if target is not None and row.get("rel") == "calls" and row.get("origin") == "agent":
        drawn = {c.row["row_key"]: c.row for c in changes if c.table == "evidence"}
        key = format_row_key("edge", (str(row.get("src")), "calls", target.node_id))
        cited = [*evidence, *(e for e in rows.table("evidence") if e["row_key"] == key)]
        code = CitedCode(fs, rows, pack, adapter, kb_dir)
        problem = call_problem(call.name, target.node_id, drawn[f"node:{gap_id}"], drawn[f"node:{target.node_id}"], cited, code)
        if problem:
            return [], problem
    present = {("node", str(n["id"])) for n in rows.table("node")}
    missing = {f"node:{c.row['id']}" for c in changes if c.table == "node" and ("node", c.row["id"]) not in present}
    return [c for c in changes if (f"node:{c.row['id']}" if c.table == "node" else c.row["row_key"]) in missing], ""

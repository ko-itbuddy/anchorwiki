"""Do the lines a hand-written row cites show what it rests on? Asked when it is written, when a
base address is confirmed, and by `check.py` of the rows that are stored already."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from kagkit.application.code_rows import resolve_source
from kagkit.domain.model import Anchor, Locator, Rows
from kagkit.domain.node_id import evidence_by_key
from kagkit.domain.pack_schema import Pack
from kagkit.domain.proof import Lines, host_of, missing_none_line, missing_receiver, names_host, receivers_of
from kagkit.domain.refuted import without_refuted
from kagkit.domain.row_hash import checked_by_person, format_row_key, row_key_for_row
from kagkit.domain.writer_rules import FILLED, GAP, NONE, attrs_of, fills_no_gap
from kagkit.ports.protocols import EvidenceAdapter, WorkspaceFS


class CitedCode:
    """The text of cited code lines, at the commit they were cited at."""

    def __init__(self, fs: WorkspaceFS, rows: Rows, pack: Pack, adapter: EvidenceAdapter, kb_dir: str) -> None:
        self.adapter = adapter
        self.pack = pack
        self.sources = {
            str(raw["name"]): resolve_source(raw, kb_dir, fs) for raw in rows.table("source")
            if (kind := pack.evidence_kinds.get(str(raw["kind"]))) is not None and kind.adapter == "code"
        }

    def read(self, evidence: Iterable[Mapping[str, Any]], part: str = "") -> list[tuple[Lines, str]]:
        """What cannot be read shows nothing and is left out.

        `part`: "code" without comments and strings, "settings" without comments, "" the lines as they are.
        """
        found = []
        for item in evidence:
            src = self.sources.get(str(item["source"]))
            if src is None:
                continue
            try:
                where, anchor = (v if isinstance(v, dict) else json.loads(v) for v in (item["locator_json"], item["anchor_json"]))
                first = int(where["line"])
                lines = Lines(src.name, str(where["path"]), first, int(where.get("line_end", first)))
                at = src, Locator("code", where), Anchor("code", anchor)
                found.append((lines, self.adapter.read_code(*at, strings=part == "settings") if part else self.adapter.read(*at)))
            except (RuntimeError, OSError, ValueError, KeyError, TypeError):
                continue
        return found


def host_problem(row: Mapping[str, Any], evidence: Iterable[Mapping[str, Any]], code: CitedCode) -> str:
    """Why nothing cited shows that the host in a base address is the bound server."""
    attrs = attrs_of(dict(row))
    base, server = str(attrs.get("base") or ""), str(attrs.get("server") or "")
    host = host_of(base)
    if host is None:
        return ""
    if any(names_host(host, text) for lines, text in code.read(evidence, "settings") if lines.source == server):
        return ""
    return f"{base!r} names {host.said}, and no cited line of {server!r} says that this is {server!r}; cite the setting of {server!r} that names it"


def rows_without_proof(rows: Rows, code: CitedCode, leave: Collection[str] = ()) -> list[str]:
    """Stored rows of a model that would be refused now. A row that a person checked is not among them,
    nor one that cites a source in `leave`: that one cannot be read."""
    rows = without_refuted(rows)
    proofs, by_person = evidence_by_key(rows), checked_by_person(rows)
    unread = {key for key, cited in proofs.items() if any(item["source"] in leave for item in cited)}
    found = []
    for node in rows.table("node"):
        key = format_row_key("node", (node["id"],))
        if key in unread or node["type"] == GAP and str(attrs_of(node).get("filled_by")) in unread:
            continue
        if node["type"] == "binding" and node["origin"] == "agent" and node["confidence"] == "confirmed" and key not in by_person:
            if problem := host_problem(node, proofs.get(key, []), code):
                found.append(f"{key}: {problem}")
        if node["type"] == GAP and node["origin"] == "agent" and (gap := attrs_of(node))["state"] == NONE and key not in by_person:
            if proofs.get(key) and (problem := none_problem(str(gap.get("raw") or ""), proofs[key][0], proofs[key][1:], code)):
                found.append(f"{key}: {problem}")
        if node["type"] != GAP or (gap := attrs_of(node))["state"] != FILLED or gap["rel"] != "calls":
            continue
        filled = str(gap.get("filled_by"))
        src, _, dst = filled.removeprefix("edge:").split("|", 2)
        edge = rows.get("edge", (src, "calls", dst))
        target = next(iter(proofs.get(f"node:{dst}", [])), None)
        at = next(iter(proofs.get(key, [])), None)
        if edge is None or edge["origin"] != "agent" or filled in by_person or at is None or target is None:
            continue
        problem = call_problem(str(gap.get("raw") or ""), dst, at, target, proofs.get(filled, []), code)
        if problem:
            found.append(f"{filled}: {problem}")
    for edge in rows.table("edge"):
        key = row_key_for_row("edge", edge)
        if edge["rel"] == "calls" and edge["confidence"] == "confirmed" and key not in by_person | unread and fills_no_gap(rows, code.pack, edge):
            if problem := kept_call_problem(edge, proofs.get(key, []), proofs.get(f"node:{edge['dst']}", []), code):
                found.append(f"{key}: {problem}")
    return found


def kept_call_problem(
    row: Mapping[str, Any], evidence: Iterable[Mapping[str, Any]], target: Iterable[Mapping[str, Any]], code: CitedCode
) -> str:
    """Why nothing cited shows the call of a relation that fills no gap: a line of the caller's file has to name it.

    `target`: the evidence of what is called; its own lines name it too, and call nothing.
    """
    defined = [lines for lines, _ in code.read(target)]
    source, _, path = str(row["src"]).partition(".")[2].partition("/")
    path, name = path.partition("::")[0], str(row["dst"]).rpartition("::")[2].rpartition(".")[2]
    if any(
        (lines.source, lines.path) == (source, path) and receivers_of(name, text) is not None and not any(map(lines.within, defined))
        for lines, text in code.read(evidence, "code")
    ):
        return ""
    return f"no cited line of {source}/{path} calls {name!r} (comments and strings do not count); cite the line of the call"


def none_problem(name: str, at: Mapping[str, Any], evidence: Iterable[Mapping[str, Any]], code: CitedCode) -> str:
    """`at`: the evidence of the statement that is said to call none of its candidates."""
    statement = code.read([at])
    if not statement:
        return ""  # stale: reported as such
    where, text = statement[0]
    whole = {**at, "locator_json": {"path": where.path, "line": 1, "line_end": 10**9}}
    lines = next((t for _, t in code.read([whole], "code")), "").split("\n")
    rest = "\n".join(lines[: where.first - 1] + lines[where.last:])
    return missing_none_line(name, text, where, code.read(evidence, "code"), rest)


def call_problem(
    name: str, dst: str, at: Mapping[str, Any], target: Mapping[str, Any], evidence: Iterable[Mapping[str, Any]], code: CitedCode
) -> str:
    """`at` and `target`: the evidence of the statement and of the definition it is said to call."""
    statement, defined = code.read([at]), code.read([target])
    if not statement or not defined:
        return ""  # stale: reported as such
    return missing_receiver(name, statement[0][1], statement[0][0], defined[0][0], dst.partition("::")[2], code.read(evidence, "code"))

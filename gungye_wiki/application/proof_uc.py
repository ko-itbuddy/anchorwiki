"""Do the lines a hand-written row cites show what it rests on? Asked when it is written, when a
base address is confirmed, and by `check.py` of the rows that are stored already."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.model import Anchor, Locator, Rows
from gungye_wiki.domain.node_id import evidence_by_key
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.proof import (
    Lines,
    body_of,
    called_as,
    calls_constructor,
    first_naming,
    gives_other_name,
    host_of,
    missing_none_line,
    missing_receiver,
    names_host,
    plain_path,
    times_named,
)
from gungye_wiki.domain.qualified_name import inside_file
from gungye_wiki.domain.refuted import without_refuted
from gungye_wiki.domain.row_hash import checked_by_person, format_row_key, row_key_for_row
from gungye_wiki.domain.writer_rules import FILLED, GAP, NONE, attrs_of, fills_no_gap, gap_of_call
from gungye_wiki.ports.protocols import EvidenceAdapter, WorkspaceFS, of_code


class CitedCode:
    """The text of cited code lines, at the commit they were cited at."""

    def __init__(self, fs: WorkspaceFS, rows: Rows, pack: Pack, adapter: EvidenceAdapter, kb_dir: str) -> None:
        self.adapter = adapter
        self.pack = pack
        self.sources = {
            str(raw["name"]): resolve_source(raw, kb_dir, fs) for raw in own_sources(rows.table("source"))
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
                lines = Lines(src.name, plain_path(str(where["path"])), first, int(where.get("line_end", first)))
                at = src, Locator("code", where), Anchor("code", anchor)
                found.append((lines, of_code(self.adapter).read_code(*at, strings=part == "settings") if part else self.adapter.read(*at)))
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
    return found


def kept_without_call(rows: Rows, code: CitedCode, leave: Collection[str] = ()) -> list[str]:
    """Confirmed calls of a model that fill no gap and do not cite the line of the call (`leave`: as above)."""
    rows = without_refuted(rows)
    proofs, by_person = evidence_by_key(rows), checked_by_person(rows)
    found = []
    for edge in rows.table("edge"):
        key = row_key_for_row("edge", edge)
        if edge["rel"] != "calls" or edge["confidence"] != "confirmed" or key in by_person or not fills_no_gap(rows, code.pack, edge):
            continue
        if any(item["source"] in leave for item in proofs.get(key, [])):
            continue
        gaps = [gap_of_call(rows, edge, [item]) for item in proofs.get(key, [])]
        if problem := kept_call_problem(edge, [e for e, gap in zip(proofs.get(key, []), gaps, strict=True) if not gap], proofs, code):
            gap = next(filter(None, gaps), "")
            found.append(f"{key}: " + (f"a second answer to the gap {gap!r}; {problem}" if gap else problem))
    return found


def kept_call_problem(
    row: Mapping[str, Any], evidence: Iterable[Mapping[str, Any]], proofs: Mapping[str, Iterable[Mapping[str, Any]]], code: CitedCode
) -> str:
    """Why nothing cited shows the call of a relation that fills no gap: a line inside the caller has to name it.

    `proofs`: the evidence of the caller and of what is called, by row key; the line that defines a name calls nothing.
    """
    caller, target = str(row["src"]), str(row["dst"])
    source, _, path = caller.partition(".")[2].partition("/")
    path, inside = inside_file(path)
    own = code.read(proofs.get(f"node:{caller}", []), "code") if inside else []
    words, itself = called_as(target), called_as(caller)
    heads = [(lines.source, lines.path, lines.first + n) for lines, text in code.read(proofs.get(f"node:{target}", []), "code")
             if (n := first_naming(words, text)) is not None]
    starts = {lines.first + n for lines, text in own if (n := first_naming(itself, text)) is not None}

    def called_in(lines: Lines, text: str) -> str:
        """The text without the head of the caller: its name, parameters and types call nothing."""
        return "\n".join(body_of(itself[0], line) if n in starts else line for n, line in enumerate(text.split("\n"), lines.first))

    cited = [(lines, text) for lines, text in code.read(evidence, "code") if (lines.source, lines.path) == (source, path)]
    calls = [(lines, called_in(lines, text)) for lines, text in cited if not own or any(lines.within(o) for o, _ in own)]
    if any(
        times_named(words, text) > sum((lines.source, lines.path) == head[:2] and lines.first <= head[2] <= lines.last for head in heads)
        or calls_constructor(target, text)
        for lines, text in calls
    ) or any(gives_other_name(words, text, call) for _, text in cited for _, call in calls):
        return ""
    return (
        f"no cited line inside {inside or path} of {source} calls {words[0]!r} (comments and strings do not count); cite the line of the call,"
        " and if it is called by another name there, also the line that gives it this name")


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
    return missing_receiver(name, statement[0][1], statement[0][0], defined[0][0], inside_file(dst)[1], code.read(evidence, "code"))

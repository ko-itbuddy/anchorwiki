"""The screens whose code the stored facts do not decide: list them, and prepare the answer of a model.

A screen is listed as an open gap with its candidates. Its gap becomes a row in the same write as the answer: the
relation `draws`, or that none of the candidates draws the screen.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from gungye_wiki.application.gateway import open_again, same_place
from gungye_wiki.domain.drawn_screens import DRAWS
from gungye_wiki.domain.model import TOOL_CHECKED, Change, Rows, canonical_json
from gungye_wiki.domain.node_id import evidence_by_key, new_id, place_of, source_of
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.row_hash import row_key_for_row
from gungye_wiki.domain.screen_facts import Candidate, ScreenFacts, drawn_pairs, screen_facts
from gungye_wiki.domain.writer_rules import FILLED, GAP, NONE, OPEN, attrs_of


KIND, REASON, TOOL = "screen", "screen-ambiguous", "screen-facts@1"
_PLACE = "#screen:"

Proofs = Mapping[str, list[dict[str, Any]]]


def _cited(item: Mapping[str, Any]) -> dict[str, Any]:
    at = {k: v for k, v in json.loads(item["locator_json"]).items() if k != "said"}
    return {"kind": item["kind"], "source": item["source"], "locator_json": canonical_json(at), "anchor_json": item["anchor_json"]}


def proof_of_screen(evidence: Proofs, view: str) -> dict[str, Any]:
    return _cited(evidence[f"node:{view}"][0])


def proof_in_code(evidence: Proofs, found: Candidate) -> list[dict[str, Any]]:
    """The first line of proof of each fact, one place once."""
    places = {same_place(item): item for f in found.facts for item in [_cited(evidence[f.proof][0])]}
    return list(places.values())


def _open_now(rows: Rows) -> dict[str, list[Candidate]]:
    """The screens that nothing in force says to be drawn by some code."""
    return screen_facts(rows, drawn_pairs(rows)).open


def _gap_id(evidence: Proofs, view: str) -> str:
    return new_id(GAP, str(evidence[f"node:{view}"][0]["source"]), _PLACE + view)


def screen_of(gap_id: str) -> str:
    """The screen a gap asks about; "" for a gap of another kind."""
    at = place_of(gap_id)
    return at[2].removeprefix(_PLACE) if at is not None and at[0] == GAP and at[2].startswith(_PLACE) else ""


def _answered(rows: Rows, gap_id: str, among: Sequence[Candidate]) -> bool:
    """Whether "none of these" was said, and of all that can be chosen now."""
    row = rows.get("node", (gap_id,))
    attrs = attrs_of(row) if row is not None else {}
    return attrs.get("state") == NONE and {c.code for c in among} <= set(json.loads(attrs["candidates"]))


def _line(evidence: Proofs, key: str) -> str:
    item = evidence[key][0]
    at = json.loads(item["locator_json"])
    return f"{item['source']}:{at['path']}:{at['line']}"


def open_screens(rows: Rows, pack: Pack, not_read: Mapping[str, str]) -> list[dict[str, Any]]:
    """The screens with candidates in the form of `fillable_gaps`; `not_read`: sources whose map is not of today."""
    if DRAWS not in pack.rels or REASON not in pack.gap_reasons:
        return []
    evidence, found = evidence_by_key(rows), []
    for view, among in _open_now(rows).items():
        if not among or f"node:{view}" not in evidence or any(source_of(c.code) in not_read for c in among):
            continue
        gap_id, screen = _gap_id(evidence, view), rows.get("node", (view,)) or {}
        if _answered(rows, gap_id, among):
            continue
        at = json.loads(evidence[f"node:{view}"][0]["locator_json"])
        found.append({
            "id": gap_id, "reason": REASON, "at": f"{evidence[f'node:{view}'][0]['source']}:{at.get('file', '')}", "rel": DRAWS,
            "screen": view, "raw": str(screen.get("label", "")),
            "candidates": [
                {"id": c.code, "agree": [{"fact": f.kind, "words": f.words, "at": _line(evidence, f.proof)} for f in c.facts]} for c in among
            ],
            "fill": {"table": "edge", "row": {"src": "", "rel": DRAWS, "dst": view, "origin": "agent", "confidence": "heuristic"}},
        })
    return found


def _gap_rows(evidence: Proofs, view: str, label: str, **state: str) -> list[Change]:
    gap_id = _gap_id(evidence, view)
    attrs = {"kind": KIND, "reason": REASON, "rel": DRAWS, "from": view, "raw": label, "waits": 1, "tool": TOOL, "state": OPEN, **state}
    row = {
        "id": gap_id, "type": GAP, "label": f"{REASON} {label}", "summary": "", "attrs_json": canonical_json(attrs),
        "origin": "extract", "confidence": TOOL_CHECKED,
    }
    return [Change("upsert", "node", row), Change("upsert", "evidence", {"row_key": f"node:{gap_id}", "seq": 1, **proof_of_screen(evidence, view)})]


def _asked(rows: Rows, pack: Pack, gap_id: str, evidence: Sequence[Mapping[str, Any]]) -> tuple[list[Candidate], str]:
    """(what can be chosen for the gap, why no answer is taken)."""
    if REASON not in pack.gap_reasons:
        return [], f"the pack has no gap reason {REASON!r}; copy it from packs/code-repo/types.toml"
    among = _open_now(rows).get(screen_of(gap_id), [])
    if not among:
        return [], f"{gap_id!r} is no open screen with candidates; map.py --gaps --fillable lists them"
    in_code = {(str(e["source"]), json.loads(e["locator_json"]).get("path")) for e in evidence if e["kind"] == "code"}
    files = {at[1:3] for c in among if (at := place_of(c.code)) is not None}
    if not in_code & files:
        return [], "add --evidence with the lines of a candidate that you read: they show what it draws"
    return among, ""


def prepare_screen_fill(
    rows: Rows, pack: Pack, gap_id: str, row: Mapping[str, Any], cited: Sequence[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[Change], str]:
    """(the evidence of the relation from both originals, the gap as a filled row, why it is refused)."""
    among, problem = _asked(rows, pack, gap_id, cited)
    if problem:
        return [], [], problem
    view, chosen = screen_of(gap_id), next((c for c in among if c.code == row.get("src")), None)
    if chosen is None or (row.get("rel"), row.get("dst")) != (DRAWS, view):
        return [], [], f"the answer to {gap_id!r} is one of its candidates as src, {DRAWS!r} and {view!r}"
    own = place_of(chosen.code)
    if own is None or not any((e["source"], json.loads(e["locator_json"]).get("path")) == own[1:3] for e in cited if e["kind"] == "code"):
        return [], [], f"no evidence lies in {chosen.code!r}: cite the lines there that show what the screen shows"
    evidence = evidence_by_key(rows)
    proof = {same_place(e): e for e in [*cited, *proof_in_code(evidence, chosen), proof_of_screen(evidence, view)]}
    label = str((rows.get("node", (view,)) or {}).get("label", ""))
    key = row_key_for_row("edge", dict(row))
    return list(proof.values()), _gap_rows(evidence, view, label, state=FILLED, filled_by=key), ""


def prepare_no_screen(
    rows: Rows, pack: Pack, gap_id: str, cited: Sequence[dict[str, Any]]
) -> tuple[list[str], list[Change], str]:
    """As `gap_uc.prepare_none`: (the candidates, the gap as rows, why "none of them" is refused)."""
    among, problem = _asked(rows, pack, gap_id, cited)
    if problem:
        return [], [], problem
    view, evidence = screen_of(gap_id), evidence_by_key(rows)
    changes = _gap_rows(evidence, view, str((rows.get("node", (view,)) or {}).get("label", "")))
    changes += [
        Change("upsert", "evidence", {"row_key": f"node:{gap_id}", "seq": n, **{k: e[k] for k in ("kind", "source", "locator_json", "anchor_json")}})
        for n, e in enumerate(cited, 2)
    ]
    return [c.code for c in among], changes, ""


def settled_answers(rows: Rows, facts: ScreenFacts) -> list[Change]:
    """The stored gaps of screens as the originals are now. "None of these" is asked again when the design changed or
    there is another candidate; a gap whose screen is no longer stored goes."""
    evidence, changes = evidence_by_key(rows), []
    for node in rows.table("node"):
        if node["type"] != GAP or not (view := screen_of(str(node["id"]))):
            continue
        own = evidence.get(f"node:{node['id']}", [])
        if f"node:{view}" not in evidence:
            changes += [Change("delete", "node", node), *(Change("delete", "evidence", e) for e in own)]
            continue
        now = proof_of_screen(evidence, view)
        changed = not own or own[0]["anchor_json"] != now["anchor_json"]
        if attrs_of(node)["state"] == NONE and (changed or not _answered(rows, str(node["id"]), facts.open.get(view, []))):
            changes.append(Change("upsert", "node", open_again(node)))
            changes += [Change("delete", "evidence", e) for e in own[1:]]
        if changed:
            changes.append(Change("upsert", "evidence", {"row_key": f"node:{node['id']}", "seq": 1, **now}))
    return changes

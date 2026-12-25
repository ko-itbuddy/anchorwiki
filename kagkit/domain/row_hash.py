"""Bijective row keys and review row hashing."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from kagkit.domain.model import (
    JSON_COLUMNS,
    MODEL,
    PERSON,
    REFUTED,
    REVIEWABLE_TABLES,
    TABLE_SPECS,
    Rows,
    canonical_json,
    row_pk_tuple,
)

KEY_SEP = "|"
OMITTED_HASH_FIELDS: frozenset[str] = frozenset({"confidence", "origin"})
# A field of a function that the map reads from the cited text itself. That text is what a review holds for.
SIGNATURE = "signature"
# The tables whose rows state a fact, which a source has to back. A word or a concept only leads to such a row.
FACT_TABLES: tuple[str, ...] = ("node", "edge")
# In the anchor of the row of a document: which passages of it a model has read for items. It says nothing of the row.
ITEMS_READ = "items_read"
_VOLATILE_ANCHOR_KEYS: frozenset[str] = frozenset({"revision", "commit", "blob_sha", "changed_at", ITEMS_READ})
_VOLATILE_LOCATOR_KEYS: frozenset[str] = frozenset({"line", "line_end", "paragraph", "said"})


def format_row_key(table: str, pk: tuple[Any, ...]) -> str:
    """Build canonical row_key `<table>:<pk1>[|<pk2>...]`."""
    if table not in TABLE_SPECS:
        raise ValueError(f"unknown table: {table}")
    parts: list[str] = []
    for item in pk:
        text = str(item)
        if KEY_SEP in text or "\n" in text or "\r" in text:
            raise ValueError(f"primary key value cannot contain {KEY_SEP!r} or newline: {text!r}")
        parts.append(text)
    return f"{table}:{KEY_SEP.join(parts)}"


def row_key_for_row(table: str, row: dict[str, Any]) -> str:
    return format_row_key(table, row_pk_tuple(table, row))


def key_as_said(table: str, row: Mapping[str, Any]) -> str:
    """The row key, also of a name that may not stand in one: its row has to come as far as the rule that refuses it."""
    return f"{table}:{KEY_SEP.join(str(row[column]) for column in TABLE_SPECS[table][1])}"


def parse_row_key(row_key: str) -> tuple[str, tuple[str, ...]]:
    """Parse canonical row_key back to `(table, pk_str_tuple)`."""
    if ":" not in row_key:
        raise ValueError(f"invalid row_key (missing ':'): {row_key!r}")
    table, rest = row_key.split(":", 1)
    if table not in TABLE_SPECS:
        raise ValueError(f"unknown table in row_key: {table!r}")
    _, pk_cols = TABLE_SPECS[table]
    parts = tuple(rest.split(KEY_SEP))
    if len(parts) != len(pk_cols):
        raise ValueError(
            f"row_key {row_key!r} expects {len(pk_cols)} key part(s), got {len(parts)}"
        )
    return table, parts


def _said_by_row(row: dict[str, Any]) -> dict[str, Any]:
    """What a row says: not who wrote it, nor how sure it is."""
    said = {
        k: json.loads(canonical_json(v)) if k in JSON_COLUMNS and v is not None else v
        for k, v in row.items() if k not in OMITTED_HASH_FIELDS
    }
    if row.get("type") == "function" and isinstance(said.get("attrs_json"), dict):
        said["attrs_json"].pop(SIGNATURE, None)
    return said


def _said_by_evidence(ev: dict[str, Any]) -> dict[str, Any]:
    """What a piece of evidence says: not where the same text stands by now."""
    loc_obj, anc_obj = _cited(ev["locator_json"], ev["anchor_json"])
    return {
        "row_key": ev["row_key"],
        "seq": int(ev["seq"]),
        "kind": ev["kind"],
        "source": ev["source"],
        "locator_json": loc_obj,
        "anchor_json": anc_obj,
    }


def _cited(locator_json: str, anchor_json: str) -> tuple[Any, Any]:
    loc_obj = json.loads(canonical_json(locator_json))
    anc_obj = json.loads(canonical_json(anchor_json))
    if isinstance(anc_obj, dict) and anc_obj.get("sha256"):
        anc_obj = {k: v for k, v in anc_obj.items() if k not in _VOLATILE_ANCHOR_KEYS}
        if isinstance(loc_obj, dict):
            loc_obj = {k: v for k, v in loc_obj.items() if k not in _VOLATILE_LOCATOR_KEYS}
    return loc_obj, anc_obj


def cited_subject(source: str, locator_json: str, anchor_json: str) -> str:
    """What a `stale` note is about: one text at one place, whichever rows cite it and in whatever order."""
    said = canonical_json(list(_cited(locator_json, anchor_json)))
    return f"{source}{KEY_SEP}{hashlib.sha256(said.encode('utf-8')).hexdigest()}"


def content_key(table: str, row: dict[str, Any]) -> str:
    """The same for two versions of one row that say the same to a reviewer."""
    said = _said_by_row(row) if table != "evidence" else {k: v for k, v in _said_by_evidence(row).items() if k != "seq"}
    return f"{table}:{canonical_json(said)}"


def compute_row_sha256(
    table: str,
    row: dict[str, Any],
    evidence_rows: list[dict[str, Any]],
) -> str:
    """SHA-256 of compact sorted JSON of row (minus confidence/origin) + evidence + '\\n'."""
    sorted_ev = sorted(evidence_rows, key=lambda r: int(r["seq"]))
    payload = {"table": table, "row": _said_by_row(row), "evidence": [_said_by_evidence(e) for e in sorted_ev]}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def refuted_by_person(reviews: Iterable[Mapping[str, Any]], row_sha256: str) -> Mapping[str, Any] | None:
    """The review with which a person refuted this row as it stands, unless a person has said otherwise since."""
    said = [r for r in reviews if r["row_sha256"] == row_sha256 and r["reviewer_checklist_version"] == PERSON]
    last = max(said, key=lambda r: int(r["round"]), default=None)
    return last if last is not None and last["verdict"] == REFUTED else None


def refused_as_is(reviews: Iterable[Mapping[str, Any]], row_sha256: str) -> Mapping[str, Any] | None:
    """The review that did not pass this row as it stands. A model asked again proves nothing; a person lifts it, with a pass
    or by leaving it open."""
    standing = None
    for review in sorted(reviews, key=lambda r: int(r["round"])):
        if review["row_sha256"] != row_sha256:
            continue
        if review["reviewer_checklist_version"] == PERSON:
            standing = review if review["verdict"] == REFUTED else None
        elif review["verdict"] != "pass":
            standing = review
    return standing


def deciding(reviews: Collection[Mapping[str, Any]], row_sha256: str) -> Mapping[str, Any] | None:
    """Which review of one row counts: the latest, but what did not pass stays so while the row says the same (`refused_as_is`). The rounds
    of two clones are only put in a row by a merge, so a pass with a higher number may never have seen the refusal."""
    return (refuted_by_person(reviews, row_sha256) or refused_as_is(reviews, row_sha256)
            or max(reviews, key=lambda r: int(r["round"]), default=None))


def checked_by_person(rows: Rows) -> frozenset[str]:
    """Keys of the rows that a person passed as they are now; a model may have reviewed them too."""
    current = latest_verdicts(rows)
    said: dict[str, str] = {}
    for review in sorted(rows.table("review"), key=lambda r: int(r["round"])):
        now = current.get(str(review["row_key"]))
        if now and review["row_sha256"] == now["row_sha256"] and review["reviewer_checklist_version"] == PERSON:
            said[str(review["row_key"])] = str(review["verdict"])
    return frozenset(k for k, verdict in said.items() if verdict == "pass" and current[k]["verdict"] == "pass")


def passed_by_person(rows: Rows) -> dict[str, set[str]]:
    """Row key -> the hash of each content that a person passed and did not refute later, also of contents that it has no more."""
    last: dict[tuple[str, str], str] = {}
    for review in sorted(rows.table("review"), key=lambda r: int(r["round"])):
        if review["reviewer_checklist_version"] == PERSON:
            last[str(review["row_key"]), str(review["row_sha256"])] = str(review["verdict"])
    found: dict[str, set[str]] = {}
    for (key, sha), verdict in last.items():
        if verdict == "pass":
            found.setdefault(key, set()).add(sha)
    return found


def confirmed_without_evidence(rows: Rows) -> dict[str, str]:
    """Row key -> who confirmed it (`model` or `person`), of the confirmed facts that cite nothing at all."""
    cited = {str(item["row_key"]) for item in rows.table("evidence")}
    found = [
        key for table in FACT_TABLES for row in rows.table(table)
        if row["confidence"] == "confirmed" and (key := row_key_for_row(table, row)) not in cited
    ]
    by_person = checked_by_person(rows) if found else frozenset()
    return {key: PERSON if key in by_person else MODEL for key in sorted(found)}


def node_verdicts(rows: Rows) -> list[tuple[str, str]]:
    """(node id, its latest verdict that counts) of every node; `person` for a pass that a person gave, `no` without a review that counts."""
    by_person, latest = checked_by_person(rows), latest_verdicts(rows)
    said = {key: "person" if key in by_person else str(review["verdict"]) for key, review in latest.items()}
    return sorted((str(n["id"]), said.get(f"node:{n['id']}", "no")) for n in rows.table("node"))


def latest_verdicts(rows: Rows) -> dict[str, Mapping[str, Any]]:
    """Row key -> the review that counts (`deciding`), when it was given to the row and evidence as they are now."""
    evidence: dict[str, list[dict[str, Any]]] = {}
    for item in rows.table("evidence"):
        evidence.setdefault(str(item["row_key"]), []).append(item)
    found: dict[str, list[dict[str, Any]]] = {}
    for review in rows.table("review"):
        found.setdefault(str(review["row_key"]), []).append(review)
    current: dict[str, Mapping[str, Any]] = {}
    by_key: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {}
    for key, reviews in found.items():
        table, pk = parse_row_key(key)
        if table not in by_key:
            by_key[table] = rows.by_key(table)
        row = by_key[table].get(pk)
        if row is None:
            continue
        now = compute_row_sha256(table, row, evidence.get(key, []))
        counted = deciding(reviews, now)
        if counted is not None and counted["row_sha256"] == now:
            current[key] = counted
    return current


def confirmed_problems(rows: Rows) -> dict[str, str]:
    """Row key -> why a `confirmed` row is not backed by the review that counts (C9)."""
    evidence: dict[str, list[dict[str, Any]]] = {}
    for item in rows.table("evidence"):
        evidence.setdefault(str(item["row_key"]), []).append(item)
    reviews: dict[str, list[dict[str, Any]]] = {}
    for review in rows.table("review"):
        reviews.setdefault(str(review["row_key"]), []).append(review)
    problems: dict[str, str] = {}
    for table in sorted(REVIEWABLE_TABLES):
        for row in rows.table(table):
            if row.get("confidence") != "confirmed":
                continue
            key = row_key_for_row(table, row)
            now = compute_row_sha256(table, row, evidence.get(key, []))
            last = deciding(reviews.get(key, []), now)
            if last is None:
                problems[key] = "missing review"
            elif refuted_by_person(reviews[key], now):
                problems[key] = "a person refuted it: record it again as 'heuristic', or that person passes it with review.py add --by-person"
            elif last["verdict"] != "pass":
                problems[key] = (f"the verdict {last['verdict']!r} of round {last['round']} stands: record new evidence or correct the row and have it "
                                 "reviewed anew, or a person decides with review.py add --by-person")
            elif last["row_sha256"] != now:
                problems[key] = "row_sha256 mismatch"
    return problems

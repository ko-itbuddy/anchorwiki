"""What checking a view has found, stored normalized by kind and key beside the rows (zero JSON columns)."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Collection, Iterable
from contextlib import closing
from pathlib import Path
from typing import Any

from kagkit.adapters.store.opened import CHUNK_SIZE, ask_chunked
from kagkit.adapters.store.stored_text import unquoted

_FLAG_KINDS = frozenset({"refuted", "person", "downgraded"})


def _encode_scalar(val: Any) -> tuple[str, str | None, int | None, float | None]:
    if val is None:
        return "null", None, None, None
    if isinstance(val, bool):
        return "bool", None, int(val), None
    if isinstance(val, int):
        return "int", None, val, None
    if isinstance(val, float):
        return "float", None, None, val
    if isinstance(val, str):
        return "str", val, None, None
    return "text", str(val), None, None


def _decode_scalar(val_type: str, val_text: str | None, val_int: int | None, val_real: float | None) -> Any:
    if val_type == "null":
        return None
    if val_type == "bool":
        return bool(val_int)
    if val_type == "int":
        return val_int
    if val_type == "float":
        return val_real
    return val_text if val_text is not None else ""


def _collect_stale_entry(
    key: str,
    idx: int,
    entry: dict[str, Any],
    stale_rows: list[tuple[Any, ...]],
    stale_places: list[tuple[Any, ...]],
) -> None:
    place_raw = entry.get("place")
    adapter_name = ""
    if place_raw:
        loc_str, anc_str, adapter_name = json.loads(place_raw) if isinstance(place_raw, str) else place_raw
        for part_name, raw_obj in (("locator", loc_str), ("anchor", anc_str)):
            obj = json.loads(raw_obj or "{}") if isinstance(raw_obj, str) else (raw_obj or {})
            if isinstance(obj, dict):
                for field, val in sorted(obj.items()):
                    vt, vt_s, vi, vr = _encode_scalar(val)
                    stale_places.append((key, idx, part_name, str(field), vt, vt_s, vi, vr))
    stale_rows.append((
        key,
        idx,
        str(entry.get("id", "")),
        str(entry.get("seq", "")),
        str(entry.get("source", "")),
        str(entry.get("locator", "")),
        str(entry.get("status", "")),
        str(entry.get("detail", "")),
        str(entry.get("recorded", "")),
        str(entry.get("current", "")),
        str(entry.get("current_version", "")),
        1 if "read_again" in entry else 0,
        str(adapter_name),
    ))


def _collect_decision_entry(
    key: str,
    said: dict[str, Any],
    buckets: dict[str, list[Any]],
) -> None:
    buckets["decisions"].append((
        key,
        str(said.get("state", "")),
        str(said.get("question", "")),
        str(said.get("owner", "")),
        str(said.get("default", "")),
        str(said.get("decided_on", "")),
        str(said.get("decided_by", "")),
        str(said.get("problem", "")),
        str(said.get("replaced_by", "")),
        str(said.get("newest_problem", "")),
        str(said.get("problem_at", "")),
        int(said.get("authority", 0)),
    ))
    for seq, step_id in enumerate(said.get("way") or ()):
        buckets["decision_ways"].append((key, seq, str(step_id)))
    for seq, other_id in enumerate(said.get("conflicts_with") or ()):
        buckets["decision_conflicts"].append((key, seq, str(other_id)))
    for seq, amend in enumerate(said.get("amended_by") or ()):
        buckets["decision_amends"].append((key, seq, str(amend.get("by", "")), str(amend.get("changed", "")), str(amend.get("problem", ""))))
    for seq, target_id in enumerate(said.get("amends") or ()):
        buckets["decision_amends_targets"].append((key, seq, str(target_id)))
    if "changed" in said:
        buckets["decision_changed"].append((key, str(said["changed"])))


def _collect_finding_rows(found: Iterable[tuple[str, str, Any]]) -> dict[str, list[Any]]:
    buckets: dict[str, list[Any]] = {
        name: []
        for name in (
            "flags", "noticed", "refuted_at", "superseded", "stale_rows", "stale_places",
            "decisions", "decision_ways", "decision_conflicts", "decision_amends",
            "decision_amends_targets", "decision_changed",
        )
    }
    for kind, key, said in found:
        if kind in _FLAG_KINDS:
            buckets["flags"].append((kind, str(key)))
        elif kind == "noticed":
            buckets["noticed"].append((str(key), str(said)))
        elif kind == "refuted-at":
            for edge_key in said or ():
                buckets["refuted_at"].append((str(key), str(edge_key)))
        elif kind == "superseded":
            for seq, cite in (said or {}).items():
                buckets["superseded"].append((str(key), str(seq), str(cite)))
        elif kind == "stale":
            for idx, entry in enumerate(said or ()):
                _collect_stale_entry(str(key), idx, entry, buckets["stale_rows"], buckets["stale_places"])
        elif kind == "decision":
            _collect_decision_entry(str(key), said, buckets)
        else:
            raise ValueError(f"unknown finding kind: {kind!r}")
    return buckets


def _read_simple_findings(conn: sqlite3.Connection, kind: str, sorted_keys: list[str] | None) -> dict[str, Any]:
    from kagkit.adapters.store.built_tables import (
        FINDING_FLAG,
        FINDING_NOTICED,
        FINDING_REFUTED_AT,
        FINDING_SUPERSEDED,
    )
    from kagkit.adapters.store.opened import ask

    if kind in _FLAG_KINDS:
        t: Any = FINDING_FLAG
        rows = (
            ask(conn, t.select(t.key).where(t.kind == kind).order_by(t.key)).fetchall()
            if sorted_keys is None
            else ask_chunked(conn, sorted_keys, lambda chunk: t.select(t.key).where(t.kind == kind, t.key.in_(chunk)), CHUNK_SIZE)
        )
        return {str(k): 1 for (k,) in sorted(rows)}
    if kind == "noticed":
        t = FINDING_NOTICED
        rows = (
            ask(conn, t.select(t.key, t.noticed_at).order_by(t.key)).fetchall()
            if sorted_keys is None
            else ask_chunked(conn, sorted_keys, lambda chunk: t.select(t.key, t.noticed_at).where(t.key.in_(chunk)), CHUNK_SIZE)
        )
        return {str(k): str(v) for k, v in sorted(rows)}
    if kind == "refuted-at":
        t = FINDING_REFUTED_AT
        rows = (
            ask(conn, t.select(t.node_id, t.edge_key).order_by(t.node_id, t.edge_key)).fetchall()
            if sorted_keys is None
            else ask_chunked(conn, sorted_keys, lambda chunk: t.select(t.node_id, t.edge_key).where(t.node_id.in_(chunk)).order_by(t.node_id, t.edge_key), CHUNK_SIZE)
        )
        out_ra: dict[str, list[str]] = {}
        for nid, edge_key in sorted(rows):
            out_ra.setdefault(str(nid), []).append(str(edge_key))
        return out_ra
    t = FINDING_SUPERSEDED
    rows = (
        ask(conn, t.select(t.row_key, t.seq, t.cite).order_by(t.row_key, t.seq)).fetchall()
        if sorted_keys is None
        else ask_chunked(conn, sorted_keys, lambda chunk: t.select(t.row_key, t.seq, t.cite).where(t.row_key.in_(chunk)).order_by(t.row_key, t.seq), CHUNK_SIZE)
    )
    out_sup: dict[str, dict[str, str]] = {}
    for rk, seq, cite in sorted(rows):
        out_sup.setdefault(str(rk), {})[str(seq)] = str(cite)
    return out_sup


def _read_stale_findings(conn: sqlite3.Connection, sorted_keys: list[str] | None) -> dict[str, list[dict[str, str]]]:
    from kagkit.adapters.store.built_tables import FINDING_STALE, FINDING_STALE_PLACE
    from kagkit.adapters.store.opened import ask

    ts: Any = FINDING_STALE
    tp: Any = FINDING_STALE_PLACE
    cols_s = (
        ts.row_key, ts.idx, ts.item_id, ts.ev_seq, ts.source, ts.locator,
        ts.status, ts.detail, ts.recorded, ts.current, ts.current_version,
        ts.read_again, ts.place_adapter,
    )
    rows_s = (
        ask(conn, ts.select(*cols_s).order_by(ts.row_key, ts.idx)).fetchall()
        if sorted_keys is None
        else ask_chunked(conn, sorted_keys, lambda chunk: ts.select(*cols_s).where(ts.row_key.in_(chunk)).order_by(ts.row_key, ts.idx), CHUNK_SIZE)
    )
    if not rows_s:
        return {}
    hit_keys = sorted({str(r[0]) for r in rows_s})
    place_rows = ask_chunked(
        conn,
        hit_keys,
        lambda chunk: tp.select(tp.row_key, tp.idx, tp.part, tp.field, tp.val_type, tp.val_text, tp.val_int, tp.val_real).where(tp.row_key.in_(chunk)).order_by(tp.row_key, tp.idx, tp.part, tp.field),
        CHUNK_SIZE,
    )
    places: dict[tuple[str, int], dict[str, dict[str, Any]]] = {}
    for rk, idx, part, field, vt, vt_s, vi, vr in place_rows:
        places.setdefault((str(rk), int(idx)), {}).setdefault(str(part), {})[str(field)] = _decode_scalar(str(vt), vt_s, vi, vr)
    out_stale: dict[str, list[dict[str, str]]] = {}
    for rk, idx, item_id, ev_seq, source, locator, status, detail, recorded, current, current_version, read_again, adapter_name in sorted(rows_s, key=lambda r: (str(r[0]), int(r[1]))):
        entry: dict[str, str] = {
            "id": str(item_id),
            "seq": str(ev_seq),
            "source": str(source),
            "locator": str(locator),
            "status": str(status),
            "detail": str(detail),
            "recorded": str(recorded),
            "current": str(current),
            "current_version": str(current_version),
        }
        if adapter_name:
            parts = places.get((str(rk), int(idx)), {})
            loc_json = json.dumps(parts.get("locator", {}), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            anc_json = json.dumps(parts.get("anchor", {}), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            entry["place"] = json.dumps([loc_json, anc_json, str(adapter_name)])
        if read_again:
            entry["read_again"] = "yes"
        out_stale.setdefault(str(rk), []).append(entry)
    return out_stale


def _read_decision_findings(conn: sqlite3.Connection, sorted_keys: list[str] | None) -> dict[str, dict[str, Any]]:
    from kagkit.adapters.store.built_tables import (
        FINDING_DECISION,
        FINDING_DECISION_AMEND,
        FINDING_DECISION_AMENDS,
        FINDING_DECISION_CHANGED,
        FINDING_DECISION_CONFLICT,
        FINDING_DECISION_WAY,
    )
    from kagkit.adapters.store.opened import ask

    td: Any = FINDING_DECISION
    tw: Any = FINDING_DECISION_WAY
    tc: Any = FINDING_DECISION_CONFLICT
    ta: Any = FINDING_DECISION_AMEND
    tam: Any = FINDING_DECISION_AMENDS
    tch: Any = FINDING_DECISION_CHANGED
    cols_d = (
        td.node_id, td.state, td.question, td.owner, td.default_val,
        td.decided_on, td.decided_by, td.problem, td.replaced_by,
        td.newest_problem, td.problem_at, td.authority,
    )
    rows_d = (
        ask(conn, td.select(*cols_d).order_by(td.node_id)).fetchall()
        if sorted_keys is None
        else ask_chunked(conn, sorted_keys, lambda chunk: td.select(*cols_d).where(td.node_id.in_(chunk)).order_by(td.node_id), CHUNK_SIZE)
    )
    if not rows_d:
        return {}
    hit_ids = sorted({str(r[0]) for r in rows_d})
    ways: dict[str, list[str]] = {}
    for nid, _, step_id in sorted(ask_chunked(conn, hit_ids, lambda chunk: tw.select(tw.node_id, tw.seq, tw.step_id).where(tw.node_id.in_(chunk)), CHUNK_SIZE)):
        ways.setdefault(str(nid), []).append(str(step_id))
    conflicts: dict[str, list[str]] = {}
    for nid, _, other_id in sorted(ask_chunked(conn, hit_ids, lambda chunk: tc.select(tc.node_id, tc.seq, tc.other_id).where(tc.node_id.in_(chunk)), CHUNK_SIZE)):
        conflicts.setdefault(str(nid), []).append(str(other_id))
    amends_by: dict[str, list[dict[str, str]]] = {}
    for nid, _, by, changed, problem in sorted(ask_chunked(conn, hit_ids, lambda chunk: ta.select(ta.node_id, ta.seq, ta.amend_id, ta.changed, ta.problem).where(ta.node_id.in_(chunk)), CHUNK_SIZE)):
        amends_by.setdefault(str(nid), []).append({"by": str(by), "changed": str(changed), "problem": str(problem)})
    amends: dict[str, list[str]] = {}
    for nid, _, target_id in sorted(ask_chunked(conn, hit_ids, lambda chunk: tam.select(tam.node_id, tam.seq, tam.target_id).where(tam.node_id.in_(chunk)), CHUNK_SIZE)):
        amends.setdefault(str(nid), []).append(str(target_id))
    changed_map = {str(nid): str(val) for nid, val in ask_chunked(conn, hit_ids, lambda chunk: tch.select(tch.node_id, tch.changed).where(tch.node_id.in_(chunk)), CHUNK_SIZE)}

    out_dec: dict[str, dict[str, Any]] = {}
    for nid, state, question, owner, default_val, decided_on, decided_by, problem, replaced_by, newest_problem, problem_at, authority in sorted(rows_d):
        k = str(nid)
        item: dict[str, Any] = {
            "state": str(state),
            "question": str(question),
            "owner": str(owner),
            "default": str(default_val),
            "decided_on": str(decided_on),
            "decided_by": str(decided_by),
            "problem": str(problem),
            "replaced_by": str(replaced_by),
            "way": ways.get(k, []),
            "newest_problem": str(newest_problem),
            "problem_at": str(problem_at),
            "conflicts_with": conflicts.get(k, []),
            "authority": int(authority),
        }
        if k in amends_by:
            item["amended_by"] = amends_by[k]
        if k in amends:
            item["amends"] = amends[k]
        if k in changed_map:
            item["changed"] = changed_map[k]
        out_dec[k] = item
    return out_dec


class FindingsStore:
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self._read: tuple[tuple[int, ...], sqlite3.Connection] | None = None

    def write_findings(self, found: Iterable[tuple[str, str, Any]]) -> None:
        """Replaces the findings file atomically with fully normalized STRICT tables."""
        from kagkit.adapters.store.built_tables import (
            FINDING_DECISION,
            FINDING_DECISION_AMEND,
            FINDING_DECISION_AMENDS,
            FINDING_DECISION_CHANGED,
            FINDING_DECISION_CONFLICT,
            FINDING_DECISION_WAY,
            FINDING_FLAG,
            FINDING_NOTICED,
            FINDING_REFUTED_AT,
            FINDING_STALE,
            FINDING_STALE_PLACE,
            FINDING_SUPERSEDED,
            FINDING_TABLES,
        )
        from kagkit.adapters.store.rows import Writing, add, make_tables

        buckets = _collect_finding_rows(found)
        table_pairs = (
            (FINDING_FLAG, "flags"),
            (FINDING_NOTICED, "noticed"),
            (FINDING_REFUTED_AT, "refuted_at"),
            (FINDING_SUPERSEDED, "superseded"),
            (FINDING_STALE, "stale_rows"),
            (FINDING_STALE_PLACE, "stale_places"),
            (FINDING_DECISION, "decisions"),
            (FINDING_DECISION_WAY, "decision_ways"),
            (FINDING_DECISION_CONFLICT, "decision_conflicts"),
            (FINDING_DECISION_AMEND, "decision_amends"),
            (FINDING_DECISION_AMENDS, "decision_amends_targets"),
            (FINDING_DECISION_CHANGED, "decision_changed"),
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = self.path.with_suffix(".tmp")
        new.unlink(missing_ok=True)
        try:
            with closing(sqlite3.connect(new, isolation_level=None)) as conn:
                db = Writing(conn)
                with db.atomic():
                    make_tables(db, FINDING_TABLES)
                    for model, key in table_pairs:
                        add(db, model, buckets[key])
            os.replace(new, self.path)
        finally:
            new.unlink(missing_ok=True)

    def findings(self, kind: str, keys: Collection[str] | None = None) -> dict[str, Any]:
        """Key -> normalized finding of this kind using `pw.chunked` IN queries; `keys` None returns all."""
        sorted_keys = None if keys is None else sorted(set(keys))
        if sorted_keys is not None and not sorted_keys:
            return {}
        with unquoted(self.path):
            conn = self._in_memory()
            if kind in _FLAG_KINDS or kind in ("noticed", "refuted-at", "superseded"):
                return _read_simple_findings(conn, kind, sorted_keys)
            if kind == "stale":
                return _read_stale_findings(conn, sorted_keys)
            if kind == "decision":
                return _read_decision_findings(conn, sorted_keys)
            raise ValueError(f"unknown finding kind: {kind!r}")

    def _in_memory(self) -> sqlite3.Connection:
        """Reads the file once into memory so Windows can remove temp folders without open handles."""
        now = self.path.stat()
        which = (now.st_ino, now.st_size, now.st_mtime_ns)
        if self._read is None or self._read[0] != which:
            copy = sqlite3.connect(":memory:")
            with closing(sqlite3.connect(self.path)) as conn:
                conn.backup(copy)
            if self._read is not None:
                self._read[1].close()
            self._read = which, copy
        return self._read[1]

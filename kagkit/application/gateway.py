"""Write gateway: single path that validates and writes canonical dump rows."""

from __future__ import annotations

import json
from typing import Any

from kagkit.application.locking import locks_dumps
from kagkit.domain.model import (
    REVIEWABLE_TABLES,
    TABLE_SPECS,
    ApplyResult,
    Change,
    KBConfig,
    Rows,
    normalize_row,
    row_pk_tuple,
    unsafe_relpath,
)
from kagkit.domain.pack_schema import Pack
from kagkit.domain.row_hash import row_key_for_row
from kagkit.domain.validator import validate_single_row
from kagkit.ports.protocols import Clock, DumpCodec, PackLoader, WorkspaceFS


def apply_gateway_changes(
    rows: Rows,
    changes: list[Change],
    pack: Pack,
    *,
    allow_confirmed: bool = False,
) -> tuple[Rows, ApplyResult]:
    """Validate and apply changes to a copy of `rows` using pack rules."""
    working = rows.copy()
    applied = 0
    for ch in changes:
        if ch.table not in TABLE_SPECS:
            return rows, ApplyResult(ok=False, error=f"unknown table {ch.table!r}")
        if ch.op == "upsert":
            try:
                norm = normalize_row(ch.table, ch.row)
            except ValueError as exc:
                return rows, ApplyResult(ok=False, error=str(exc))
            if ch.table == "term":
                norm["term"] = norm["term"].lower()
            if ch.table == "review":
                pk = row_pk_tuple("review", norm)
                if working.get("review", pk) is not None:
                    return rows, ApplyResult(
                        ok=False,
                        error=f"review table is append-only; round already exists for {pk}",
                    )
            if (
                not allow_confirmed
                and ch.table in REVIEWABLE_TABLES
                and norm.get("confidence") == "confirmed"
            ):
                return rows, ApplyResult(
                    ok=False,
                    error=(
                        f"cannot write {ch.table} row directly as 'confirmed'; "
                        "record as 'heuristic', review, and run promote.py"
                    ),
                )
            if ch.table in ("chunk", "evidence"):
                locator = json.loads(norm["locator_json"])
                for key in ("path", "doc_id", "file", "snapshot"):
                    if unsafe_relpath(str(locator.get(key) or "")):
                        return rows, ApplyResult(ok=False, error=f"locator {key} leaves the source folder")
            working.upsert(ch.table, norm)
            errs = validate_single_row(ch.table, norm, pack, working)
            if errs:
                return rows, ApplyResult(ok=False, error="; ".join(errs))
            applied += 1
        elif ch.op == "delete":
            if ch.table == "review":
                return rows, ApplyResult(ok=False, error="review table is append-only")
            pk = row_pk_tuple(ch.table, ch.row)
            working.delete(ch.table, pk)
            applied += 1
        else:
            return rows, ApplyResult(ok=False, error=f"unknown op {ch.op!r}")

    return working, ApplyResult(ok=True, applied=applied)


def init_kb(
    fs: WorkspaceFS,
    pack_loader: PackLoader,
    codec: DumpCodec,
    clock: Clock,
    *,
    kb_dir: str,
    pack_rel: str,
    pack_abs: str,
    store_name: str = "sqlite",
    codec_name: str = "sqldump-2",
    cache_name: str = "sqlite-cache",
    overwrite: bool = False,
) -> None:
    """Create an empty KB. An existing one is emptied only with `overwrite`."""
    existing = fs.join_path(kb_dir, "dumps")
    if not overwrite and (
        fs.exists(fs.join_path(kb_dir, "kb.toml")) or (fs.exists(existing) and fs.list_files(existing, "*.sql"))
    ):
        raise ValueError(f"a knowledge base already exists at {kb_dir}")
    pack = pack_loader.load(pack_abs)
    fs.mkdir(kb_dir)
    dump_dir = fs.join_path(kb_dir, "dumps")
    fs.mkdir(dump_dir)
    fs.mkdir(fs.join_path(kb_dir, "snapshots"))

    cfg = KBConfig(pack=pack_rel, store=store_name, codec=codec_name, cache=cache_name)
    fs.write_kb_config(kb_dir, cfg)

    rows = Rows.empty()
    now_iso = clock.now().isoformat()
    for mig in pack.migrations:
        rows.upsert(
            "schema_migration",
            {
                "version": mig.version,
                "pack": pack.name,
                "applied_at": now_iso,
                "sha256": mig.sha256,
            },
        )
    # Seed pack concepts and owner terms.
    for seed in pack.term_seeds:
        rows.upsert(
            "concept",
            {
                "key": seed.concept,
                "phrase": seed.phrase or seed.term,
                "confidence": "heuristic",
            },
        )
        rows.upsert(
            "term",
            {
                "term": seed.term.lower(),
                "concept": seed.concept,
                "origin": "owner",
                "evidence": f"pack:{pack.name}/terms.toml",
                "confidence": "heuristic",
            },
        )
    refused = codec.write(dump_dir, rows)
    if refused:
        raise ValueError("; ".join(r.format() for r in refused))


@locks_dumps
def record_row(
    codec: DumpCodec,
    dump_dir: str,
    pack: Pack,
    table: str,
    row_data: dict[str, Any],
    evidence_list: list[dict[str, Any]] | None = None,
    *,
    allow_confirmed: bool = False,
) -> ApplyResult:
    rows = codec.read(dump_dir)
    try:
        norm_row = normalize_row(table, row_data)
        if table == "term":
            norm_row["term"] = norm_row["term"].lower()
        changes: list[Change] = [Change(op="upsert", table=table, row=norm_row)]
        if evidence_list:
            rk = row_key_for_row(table, norm_row)
            existing_seqs = [
                int(e["seq"]) for e in rows.table("evidence") if e["row_key"] == rk
            ]
            next_seq = (max(existing_seqs) + 1) if existing_seqs else 1
            for ev in evidence_list:
                ev_row = normalize_row(
                    "evidence",
                    {
                        "row_key": rk,
                        "seq": int(ev.get("seq", next_seq)),
                        "kind": ev["kind"],
                        "source": ev["source"],
                        "locator_json": ev["locator_json"],
                        "anchor_json": ev["anchor_json"],
                    },
                )
                next_seq = max(next_seq + 1, ev_row["seq"] + 1)
                changes.append(Change(op="upsert", table="evidence", row=ev_row))
    except (ValueError, KeyError, TypeError) as exc:
        return ApplyResult(ok=False, error=str(exc))

    updated, result = apply_gateway_changes(
        rows, changes, pack, allow_confirmed=allow_confirmed
    )
    if not result.ok:
        return result
    # SQL dumps are the source of truth; SQLite is only ever produced from them by build.
    refused = codec.write(dump_dir, updated)
    if refused:
        return ApplyResult(ok=False, error="; ".join(r.format() for r in refused))
    return result

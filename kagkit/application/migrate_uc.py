"""Versioned pack migration runner operating on canonical dumps."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from kagkit.application.locking import locks_dumps
from kagkit.domain.model import REVIEWABLE_TABLES, Rows, canonical_json
from kagkit.domain.pack_schema import MigrationSpec, Pack
from kagkit.domain.redaction import Refusal, refuse_rows
from kagkit.domain.row_hash import row_key_for_row
from kagkit.ports.protocols import Clock, DumpCodec


@dataclass(frozen=True)
class MigrationStatus:
    ok: bool
    applied: list[str]
    errors: list[str]
    refused: tuple[Refusal, ...] = ()


def check_migrations(rows: Rows, pack: Pack) -> list[str]:
    """Check C2: numbering gaps, sha256 tampering, or pending migrations."""
    errors: list[str] = []
    if not pack.migrations:
        return ["empty input"]

    versions = [m.version for m in pack.migrations]
    nums = sorted(int(v) for v in versions if v.isdigit())
    if nums != list(range(1, len(pack.migrations) + 1)):
        errors.append(f"migration numbering gap or invalid version: {versions}")

    recorded = {r["version"]: r for r in rows.table("schema_migration")}
    pack_by_ver = {m.version: m for m in pack.migrations}

    for ver, rec in sorted(recorded.items()):
        if ver not in pack_by_ver:
            errors.append(f"recorded migration {ver} missing from pack")
        elif rec["sha256"] != pack_by_ver[ver].sha256:
            errors.append(
                f"migration {ver} sha256 mismatch (recorded {rec['sha256'][:12]}, pack {pack_by_ver[ver].sha256[:12]})"
            )

    for mig in pack.migrations:
        if mig.version not in recorded:
            errors.append(f"pending migration {mig.version}_{mig.slug}")
    return errors


def _apply_step(rows: Rows, step_op: str, params: dict[str, Any]) -> None:
    if step_op in ("add_type", "add_rel"):
        # Schema vocabularies come directly from the pack at build time.
        return

    if step_op == "add_field":
        node_type = str(params["type"])
        field_name = str(params["field"])
        default_val = params.get("default")
        new_nodes: list[dict[str, Any]] = []
        for node in rows.table("node"):
            if node["type"] == node_type:
                attrs = json.loads(node["attrs_json"] or "{}")
                if field_name not in attrs:
                    attrs[field_name] = default_val
                    node = dict(
                        node,
                        attrs_json=canonical_json(attrs),
                        confidence="heuristic",
                    )
            new_nodes.append(node)
        rows.set_table("node", new_nodes)
        return

    if step_op == "rename_field":
        node_type = str(params["type"])
        old_name = str(params["from"])
        new_name = str(params["to"])
        new_nodes = []
        for node in rows.table("node"):
            if node["type"] == node_type:
                attrs = json.loads(node["attrs_json"] or "{}")
                if old_name in attrs:
                    attrs[new_name] = attrs.pop(old_name)
                    node = dict(
                        node,
                        attrs_json=canonical_json(attrs),
                        confidence="heuristic",
                    )
            new_nodes.append(node)
        rows.set_table("node", new_nodes)
        return

    if step_op == "rename_type":
        old_type = str(params["from"])
        new_type = str(params["to"])
        new_nodes = []
        for node in rows.table("node"):
            if node["type"] == old_type:
                node = dict(node, type=new_type, confidence="heuristic")
            new_nodes.append(node)
        rows.set_table("node", new_nodes)
        return

    if step_op == "retire_type":
        old_type = str(params["type"])
        retype_to = params.get("retype_to")
        existing = [n for n in rows.table("node") if n["type"] == old_type]
        if existing and not retype_to:
            raise ValueError(
                f"cannot retire type {old_type!r}: {len(existing)} row(s) still present"
            )
        if existing and retype_to:
            new_nodes = []
            for node in rows.table("node"):
                if node["type"] == old_type:
                    node = dict(node, type=str(retype_to), confidence="heuristic")
                new_nodes.append(node)
            rows.set_table("node", new_nodes)
        return

    if step_op == "map_values":
        node_type = str(params["type"])
        field_name = str(params["field"])
        mapping = dict(params.get("mapping", {}))
        new_nodes = []
        for node in rows.table("node"):
            if node["type"] == node_type:
                attrs = json.loads(node["attrs_json"] or "{}")
                cur = attrs.get(field_name)
                key = str(cur)
                if key in mapping:
                    attrs[field_name] = mapping[key]
                    node = dict(
                        node,
                        attrs_json=canonical_json(attrs),
                        confidence="heuristic",
                    )
            new_nodes.append(node)
        rows.set_table("node", new_nodes)
        return

    raise ValueError(f"unknown migration op {step_op!r}")


def migrate_rows(rows: Rows, pack: Pack, now_iso: str) -> tuple[Rows, MigrationStatus]:
    """Apply pending pack migrations in memory."""
    if not pack.migrations:
        return rows, MigrationStatus(ok=False, applied=[], errors=["empty input: pack has zero migrations"])

    versions = [m.version for m in pack.migrations]
    nums = sorted(int(v) for v in versions if v.isdigit())
    if nums != list(range(1, len(pack.migrations) + 1)):
        return rows, MigrationStatus(
            ok=False,
            applied=[],
            errors=[f"migration numbering gap or invalid version: {versions}"],
        )

    recorded = {r["version"]: r for r in rows.table("schema_migration")}
    pack_by_ver = {m.version: m for m in pack.migrations}
    errors: list[str] = []
    for ver, rec in sorted(recorded.items()):
        if ver not in pack_by_ver:
            errors.append(f"recorded migration {ver} missing from pack")
        elif rec["sha256"] != pack_by_ver[ver].sha256:
            errors.append(f"migration {ver} sha256 mismatch (history was edited)")
    if errors:
        return rows, MigrationStatus(ok=False, applied=[], errors=errors)

    applied: list[str] = []
    working = rows.copy()
    pending: list[MigrationSpec] = [m for m in pack.migrations if m.version not in recorded]
    for mig in pending:
        try:
            for step in mig.steps:
                _apply_step(working, step.op, step.params)
        except ValueError as exc:
            return rows, MigrationStatus(ok=False, applied=applied, errors=[f"migration {mig.version}: {exc}"])
        working.upsert(
            "schema_migration",
            {
                "version": mig.version,
                "pack": pack.name,
                "applied_at": now_iso,
                "sha256": mig.sha256,
            },
        )
        applied.append(f"{mig.version}_{mig.slug}")

    if applied:
        # Ensure mutated rows remain structurally clean for review keys.
        _ = {row_key_for_row(t, r) for t in REVIEWABLE_TABLES for r in working.table(t)}
    return working, MigrationStatus(ok=True, applied=applied, errors=[])


@locks_dumps
def apply_pending_migrations(
    codec: DumpCodec,
    clock: Clock,
    dump_dir: str,
    pack: Pack,
) -> MigrationStatus:
    rows = codec.read(dump_dir)
    working, status = migrate_rows(rows, pack, clock.now().isoformat())
    if status.ok and status.applied:
        # All or nothing: a half-applied migration recorded as applied could never be rerun.
        _, refused = refuse_rows(working, rows)
        if refused:
            return MigrationStatus(ok=False, applied=[], errors=[], refused=refused)
        codec.write(dump_dir, working)
    return status

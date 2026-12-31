"""Pure application use case driving `ConnectorPort` (Figma, Confluence, Jira)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.design_unit import MAX_UNIT_DIMENSION_PX, parse_unit_markdown, sanitize_unit_slug
from gungye_wiki.ports.protocols import ConnectorPort, WorkspaceFS


@dataclass(frozen=True)
class ConnectOutcome:
    ok: bool
    exit_code: int
    message: str = ""
    data: dict[str, Any] | None = None


def check_remote_unit_status(
    fs: WorkspaceFS,
    connector: ConnectorPort,
    target: dict[str, Any],
    *,
    source_dir: str,
    unit_id: str,
) -> ConnectOutcome:
    rev = connector.current_revision(target)
    unit_path = fs.join_path(source_dir, f"{sanitize_unit_slug(unit_id)}.unit.md")
    if not fs.exists(unit_path):
        return ConnectOutcome(
            True,
            0,
            data={"status": "missing", "remote_revision": rev, "origin_url": target.get("origin_url", "")},
        )
    spec = parse_unit_markdown(fs.read_text(unit_path), fallback_unit_id=unit_id)
    # Verify remote target identity matches the local unit before comparing revision strings.
    mismatch_reason = ""
    if connector.kind == "figma":
        fk = str(target.get("file_key") or "")
        nid = str(target.get("node_id") or "")
        if (fk and spec.file_key and fk != spec.file_key) or (nid and spec.node_id and nid != spec.node_id):
            mismatch_reason = f"figma identity mismatch: local={spec.file_key}/{spec.node_id} remote={fk}/{nid}"
    elif connector.kind == "confluence":
        pid = str(target.get("page_id") or "")
        if pid and spec.page_id and pid != spec.page_id:
            mismatch_reason = f"confluence page_id mismatch: local={spec.page_id} remote={pid}"
    elif connector.kind == "jira":
        tkey = str(target.get("ticket_key") or "").upper()
        if tkey and spec.ticket_key and tkey != spec.ticket_key.upper():
            mismatch_reason = f"jira ticket_key mismatch: local={spec.ticket_key} remote={tkey}"
    if mismatch_reason:
        return ConnectOutcome(
            True,
            0,
            data={
                "status": "mismatch",
                "detail": mismatch_reason,
                "local_version": spec.version,
                "remote_revision": rev,
                "origin_url": spec.origin_url or target.get("origin_url", ""),
            },
        )
    local_rev = spec.version.lstrip("v") if connector.kind == "confluence" else spec.version
    same_version = bool(rev) and str(rev) == str(local_rev)
    same_reader = spec.reader == connector.reader
    detail = {"detail": "the source is the same, but this unit was read in another way and may lack texts: sync it again"}
    return ConnectOutcome(
        True,
        0,
        data={
            "status": "unchanged" if same_version and same_reader else "stale",
            **(detail if same_version and not same_reader else {}),
            "local_version": spec.version,
            "remote_revision": rev,
            "origin_url": spec.origin_url or target.get("origin_url", ""),
        },
    )


def sync_remote_unit(
    connector: ConnectorPort,
    target: dict[str, Any],
    *,
    source_name: str,
    source_dir: str,
    unit_id: str = "",
    max_px: int = MAX_UNIT_DIMENSION_PX,
) -> ConnectOutcome:
    spec = connector.sync_unit(
        target,
        source_name=source_name,
        source_dir=source_dir,
        unit_id=unit_id,
        max_px=max_px,
    )
    return ConnectOutcome(
        True,
        0,
        message=f"unit={spec.unit_id} version={spec.version} origin_url={spec.origin_url}",
        data={"unit_id": spec.unit_id, "version": spec.version, "origin_url": spec.origin_url},
    )

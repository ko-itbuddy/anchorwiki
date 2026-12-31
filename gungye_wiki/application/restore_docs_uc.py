"""Restore local document passages from originals that can be reached."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from typing import cast

from gungye_wiki.application.ingest_uc import ingest_sources
from gungye_wiki.application.snapshot_uc import snapshot_sources
from gungye_wiki.application.sources import own_sources
from gungye_wiki.domain.checks import LOCAL_DOCUMENTS
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.domain.source_state import is_read
from gungye_wiki.domain.told import one_line
from gungye_wiki.ports.protocols import DumpCodec, EvidenceAdapter, SourceSnapshotter, VersionControl, WorkspaceFS
from gungye_wiki.ports.rows import Row


@dataclass(frozen=True)
class _DocumentSources:
    rows: list[Row]

    @contextmanager
    def look(self, dump_dir: str, table: str) -> Iterator[_DocumentSources]:
        if table != "source":
            raise ValueError(f"expected source table, got {table!r}")
        yield self

    def find(self, table: str) -> list[Row]:
        if table != "source":
            raise ValueError(f"expected source table, got {table!r}")
        return self.rows


def restore_local_documents(
    codec: DumpCodec,
    dump_dir: str,
    *,
    kb_dir: str,
    pack: Pack,
    make_fs: Callable[[dict[str, str]], WorkspaceFS],
    open_snapshotter: Callable[[], AbstractContextManager[SourceSnapshotter]],
    make_vcs: Callable[[], dict[str, VersionControl]],
    make_adapters: Callable[[], dict[str, EvidenceAdapter]],
    nowhere: Callable[[], str],
    warn: Callable[[str], None],
    refused: Callable[[list[Row]], None],
) -> list[str]:
    """Read local document sources from their chosen snapshots and report unavailable originals."""
    with codec.look(dump_dir, "source") as view:
        choices = [row for row in own_sources(view.find("source"))
                   if is_read(row) and pack.adapter_of(str(row["kind"])) in LOCAL_DOCUMENTS]
    if not choices:
        return []
    refused(choices)
    unreached: dict[str, str] = {}
    with open_snapshotter() as snapshotter:
        # Snapshot planning reads just the source table from this view.
        scoped = cast(DumpCodec, _DocumentSources(choices))
        plan = snapshot_sources(
            make_fs({}), scoped, snapshotter, kb_dir=kb_dir, dump_dir=dump_dir,
            require_path=True, unreached=unreached,
            nowhere=nowhere(),
        )
        for note in plan.notes:
            warn(note)
        for name, reason in unreached.items():
            warn(one_line(mask_values(f"source {name!r}: {reason}; document passages skipped")))
        names = [str(row["name"]) for row in choices if row["name"] not in unreached]
        if not names:
            return []
        out = ingest_sources(
            make_fs(plan.redirects), codec, pack, make_vcs(), make_adapters(),
            kb_dir=kb_dir, dump_dir=dump_dir, source_filter=names, only_if_changed=True,
        )
        for name in sorted(out.away.keys() | {source for source, _ in out.unread}):
            warn(one_line(mask_values(f"source {name!r}: some originals could not be read; document passages skipped")))
        return out.errors

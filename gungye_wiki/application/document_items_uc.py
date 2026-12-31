"""Which documents wait to be read for what they lay down, and the note in the wiki that one was read."""

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass

from gungye_wiki.application.gateway import apply_gateway_changes
from gungye_wiki.domain.document_items import Document, documents_in, waiting
from gungye_wiki.domain.model import Change, Rows, canonical_json
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.row_hash import ITEMS_READ
from gungye_wiki.ports.protocols import DumpCodec, RowChecker
from gungye_wiki.ports.rows import Why


@dataclass(frozen=True)
class Waiting:
    documents: list[Document]
    no_text: list[Document]  # those that cannot be read, because a text of theirs is not on this computer

    @property
    def said(self) -> str:
        """"" when none waits."""
        found = f"{len(self.documents)} document(s) with {sum(d.letters for d in self.documents)} letters wait to be read for rules, duties and decisions"
        return found if self.documents else ""


def what_waits(rows: Rows, pack: Pack) -> Waiting:
    found = waiting(rows, pack)
    return Waiting([d for d in found if d.readable], [d for d in found if not d.readable])


def remember_read(codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, read: Collection[Document]) -> tuple[int, str]:
    """(how many are remembered, why nothing was written). One whose passages have changed since stays as it is, so it waits again."""
    digests = {d.id: d.digest for d in read}
    with codec.change(dump_dir) as unit:
        rows = unit.everything()
        keys = {f"node:{d.id}": d.digest for d in documents_in(rows, pack) if digests.get(d.id) == d.digest}
        changes = [
            Change("upsert", "evidence", {**item, "anchor_json": canonical_json({**json.loads(str(item["anchor_json"])), ITEMS_READ: keys[str(item["row_key"])]})})
            for item in rows.table("evidence") if str(item["row_key"]) in keys and int(item["seq"]) == 1]
        updated, result = apply_gateway_changes(rows, changes, pack, check_rows, by_tool=True)
        if not result.ok:
            return 0, result.error
        unit.become(updated, of=unit.mark())
        return len(changes), "; ".join(refusal.format() for refusal in unit.keep(Why(whole=True)))

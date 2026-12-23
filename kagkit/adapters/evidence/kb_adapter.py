"""Evidence that is an item of another knowledge base. The other KB is read as data, see `peer_folder`."""

from __future__ import annotations

import json
from datetime import date

from kagkit.domain.disclosure import PEER_SOURCE
from kagkit.domain.links import Link, quoted, state_of
from kagkit.domain.model import Anchor, CachePolicy, Drift, DriftStatus, Locator, Source
from kagkit.domain.peer_items import PeerItem
from kagkit.ports.protocols import PeerKB


def _id_of(src: Source) -> str:
    try:
        return str(json.loads(src.settings_json).get("id", ""))
    except (ValueError, AttributeError):
        return ""


class KbItemEvidence:
    reads_folder = False  # but another knowledge base
    kind = "kb"

    def __init__(self, peers: PeerKB) -> None:
        self._peers = peers

    def _item(self, src: Source, loc: Locator) -> PeerItem:
        reading = self._peers.read(_id_of(src))
        if reading.peer.problem:
            raise ValueError(reading.peer.problem)
        item = reading.items.get(str(loc.data.get("item")))
        if item is None:
            raise ValueError("the item is not there")
        return item

    def parse(self, text: str) -> Locator:
        return Locator(self.kind, {"item": text})

    def format(self, loc: Locator, anc: Anchor) -> str:
        return f"{loc.data.get('item')} @ {str(anc.data.get('sha256', ''))[:12]}"

    def read(self, src: Source, loc: Locator, anc: Anchor) -> str:
        """Name and summary as they are now. The text as it was when linked is kept nowhere."""
        item = self._item(src, loc)
        if anc.data.get("sha256") not in (None, item.sha256):
            raise ValueError("it says something else there now")
        return f"{quoted(item.label)}\n{quoted(item.summary)}".strip()

    def read_full(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str]:
        text = self.read(src, loc, anc)
        return text, text

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        return Anchor(self.kind, {"sha256": self._item(src, loc).sha256})

    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift:
        kb = src.name.removeprefix(PEER_SOURCE)
        kb_id = _id_of(src)
        link = Link("", "", kb, str(loc.data.get("item", "")), "", "", "", str(anc.data.get("sha256", "")), str(anc.data.get("revision", "")), kb_id, "")
        status, why = state_of(link, self._peers.read(kb_id))
        return Drift(DriftStatus(status), why)

    def is_servable(self, src: Source, anc: Anchor, as_of: date | None = None) -> bool:
        return True

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        return CachePolicy(False, reason="another knowledge base is read anew each time")

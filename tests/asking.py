"""What a view hands over with a question, for tests that ask a small store directly."""

from __future__ import annotations

from collections.abc import Mapping

from gungye_wiki.domain.decision import Standing, refuted_directly, standing
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.ports.protocols import KnowledgeStore


def decisions_in(store: KnowledgeStore, pack: Pack) -> Mapping[str, Standing]:
    rows = store.load_all()
    return standing(rows, pack, refuted=refuted_directly(rows))

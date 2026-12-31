"""Which cited places of a document have a link that the document itself gives under their heading."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from gungye_wiki.application.source_dates_uc import Cited
from gungye_wiki.domain.answer_schema import NOT_CURRENT
from gungye_wiki.domain.stated_link import link_of

Place = tuple[str, str, str]


def _place(row: Mapping[str, Any]) -> tuple[Place, Mapping[str, Any]] | None:
    """(source, document, heading) of a passage or a piece of evidence."""
    locator = json.loads(str(row["locator_json"]))
    if not locator.get("doc_id") or not locator.get("section") or locator.get("origin_url") or json.loads(str(row["anchor_json"])).get("origin_url"):
        return None
    return (str(row["source"]), str(locator["doc_id"]), str(locator["section"])), locator


def documents_of(cited: Iterable[Mapping[str, Any]]) -> set[tuple[str, str]]:
    """(source, document) of what is cited: the passages of these are all that `stated_links` looks at."""
    return {found[0][:2] for ev in cited if (found := _place(ev))}


def stated_links(cited: Iterable[Mapping[str, Any]], chunks: Iterable[Mapping[str, Any]], drift: Mapping[Cited, str]) -> dict[Cited, str]:
    """Nothing for a citation whose original has changed, and nothing from a heading with a passage that has changed
    or whose text is not here."""
    asked: dict[Place, list[Cited]] = defaultdict(list)
    for ev in cited:
        where: Cited = (str(ev["row_key"]), int(ev["seq"]))
        if drift.get(where, "same") not in NOT_CURRENT and (found := _place(ev)):
            asked[found[0]].append(where)
    if not asked:
        return {}
    paragraphs: dict[Place, list[tuple[int, str]]] = defaultdict(list)
    documents, changed = {place[:2] for place in asked}, set()
    for chunk in chunks:
        # Few passages are of these documents, so most need no second look.
        if not any(source == chunk["source"] and document in chunk["locator_json"] for source, document in documents):
            continue
        if not (found := _place(chunk)) or found[0] not in asked:
            continue
        if drift.get((str(chunk["chunk_id"]), 0), "same") in NOT_CURRENT:
            changed.add(found[0])
        if chunk["text"] is None:  # it may name another address
            changed.add(found[0])
            continue
        paragraphs[found[0]].append((int(found[1].get("paragraph") or 0), str(chunk["text"])))
    links = {place: link_of(texts) for place, texts in paragraphs.items() if place not in changed}
    return {where: links[place] for place, places in asked.items() if links.get(place) for where in places}
